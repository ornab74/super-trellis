"""Offline fixtures for pinned ONNX files, alpha conversion and pipeline adapter."""
import hashlib
import builtins
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace

try:
    import numpy as np
    from PIL import Image
except ImportError:
    np = Image = None
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "forge"))
import background_removal as b
import dino_weights as d


class FakeSession:
    def __init__(self, provider="CPUExecutionProvider"): self.provider = provider
    def get_providers(self): return [self.provider]
    def get_inputs(self): return [SimpleNamespace(name="input_image")]
    def get_outputs(self): return [SimpleNamespace(name="output_image")]
    def run(self, outputs, inputs):
        assert outputs == ["output_image"]
        assert inputs["input_image"].shape == (1, 3, 1024, 1024)
        assert inputs["input_image"].dtype == np.float32
        result = np.full((1, 1, 1024, 1024), -10, dtype=np.float32)
        result[:, :, 256:768, 256:768] = 10
        return [result]


class TestBackgroundRemoval(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bytes = b"fixture ONNX"
        pin = patch.multiple(b, WEIGHTS_BYTES=len(self.bytes), WEIGHTS_SHA256=hashlib.sha256(self.bytes).hexdigest())
        pin.start(); self.addCleanup(pin.stop)
        self.calls = []
        profile = patch.dict(os.environ, {"TRELLIS_MEMORY_PROFILE": "standard"})
        profile.start(); self.addCleanup(profile.stop)

    def download(self, **kwargs):
        self.calls.append(kwargs)
        path = Path(kwargs["local_dir"]) / kwargs["filename"]
        path.parent.mkdir(parents=True)
        path.write_bytes(self.bytes)

    def test_download_and_cache(self):
        result = b.prepare(self.root, approve=True, download=self.download)
        self.assertEqual(result.read_bytes(), self.bytes)
        self.assertEqual(self.calls[0]["repo_id"], b.REPO)
        self.assertEqual(self.calls[0]["revision"], b.REVISION)
        self.assertIs(self.calls[0]["token"], False)
        self.assertEqual(b.prepare(self.root, download=self.download), result)
        self.assertEqual(len(self.calls), 1)

    def test_bad_weights_rejected(self):
        self.bytes = b"tampered!!!"
        with self.assertRaisesRegex(RuntimeError, "SHA-256"):
            b.prepare(self.root, approve=True, download=self.download)
        self.assertFalse((self.root / "models/birefnet-onnx-pinned").exists())

    def test_cache_extra_and_symlink(self):
        path = b.prepare(self.root, approve=True, download=self.download)
        extra = path.parent / "untrusted.py"
        extra.write_text("raise Exception()")
        with self.assertRaises(RuntimeError): b.verify(path.parent)
        extra.unlink()
        outside = self.root / "outside"
        path.rename(outside); path.symlink_to(outside)
        with self.assertRaises(RuntimeError): b.verify(path.parent)

    @unittest.skipUnless(np is not None and Image is not None, "requires numpy and Pillow")
    def test_mask_contract(self):
        rgb = Image.new("RGB", (200, 100), (100, 120, 200))
        out = b.apply_mask(rgb, FakeSession())
        self.assertEqual(out.mode, "RGBA")
        self.assertEqual(out.size, rgb.size)
        self.assertEqual(out.getchannel("A").getextrema(), (0, 254))
        with patch.object(FakeSession, "run", return_value=[np.zeros((1, 1, 1024, 1024), dtype=np.float32)]):
            with self.assertRaisesRegex(RuntimeError, "foreground"):
                b.apply_mask(rgb, FakeSession())

    @unittest.skipUnless(np is not None and Image is not None, "requires numpy and Pillow")
    def test_existing_alpha_preserved(self):
        src = self.root / "original.png"; dst = self.root / "masked.png"
        im = Image.new("RGBA", (16, 16), (255, 0, 0, 0)); im.putpixel((5, 5), (255, 0, 0, 255)); im.save(src)
        with patch.object(b, "prepare", side_effect=AssertionError("unexpected model download")):
            receipt = b.prepare_reference(self.root, src, dst)
        self.assertEqual(receipt["provider"], "source_alpha")
        self.assertEqual(Image.open(dst).getchannel("A").getextrema(), (0, 255))
        self.assertEqual(json.loads(dst.with_suffix(".json").read_text())["source_sha256"], b.digest(src))

    def test_pipeline_config_and_fail_closed_adapter(self):
        model = self.root / "trellis"; model.mkdir()
        encoder = self.root / "dino"; encoder.mkdir()
        cfg = {"name": "Trellis2ImageTo3DPipeline", "args": {"image_cond_model": {"name": "DinoV3FeatureExtractor", "args": {"model_name": d.OFFICIAL}}, "rembg_model": {"name": "BiRefNet", "args": {"model_name": "briaai/RMBG-2.0"}}}}
        original = model / "pipeline.json"; original.write_text(json.dumps(cfg))
        with d.local_pipeline_config(model, encoder, pre_masked=True) as relative:
            parsed = json.loads((model / relative).read_text())
            self.assertEqual(parsed["args"]["rembg_model"], {"name": "ForgePreMasked", "args": {}})
            self.assertEqual(json.loads(original.read_text()), cfg)
        self.assertFalse((model / relative).exists())
        adapter = b.PreMaskedOnly()
        self.assertIs(adapter.cuda().cpu(), adapter)
        with self.assertRaisesRegex(RuntimeError, "alpha-masked"):
            adapter(object())


    def test_cuda_library_discovery(self):
        prefix = self.root / "env"
        site = prefix / "lib/python3.10/site-packages"
        cudnn = site / "nvidia/cudnn/lib"
        cublas = site / "nvidia/cublas/lib"
        torch = site / "torch/lib"
        outside = self.root / "outside/nvidia/cudnn/lib"
        for p in (cudnn, cublas, torch, outside):
            p.mkdir(parents=True)
        (site / "nvidia/cufft").mkdir()
        (site / "nvidia/cufft/lib").symlink_to(outside, target_is_directory=True)
        self.assertEqual(b.cuda_library_dirs(prefix, [site, site, self.root / "outside"]),
            [str(cudnn), str(cublas), str(torch), str(prefix / "lib")])

    def test_cuda_loader_env_isolated_and_idempotent(self):
        original = {"LD_LIBRARY_PATH": "/old/lib::relative:/cuda/stubs:/wheel/lib", "HF_HOME": "/cache"}
        env = b.cuda_loader_env(original, ["/wheel/lib"])
        self.assertEqual(env["LD_LIBRARY_PATH"], "/wheel/lib:/old/lib")
        self.assertEqual(env["HF_HOME"], "/cache")
        self.assertIn("relative", original["LD_LIBRARY_PATH"])
        self.assertEqual(b.cuda_loader_env(env, ["/wheel/lib"]), env)

    def test_cuda_loader_reexec_only_once(self):
        with patch.object(b, "cuda_library_dirs", return_value=["/wheel/lib"]), \
                patch.dict(os.environ, {"LD_LIBRARY_PATH": "/old/lib"}, clear=True), \
                patch.object(b.sys, "platform", "linux"), \
                patch.object(b.sys, "argv", ["background_removal.py", "--force-mask"]), \
                patch.object(b.os, "execve") as execve:
            b.reexec_with_cuda_libraries()
            exe, argv, env = execve.call_args.args
            self.assertEqual(exe, sys.executable)
            self.assertEqual(argv, [sys.executable, "-u", "background_removal.py", "--force-mask"])
            self.assertEqual(env["LD_LIBRARY_PATH"], "/wheel/lib:/old/lib")
            self.assertEqual(os.environ["LD_LIBRARY_PATH"], "/old/lib")
            execve.reset_mock()
            os.environ["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH"]
            b.reexec_with_cuda_libraries()
            execve.assert_not_called()

    def test_16gb_skips_cuda_library_setup(self):
        with patch.dict(os.environ, {"TRELLIS_MEMORY_PROFILE": "16gb"}), \
                patch.object(b, "cuda_library_dirs") as discover, \
                patch.object(b.os, "execve") as execve:
            b.reexec_with_cuda_libraries()
        discover.assert_not_called()
        execve.assert_not_called()

    def test_cpu_runtime_does_not_import_torch(self):
        folder = self.root / "ort"
        ort = SimpleNamespace(__version__=b.ORT_VERSION, __file__=str(folder / "__init__.py"))
        original_import = builtins.__import__

        def checked_import(name, *args, **kwargs):
            if name == "torch":
                raise AssertionError("CPU mask worker must not load torch/CUDA")
            return original_import(name, *args, **kwargs)

        with patch.dict(sys.modules, {"onnxruntime": ort}), \
                patch.object(b.sys, "path", list(sys.path)), \
                patch("builtins.__import__", side_effect=checked_import):
            self.assertIs(b.load_runtime(folder, cuda=False), ort)

    @unittest.skipUnless(np is not None and Image is not None, "requires numpy and Pillow")
    def test_16gb_masks_on_cpu_even_when_cuda_is_available(self):
        source = self.root / "reference.png"
        output = self.root / "masked.png"
        Image.new("RGB", (16, 16), (120, 130, 140)).save(source)
        ort = SimpleNamespace(get_available_providers=Mock(
            side_effect=AssertionError("16 GB mode must not probe or attempt CUDA masking")))
        with patch.dict(os.environ, {"TRELLIS_MEMORY_PROFILE": "16gb"}), \
                patch.object(b, "prepare", return_value=self.root / "model.onnx"), \
                patch.object(b, "prepare_runtime", return_value=self.root / "ort"), \
                patch.object(b, "load_runtime", return_value=ort) as runtime, \
                patch.object(b, "new_session", return_value=FakeSession()) as session:
            receipt = b.prepare_reference(self.root, source, output, approve=True)
        runtime.assert_called_once_with(self.root / "ort", cuda=False)
        session.assert_called_once_with(ort, self.root / "model.onnx", False)
        self.assertEqual(receipt["provider"], "CPUExecutionProvider")
        self.assertEqual(receipt["memory_profile"], "16gb")
        self.assertEqual(receipt["output_sha256"], b.digest(output))

    @unittest.skipUnless(np is not None and Image is not None, "requires numpy and Pillow")
    def test_standard_profile_keeps_cuda_masking(self):
        source = self.root / "reference.png"
        Image.new("RGB", (16, 16), (120, 130, 140)).save(source)
        ort = SimpleNamespace(get_available_providers=lambda: ["CUDAExecutionProvider", "CPUExecutionProvider"])
        with patch.object(b, "prepare", return_value=self.root / "model.onnx"), \
                patch.object(b, "prepare_runtime", return_value=self.root / "ort"), \
                patch.object(b, "load_runtime", return_value=ort) as runtime, \
                patch.object(b, "new_session", return_value=FakeSession("CUDAExecutionProvider")) as session:
            receipt = b.prepare_reference(self.root, source, self.root / "masked.png", approve=True)
        runtime.assert_called_once_with(self.root / "ort", cuda=True)
        session.assert_called_once_with(ort, self.root / "model.onnx", True)
        self.assertEqual(receipt["provider"], "CUDAExecutionProvider")
        self.assertEqual(receipt["memory_profile"], "standard")


if __name__ == "__main__": unittest.main()
