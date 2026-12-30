"""Offline tests for memory-profile routing; these do not measure real VRAM."""
from contextlib import contextmanager, nullcontext, redirect_stderr, redirect_stdout
import builtins
import hashlib
import io
import json
import os
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace as NS
import tempfile
import unittest
from unittest.mock import patch
import weakref

FORGE_DIR = Path(__file__).resolve().parents[1] / "forge"
sys.path.insert(0, str(FORGE_DIR))
import memory_profile as memory
import trellis_forge as forge


def fake_torch(events, *, total=16, free=15000, available=True, capability=(8, 6)):
    class Generator:
        def __init__(self, *, device):
            self.device = device

        def manual_seed(self, value):
            self.seed = value
            return self

    return NS(
        bfloat16="bf16", float16="fp16", float32="fp32", Generator=Generator, no_grad=nullcontext,
        isfinite=lambda value: NS(all=lambda: NS(item=lambda: getattr(value, "finite", True))),
        cuda=NS(
            is_available=lambda: available,
            get_device_properties=lambda _: NS(total_memory=total * memory.GIB),
            get_device_capability=lambda _: capability,
            mem_get_info=lambda _: (free * memory.MIB, total * memory.GIB),
            reset_peak_memory_stats=lambda _: events.append("reset_peaks"),
            synchronize=lambda _: events.append("synchronize"),
            max_memory_allocated=lambda _: 3 * memory.GIB,
            max_memory_reserved=lambda _: 5 * memory.GIB,
            get_device_name=lambda _: "mock GPU; not a hardware measurement",
            empty_cache=lambda: events.append("empty_cache"),
        ),
    )


class MemoryProfileTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def test_profile_validation_and_explicit_override(self):
        self.assertEqual(memory.selected_profile(), "standard")
        os.environ[memory.ENVIRONMENT_KEY] = "16gb"
        self.assertEqual(memory.selected_profile(), "16gb")
        self.assertEqual(memory.selected_profile("standard"), "standard")
        for value in ("", "auto", "16GB", "8gb"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                memory.selected_profile(value)

    def test_effective_settings_preserve_lower_valid_triangle_budget(self):
        self.assertEqual(memory.generation_settings(1536, 4096, 50000, "16gb"), (512, 1024, 50000))
        self.assertEqual(memory.generation_settings(1024, 2048, 300000, "16gb"), (512, 1024, 100000))
        self.assertEqual(memory.generation_settings(1536, 4096, 500000, "standard"), (1536, 4096, 500000))
        for settings in ((256, 1024, 50000), (512, 512, 50000), (512, 1024, 49999)):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                memory.generation_settings(*settings, "16gb")

    def test_normalization_notices_preserve_json_stdout(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(memory.effective_planner("muse", "16gb"), "deterministic")
            self.assertEqual(memory.effective_quality("ultra", "16gb"), "draft")
            self.assertEqual(memory.effective_planner("openai", "16gb"), "openai")
        self.assertEqual(out.getvalue(), "")
        self.assertIn("deterministic", err.getvalue())
        self.assertIn("draft", err.getvalue())

    def test_cuda_preflight_checks_available_memory_and_preserves_standard_minimum(self):
        events = []
        with redirect_stderr(io.StringIO()):
            self.assertEqual(memory.cuda_preflight(fake_torch(events), "16gb", trellis=True), 16)
            # NVIDIA documents 15109 MiB on a nominal 16 GB T4 with ECC.
            self.assertAlmostEqual(memory.cuda_preflight(fake_torch(events, total=15109 / 1024), "16gb", trellis=True), 15109 / 1024)
        for total, free, profile in ((12, 15000, "16gb"), (16, 13000, "16gb"), (16, 15000, "standard")):
            with self.subTest(total=total, free=free, profile=profile), self.assertRaises(RuntimeError):
                memory.cuda_preflight(fake_torch(events, total=total, free=free), profile, trellis=True)
        with self.assertRaisesRegex(RuntimeError, "CUDA"):
            memory.cuda_preflight(fake_torch(events, available=False), "16gb")
        self.assertEqual(memory.cuda_preflight(fake_torch(events, total=24), "standard", trellis=True), 24)

    def test_turing_selects_both_supported_attention_backends_before_import(self):
        os.environ.update(ATTN_BACKEND="flash_attn", SPARSE_ATTN_BACKEND="flash_attn_3")
        with redirect_stderr(io.StringIO()):
            hardware = memory.configure_trellis_hardware(fake_torch([], capability=(7, 5)), "16gb")
        self.assertEqual(hardware["compute_capability"], "7.5")
        self.assertFalse(hardware["native_bfloat16"])
        self.assertEqual(hardware["flow_compute_dtype"], "float16")
        self.assertEqual(os.environ["ATTN_BACKEND"], "xformers")
        self.assertEqual(os.environ["SPARSE_ATTN_BACKEND"], "xformers")
        config = NS(allow_tf32=True)
        with patch.dict(sys.modules, {"flex_gemm.kernels.triton.spconv.config": config}):
            memory.configure_flex_gemm(hardware)
        self.assertFalse(config.allow_tf32)

    def test_ampere_preserves_native_checkpoint_precision_and_supported_backends(self):
        hardware = memory.configure_trellis_hardware(fake_torch([], capability=(8, 6)), "16gb")
        self.assertTrue(hardware["native_bfloat16"])
        self.assertEqual(hardware["flow_compute_dtype"], "checkpoint")
        self.assertEqual(hardware["attention_backend"], "flash_attn")
        self.assertEqual(hardware["sparse_attention_backend"], "flash_attn")
        with patch.dict(os.environ, {"ATTN_BACKEND": "sdpa"}):
            self.assertEqual(memory.configure_trellis_hardware(fake_torch([]))["sparse_attention_backend"], "flash_attn")
        with patch.dict(os.environ, {"SPARSE_ATTN_BACKEND": "sdpa"}), self.assertRaises(ValueError):
            memory.configure_trellis_hardware(fake_torch([]))
        with self.assertRaisesRegex(RuntimeError, "SM 7.5"):
            memory.cuda_hardware(fake_torch([], capability=(6, 1)))

    def test_turing_native_conversion_preserves_non_bfloat_models(self):
        calls = []

        class Flow:
            def __init__(self, dtype):self.dtype = dtype
            def convert_to(self, dtype):
                self.dtype = dtype
                calls.append(dtype)

        bf16, fp16, fp32 = Flow("bf16"), Flow("fp16"), Flow("fp32")
        converted = memory.apply_trellis_precision(NS(models={"flow": bf16, "decoder": fp16, "other": fp32}), fake_torch([]), {"native_bfloat16": False})
        self.assertEqual(converted, ["flow"])
        self.assertEqual(calls, ["fp16"])
        self.assertEqual(fp32.dtype, "fp32")
        with self.assertRaisesRegex(RuntimeError, "Cannot convert"):
            memory.apply_trellis_precision(NS(models={"unknown": NS(dtype="bf16")}), fake_torch([]), {"native_bfloat16": False})

    def test_cuda_telemetry_reports_allocator_scope(self):
        result = memory.torch_memory_stats(fake_torch([]))
        self.assertEqual(result["peak_allocated_gib"], 3)
        self.assertEqual(result["peak_reserved_gib"], 5)
        self.assertIn("excludes CUDA extensions", result["scope"])

    def test_cli_environment_and_explicit_selection(self):
        os.environ[memory.ENVIRONMENT_KEY] = "16gb"
        args = forge.create_parser().parse_args(["doctor"])
        self.assertEqual(args.memory_profile, "16gb")
        args = forge.create_parser().parse_args(["--memory-profile", "standard", "doctor"])
        self.assertEqual(args.memory_profile, "standard")
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            forge.create_parser().parse_args(["--memory-profile", "invalid", "doctor"])
        os.environ[memory.ENVIRONMENT_KEY] = "invalid"
        args = forge.create_parser().parse_args(["doctor"])
        with self.assertRaises(ValueError):
            forge.dispatch(args)

    def test_unsupported_workflows_fail_before_workspace_or_model_access(self):
        commands = (
            ["muse-serve", "--approve"],
            ["muse-repair-godot", "--world", "/unused", "--log", "godot-import.log", "--approve"],
            ["agent-build", "--job", "test", "--prompt", "test", "--approve"],
            ["advanced-build", "--world-slug", "test", "--approve"],
            ["production-cycle", "--world-slug", "test", "--receipt", "/unused", "--approve"],
            ["world-review", "--world-slug", "test", "--approve"],
            ["mechanic-build", "--world-slug", "test", "--approve"],
        )
        for command in commands:
            args = forge.create_parser().parse_args(["--memory-profile", "16gb", *command])
            with self.subTest(command=command[0]), patch.object(forge, "directories", side_effect=AssertionError("too late")):
                with self.assertRaisesRegex(RuntimeError, "unavailable"):
                    forge.dispatch(args)

    def test_direct_muse_calls_fail_before_downloads(self):
        os.environ[memory.ENVIRONMENT_KEY] = "16gb"
        with patch.object(forge, "verify_download", side_effect=AssertionError("model access")):
            with self.assertRaisesRegex(RuntimeError, "Muse 30B is disabled"):
                forge.muse_serve(Path("unused"), approve=True)
        with self.assertRaisesRegex(RuntimeError, "Muse 30B is disabled"):
            forge.muse_plan("test")

    def test_real_offline_one_shot_uses_deterministic_draft_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = forge.create_parser().parse_args([
                "--home", tmp, "--memory-profile", "16gb", "one-shot", "--prompt", "A forest scene",
                "--planner", "muse", "--quality", "ultra",
            ])
            with patch.object(forge, "_muse_engine", side_effect=AssertionError("unexpected Muse")), redirect_stderr(io.StringIO()):
                result = forge.dispatch(args)
            self.assertEqual(result["memory_profile"], "16gb")
            self.assertEqual(result["planner"], "deterministic")
            self.assertEqual(result["quality_preset"], "draft")
            receipt = json.loads((Path(result["world"]) / "run_receipt.json").read_text())
            self.assertEqual(receipt["memory_profile"], "16gb")
            self.assertTrue(receipt["pending_asset_generation"])


class WorkerRoutingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = forge.directories(Path(self.tmp.name))
        self.image = self.root / "assets/input.png"
        self.image.write_bytes(b"input fixture")
        env = patch.dict(os.environ, {memory.ENVIRONMENT_KEY: "16gb"}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def test_direct_flux_stops_recorded_muse_and_passes_profile(self):
        lock = self.root / "models" / (forge.FLUX_ID.replace("/", "--") + ".lock.json")
        lock.write_text("{}")
        (self.root / "jobs/muse.pid.json").write_text("{}")
        events = []

        def run(cmd, **kwargs):
            events.append("flux")
            self.assertEqual(cmd[cmd.index("--memory-profile") + 1], "16gb")
            self.assertEqual(cmd[cmd.index("--forge-dir") + 1], str(FORGE_DIR))
            Path(cmd[cmd.index("--out") + 1]).write_bytes(b"output fixture")

        with patch.object(forge, "verify_download", return_value={"ok": True}), \
                patch.object(forge, "muse_stop", side_effect=lambda _: events.append("stop")), \
                patch.object(forge, "run", side_effect=run):
            result = forge.image_from_prompt(self.root, "test", approve=True)
        self.assertTrue(result.is_file())
        self.assertEqual(events, ["stop", "flux"])

    def test_direct_trellis_clamps_before_subprocess_and_stops_recorded_muse(self):
        forge.atomic_json(self.root / "source/trellis_checkout.json", {"commit": forge.TRELLIS_COMMIT})
        (self.root / "jobs/muse.pid.json").write_text("{}")
        events = []

        def run(cmd, **kwargs):
            events.append("trellis")
            values = {key: cmd[cmd.index(key) + 1] for key in ("--resolution", "--texture", "--decimation", "--memory-profile")}
            self.assertEqual(values, {"--resolution": "512", "--texture": "1024", "--decimation": "100000", "--memory-profile": "16gb"})

        with patch.object(forge, "verify_download", return_value={"ok": True}), \
                patch.object(forge, "gpu_report", return_value={"nvidia_detected": True}), \
                patch.object(forge, "muse_stop", side_effect=lambda _: events.append("stop")), \
                patch.object(forge, "run", side_effect=run), \
                patch.object(forge, "audit_glb", return_value={"ok": True}), redirect_stderr(io.StringIO()):
            forge.infer_trellis(self.root, self.image, resolution=1536, texture=4096, decimation=500000, approve=True)
        self.assertEqual(events, ["stop", "trellis"])


class IsolatedRunnerTests(unittest.TestCase):
    def execute(self, source, argv, modules):
        with patch.dict(os.environ, {}, clear=True), patch.dict(sys.modules, modules), \
                patch.object(sys, "argv", argv), patch.object(sys, "path", sys.path.copy()), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            exec(compile(source, argv[0], "exec"), {"__name__": "__main__"})

    def test_flux_workers_use_correct_offload_and_write_actual_counter_fields(self):
        for profile, capability in (("standard", (8, 6)), ("16gb", (8, 6)), ("16gb", (7, 5))):
            with self.subTest(profile=profile, capability=capability), tempfile.TemporaryDirectory() as tmp:
                events, calls = [], {}

                class Component:
                    def __init__(self, name):self.name = name
                    def to(self, **kwargs):
                        calls[self.name] = kwargs
                        return self
                    def enable_tiling(self):events.append("tiling")
                    def enable_slicing(self):events.append("slicing")

                class Embedding:
                    def __init__(self, name):self.name = name
                    def to(self, **kwargs):
                        calls[self.name] = kwargs
                        return self

                class Pipeline:
                    def __init__(self):
                        self.vae = Component("vae")
                        self.transformer = Component("transformer")
                        self.text_encoder = Component("clip")
                        self.text_encoder_2 = Component("t5")

                    @classmethod
                    def from_pretrained(cls, model, **kwargs):
                        events.append("load_cpu")
                        return cls()

                    def enable_sequential_cpu_offload(self):
                        events.append("sequential")
                        if capability == (7, 5):
                            assert self.text_encoder is None and self.text_encoder_2 is None

                    def encode_prompt(self, **kwargs):
                        events.append("encode_cpu")
                        calls["encoding"] = kwargs
                        return Embedding("embedding"), Embedding("pooled"), None

                    def enable_model_cpu_offload(self):
                        events.append("model_offload")

                    def __call__(self, **kwargs):
                        calls.update(kwargs)
                        return NS(images=[NS(save=lambda path: Path(path).write_bytes(b"mock image"))])

                out = Path(tmp) / "image.png"
                argv = ["flux_runner", "--model", tmp, "--prompt", "test", "--out", str(out), "--forge-dir", str(FORGE_DIR), "--memory-profile", profile]
                self.execute(forge.FLUX_RUNNER, argv, {"torch": fake_torch(events, total=24 if profile == "standard" else 16, capability=capability), "diffusers": NS(FluxPipeline=Pipeline)})
                self.assertEqual(calls["width"], 512 if profile == "16gb" else 1024)
                self.assertEqual(calls["height"], calls["width"])
                self.assertEqual(calls["max_sequence_length"], 256)
                if profile == "16gb":
                    self.assertLess(events.index("load_cpu"), events.index("sequential"))
                    self.assertIn("tiling", events)
                    self.assertIn("slicing", events)
                    self.assertNotIn("model_offload", events)
                else:
                    self.assertIn("model_offload", events)
                    self.assertNotIn("sequential", events)
                if capability == (7, 5):
                    self.assertEqual(calls["clip"], {"device": "cpu", "dtype": "fp32"})
                    self.assertEqual(calls["t5"], {"device": "cpu", "dtype": "fp32"})
                    self.assertEqual(calls["transformer"], {"dtype": "fp16"})
                    self.assertEqual(calls["vae"], {"dtype": "fp16"})
                    self.assertEqual(calls["encoding"]["device"], "cpu")
                    self.assertEqual(calls["embedding"], {"device": "cuda", "dtype": "fp16"})
                    self.assertIn("prompt_embeds", calls)
                    self.assertNotIn("prompt", calls)
                    self.assertLess(events.index("encode_cpu"), events.index("sequential"))
                record = json.loads(out.with_suffix(".image-generation.json").read_text())
                self.assertEqual(record["memory_profile"], profile)
                self.assertEqual(record["torch_memory"]["peak_reserved_gib"], 5)
                self.assertEqual(record["diffusion_dtype"], "float16" if capability == (7, 5) else "bfloat16")
                self.assertEqual(record["text_encoder_dtype"], "float32" if capability == (7, 5) else "bfloat16")

    def test_trellis_worker_enforces_profile_and_releases_pipeline_before_export(self):
        for profile, capability in (("standard", (8, 6)), ("16gb", (8, 6)), ("16gb", (7, 5))):
            with self.subTest(profile=profile, capability=capability), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                image = root / "input.png"
                image.write_bytes(b"source")
                model = root / "model"
                model.mkdir()
                out = root / "result.glb"
                events, calls = [], {}

                class Flow:
                    dtype = "bf16"
                    def convert_to(self, dtype):
                        self.dtype = dtype
                        events.append("convert_flow")

                class Pipeline:
                    model_names_to_load = ["shape_slat_flow_model_512", "tex_slat_flow_model_512", "shape_slat_flow_model_1024", "tex_slat_flow_model_1024", "shape_slat_decoder"]

                    @classmethod
                    def from_pretrained(cls, model, **kwargs):
                        calls["loaded"] = cls.model_names_to_load
                        instance = cls()
                        instance.low_vram = False  # Prove the constrained worker overrides the model config.
                        instance.models = {"flow": Flow()} if cls.model_names_to_load else {}
                        calls["instance"] = weakref.ref(instance)
                        return instance

                    def cuda(self):
                        calls["low_vram"] = self.low_vram

                    def run(self, image, **kwargs):
                        calls["run"] = kwargs
                        return [NS(vertices=1, faces=2, attrs=3, coords=4, layout=5, voxel_size=6)]

                def staged_run(pipeline, model_dir, image, *, seed, hardware):
                    self.assertEqual(pipeline.models, {})
                    self.assertEqual(Path(model_dir), model)
                    calls["run"] = {"seed": seed, "pipeline_type": "512", "num_samples": 1}
                    pipeline.models = {"flow": Flow()}
                    hardware["converted_flow_models"] = memory.apply_trellis_precision(
                        pipeline, modules["torch"], hardware)
                    pipeline.models.clear()
                    return [NS(vertices=1, faces=2, attrs=3, coords=4, layout=5, voxel_size=6)], {
                        "strategy": "staged_512", "max_resident_generation_models": 1}

                def to_glb(**kwargs):
                    calls["export"] = kwargs
                    calls["released_before_export"] = calls["instance"]() is None
                    return NS(export=lambda path, **kwargs: Path(path).write_bytes(b"glb" * 600))

                @contextmanager
                def config(*args, **kwargs):
                    yield "local-config.json"

                weights = NS(prepare=lambda *a, **kw: root / "dino", local_pipeline_config=config,
                    OFFICIAL="official", MIRROR="mirror", REVISION="revision", WEIGHTS_SHA256="weights", CONFIG_SHA256="config", LICENSE_URL="license")

                class FakeImage:
                    def __enter__(self):return self
                    def __exit__(self, *args):pass
                    def convert(self, mode):return self
                    def getchannel(self, mode):return NS(getextrema=lambda: (0, 255))

                def mask(cmd, **kwargs):
                    alpha = Path(cmd[cmd.index("--output") + 1])
                    alpha.write_bytes(b"masked")
                    alpha.with_suffix(".json").write_text(json.dumps({
                        "source_sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
                        "output_sha256": hashlib.sha256(alpha.read_bytes()).hexdigest(),
                    }))
                    self.assertEqual(os.environ[memory.ENVIRONMENT_KEY], profile)

                package = ModuleType("trellis2")
                pipelines = ModuleType("trellis2.pipelines")
                pipelines.Trellis2ImageTo3DPipeline = Pipeline
                pipelines.rembg = NS()
                modules_package = ModuleType("trellis2.modules")
                modules_package.image_feature_extractor = NS()
                modules = {
                    "torch": fake_torch(events, total=24 if profile == "standard" else 15109 / 1024, capability=capability),
                    "PIL": NS(Image=NS(open=lambda path: FakeImage())),
                    "trellis2": package, "trellis2.pipelines": pipelines, "trellis2.modules": modules_package,
                    "o_voxel": NS(postprocess=NS(to_glb=to_glb)), "dino_weights": weights,
                    "background_removal": NS(PreMaskedOnly=object), "dino_compat": NS(install=lambda _: None),
                    "flex_gemm.kernels.triton.spconv.config": NS(allow_tf32=True),
                    "model_memory": NS(run_512=staged_run, host_memory_stats=lambda: {"scope": "mock; not a measurement"}),
                }
                argv = ["trellis_runner", "--image", str(image), "--model", str(model), "--source", tmp,
                    "--forge-dir", str(FORGE_DIR), "--output", str(out), "--memory-profile", profile,
                    "--resolution", "1536", "--texture", "4096", "--decimation", "500000"]
                actual_import = builtins.__import__

                def checked_import(name, *args, **kwargs):
                    if name.startswith("trellis2") and capability == (7, 5):
                        self.assertEqual(os.environ["ATTN_BACKEND"], "xformers")
                        self.assertEqual(os.environ["SPARSE_ATTN_BACKEND"], "xformers")
                    return actual_import(name, *args, **kwargs)

                with patch("subprocess.check_output", return_value=forge.TRELLIS_COMMIT), patch("subprocess.run", side_effect=mask), \
                        patch("builtins.__import__", side_effect=checked_import):
                    self.execute(forge.TRELLIS_RUNNER, argv, modules)
                small = profile == "16gb"
                self.assertEqual(calls["run"]["pipeline_type"], "512" if small else "1536_cascade")
                self.assertEqual(calls["run"]["num_samples"], 1)
                self.assertEqual(calls["low_vram"], small)
                self.assertEqual(calls["released_before_export"], small)
                self.assertEqual(any(name.endswith("_1024") for name in calls["loaded"]), not small)
                if small:self.assertEqual(calls["loaded"], [])
                self.assertEqual(calls["export"]["remesh"], not small)
                self.assertEqual(calls["export"]["texture_size"], 1024 if small else 4096)
                self.assertEqual(calls["export"]["decimation_target"], 100000 if small else 500000)
                record = json.loads(out.with_suffix(".generation.json").read_text())
                self.assertEqual(record["memory_profile"], profile)
                self.assertEqual(record["model_memory"]["strategy"], "staged_512" if small else "upstream")
                self.assertEqual(record["torch_memory"]["peak_allocated_gib"], 3)
                self.assertEqual(record["hardware"]["converted_flow_models"], ["flow"] if capability == (7, 5) else [])
                if capability == (7, 5):
                    self.assertFalse(record["hardware"]["flex_gemm_allow_tf32"])
                    self.assertIn("convert_flow", events)


if __name__ == "__main__":
    unittest.main()
