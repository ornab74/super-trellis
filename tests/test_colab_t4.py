"""Offline notebook/installer checks; these never run CUDA or contact an API."""
from contextlib import nullcontext, redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
NOTEBOOK = ROOT / "notebooks/super_trellis_colab_t4.ipynb"
sys.path.insert(0, str(ROOT / "forge"))
import colab_jobs as jobs


def notebook_cell(name):
    notebook = json.loads(NOTEBOOK.read_text())
    return "".join(next(cell["source"] for cell in notebook["cells"] if cell["id"] == name))


class ColabNotebookTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name)
        self.work = self.folder / "work"
        self.job = jobs.ProjectJob(self.work, "fixture", "v1", "fixture-source", emit=lambda _: None)
        self.namespace = {}
        exec(notebook_cell("settings"), self.namespace)
        self.namespace.update(Path=Path, json=json, os=os, sys=sys, subprocess=subprocess,
                              shutil=shutil, REPO_DIR=ROOT, WORK_DIR=self.work,
                              CONDA_DIR=self.folder / "miniforge", ENV_DIR=self.folder / "miniforge/envs/trellis2",
                              source_commit="fixture-source", job=self.job, atomic_json=jobs.atomic_json,
                              digest=jobs.digest, read_json=jobs.read_json, parse_json_output=jobs.parse_json_output,
                              preserve_changed_evidence=jobs.preserve_changed_evidence,
                              run_command=Mock(return_value='{"model":"fixture"}'), show_status=Mock(), display=Mock())
        self.colab = ModuleType("google.colab")
        self.colab.files = Mock()
        self.colab.userdata = SimpleNamespace(get=lambda name: "fixture-key" if name == "OPENAI_API_KEY" else "")
        google = ModuleType("google")
        google.colab = self.colab
        self.preview = SimpleNamespace(verify=Mock(), thumbnail=Mock(), copy=Mock(return_value="preview"))
        pil = ModuleType("PIL")
        pil.Image = SimpleNamespace(open=lambda _: nullcontext(self.preview))
        patcher = patch.dict(sys.modules, {"google": google, "google.colab": self.colab, "PIL": pil})
        patcher.start()
        self.addCleanup(patcher.stop)
        environment = patch.dict(os.environ, {}, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        self.calls = []

    def execute(self, name):
        with redirect_stdout(io.StringIO()):
            exec(notebook_cell(name), self.namespace)

    def fake_forge(self, *args, context, **kwargs):
        self.calls.append((args, kwargs))
        command = args[0]
        if command in ("openai-check", "openai-image-check"):
            return {"model": "fixture", "access": True}
        if command == "openai-asset-brief":
            target = Path(args[args.index("--output") + 1])
            brief = {"name": "Fixture chest", "reference_prompt": "One wooden chest on a transparent background",
                     "description": "Fixture", "limitations": []}
            jobs.atomic_json(target, brief)
            jobs.atomic_json(target.with_suffix(".audit.json"), {"attempts": [{"proposal": brief, "provider": "openai"}]})
            return brief
        if command == "openai-image":
            target = Path(args[args.index("--output") + 1])
            target.write_bytes(b"fixture-png")
            receipt = target.with_suffix(".image-generation.json")
            jobs.atomic_json(receipt, {"provider": "openai", "result_sha256": jobs.digest(target)})
            return {"image": str(target), "receipt": str(receipt)}
        if command in ("download", "verify"):
            return {"ok": True, "model": args[1]}
        if command == "trellis-generate":
            target = self.work / "assets" / "neural_motorcycle.glb"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"fixture-glb")
            jobs.atomic_json(target.with_suffix(".generation.json"), {"fixture": True, "status": "completed"})
            return {"glb": str(target)}
        if command == "one-shot":
            folder = self.work / "worlds" / "fixture-world"
            folder.mkdir(parents=True, exist_ok=True)
            jobs.atomic_json(folder / "run_receipt.json", {"fixture": True})
            archive = folder.with_suffix(".zip")
            with zipfile.ZipFile(archive, "w") as output:
                output.writestr("world.json", '{"fixture":true}')
            return {"world": str(folder), "package": {"zip": str(archive)}}
        if command == "image-prompt":
            self.fail("OpenAI/upload routes must not run local FLUX")
        self.fail("Unexpected Forge command: " + str(args))

    def configure_commands(self):
        self.execute("secrets")
        self.namespace["forge_json"] = self.fake_forge
        self.namespace.update(FORGE_PYTHON="isolated-python", runtime_env=dict(self.namespace["child_env"]),
                              resource_report=lambda _: {}, resource_issues=lambda *_args, **_kw: {"errors": [], "warnings": []})

    def test_notebook_has_no_saved_outputs_and_all_cells_compile(self):
        notebook = json.loads(NOTEBOOK.read_text())
        self.assertEqual(notebook["nbformat"], 4)
        for cell in notebook["cells"]:
            if cell["cell_type"] == "code":
                self.assertIsNone(cell["execution_count"])
                self.assertEqual(cell["outputs"], [])
                compile("".join(cell["source"]), cell["id"], "exec")
        self.assertEqual(self.namespace["REFERENCE_MODE"], "openai")
        self.assertEqual(self.namespace["OPENAI_MODEL"], "gpt-6.3-astra")
        self.assertEqual(self.namespace["OPENAI_IMAGE_MODEL"], "gpt-image-2.6-flare")
        self.assertEqual(self.namespace["OPENAI_IMAGE_QUALITY"], "medium")
        self.assertFalse(self.namespace["FORCE_BRIEF"])
        self.assertFalse(self.namespace["FORCE_REFERENCE"])

    def test_api_key_is_lazy_environment_only_and_cleanup_handles_partial_setup(self):
        self.execute("secrets")
        runner = self.namespace["run_command"]
        runner.assert_not_called()
        context = SimpleNamespace(directory=self.folder)
        with redirect_stdout(io.StringIO()):
            self.namespace["ensure_openai_access"](context, image=True)
        args, kwargs = runner.call_args
        self.assertNotIn("fixture-key", repr(args))
        self.assertEqual(kwargs["environment"]["OPENAI_API_KEY"], "fixture-key")
        self.assertIn("openai-image-check", args[0])
        self.assertNotIn("openai-check", args[0])
        self.execute("cleanup")
        self.assertNotIn("OPENAI_API_KEY", self.namespace["child_env"])
        self.assertEqual(self.job.secrets, [])

    def test_default_api_brief_and_image_are_created_once_then_reused_without_credentials(self):
        self.configure_commands()
        self.execute("brief")
        self.execute("reference")
        self.assertEqual([args[0] for args, _ in self.calls],
                         ["openai-check", "openai-asset-brief", "openai-image-check", "openai-image"])
        image_args = self.calls[-1][0]
        self.assertEqual(image_args[image_args.index("--quality") + 1], "medium")
        self.assertEqual(image_args[image_args.index("--background") + 1], "transparent")
        original = self.namespace["reference_path"]
        receipt = self.namespace["reference_receipt"]
        self.assertEqual(jobs.read_json(receipt)["result_sha256"], jobs.digest(original))
        self.namespace["child_env"].pop("OPENAI_API_KEY")
        self.namespace["checked_models"].clear()
        with patch("getpass.getpass", side_effect=AssertionError("Cached work must not request credentials")):
            self.execute("brief")
            self.execute("reference")
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(self.namespace["reference_path"], original)
        self.assertEqual(self.namespace["reference_receipt"], receipt)
        self.colab.files.upload.assert_not_called()

    def test_force_image_control_is_consumed_and_preserves_first_paid_image(self):
        self.configure_commands()
        self.execute("brief")
        self.execute("reference")
        first = self.namespace["reference_path"]
        self.namespace["FORCE_REFERENCE"] = True
        self.execute("reference")
        second = self.namespace["reference_path"]
        self.assertFalse(self.namespace["FORCE_REFERENCE"])
        self.assertNotEqual(first, second)
        self.assertTrue(first.is_file())
        self.execute("reference")
        self.assertEqual(sum(args[0] == "openai-image" for args, _ in self.calls), 2)

    def test_changed_paid_image_settings_stop_before_api(self):
        self.configure_commands()
        self.execute("brief")
        self.execute("reference")
        before = len(self.calls)
        self.namespace["OPENAI_IMAGE_QUALITY"] = "high"
        with self.assertRaises(jobs.ResumeBlocked):
            self.execute("reference")
        self.assertEqual(len(self.calls), before)

    def test_cloud_and_uploaded_references_download_and_run_no_flux(self):
        for mode in ("openai", "upload"):
            with self.subTest(mode=mode):
                self.calls.clear()
                self.configure_commands()
                self.namespace.update(REFERENCE_MODE=mode, NEEDS_TRELLIS=True,
                                      reference_path=self.folder / "reference.png", reference_receipt=None)
                self.namespace["reference_path"].write_bytes(b"reference")
                self.execute("models")
                self.execute("generation-plan")
                self.execute("generate")
                commands = [args[0] for args, _ in self.calls]
                self.assertNotIn("image-prompt", commands)
                downloads = [args[1] for args, _ in self.calls if args[0] == "download"]
                self.assertEqual(downloads, ["trellis"])
                self.assertTrue(self.namespace["output_mesh"].is_file())

    def test_upload_can_skip_astra_and_reuse_without_upload_dialog(self):
        self.configure_commands()
        self.namespace.update(REFERENCE_MODE="upload", USE_ASTRA_BRIEF=False)
        self.colab.files.upload.return_value = {"user.png": b"fixture-png"}
        self.execute("brief")
        self.execute("reference")
        original = self.namespace["reference_path"]
        self.execute("reference")
        self.assertEqual(self.calls, [])
        self.colab.files.upload.assert_called_once()
        self.assertEqual(original, self.namespace["reference_path"])

    def test_completed_mesh_reuse_skips_cuda_models_and_inference(self):
        self.configure_commands()
        self.namespace.update(REFERENCE_MODE="upload", USE_ASTRA_BRIEF=False)
        self.colab.files.upload.return_value = {"user.png": b"fixture-png"}
        self.execute("brief")
        self.execute("reference")
        self.execute("generation-plan")
        self.execute("generate")
        self.assertEqual([args[0] for args, _ in self.calls], ["trellis-generate"])
        self.calls.clear()
        self.execute("generation-plan")
        self.assertFalse(self.namespace["NEEDS_TRELLIS"])
        self.execute("download-preflight")
        self.execute("install")
        self.execute("models")
        self.execute("generate")
        self.namespace["run_command"].assert_not_called()
        self.assertEqual(self.calls, [])

    def test_runtime_can_find_isolated_conda_and_setup_receives_no_api_credentials(self):
        self.configure_commands()
        self.namespace["NEEDS_TRELLIS"] = True
        environment = self.namespace["ENV_DIR"]
        (environment / "bin").mkdir(parents=True)
        for name in ("python", "nvcc"):
            (environment / "bin" / name).touch()
        (self.work / "logs").mkdir()
        jobs.atomic_json(self.work / "logs" / "gpu-compat.json", {"status": "passed"})
        self.execute("install")
        runtime = self.namespace["runtime_env"]
        conda = self.namespace["CONDA_DIR"]
        self.assertIn(str(conda / "bin"), runtime["PATH"].split(os.pathsep))
        self.assertEqual(runtime["CONDA_EXE"], str(conda / "bin" / "conda"))
        setup = self.namespace["run_command"].call_args.kwargs["environment"]
        self.assertNotIn("OPENAI_API_KEY", setup)
        self.assertNotIn("HF_TOKEN", setup)

    def test_gpu_or_disk_preflight_failure_occurs_before_install_or_model_download(self):
        self.configure_commands()
        self.namespace.update(NEEDS_TRELLIS=True, resource_report=lambda _: {},
                              resource_issues=lambda *_a, **_kw: {"errors": ["GPU insufficient"], "warnings": []},
                              download_budget=Mock())
        with self.assertRaisesRegex(RuntimeError, "GPU insufficient"):
            self.execute("download-preflight")
        self.namespace["download_budget"].assert_not_called()
        self.namespace["run_command"].assert_not_called()
        self.assertEqual(self.calls, [])

    def test_asset_and_world_archives_include_image_receipts_and_stage_evidence(self):
        self.configure_commands()
        self.execute("brief")
        self.execute("reference")
        for workflow in ("asset", "world"):
            with self.subTest(workflow=workflow):
                self.namespace["WORKFLOW"] = workflow
                self.execute("generation-plan")
                self.execute("generate")
                self.execute("download")
                with zipfile.ZipFile(self.namespace["result_archive"]) as archive:
                    names = archive.namelist()
                    self.assertTrue(any(name.endswith("reference.png") for name in names))
                    self.assertTrue(any(name.endswith(".image-generation.json") for name in names))
                    self.assertTrue(any(name.endswith(".audit.json") for name in names))
                    self.assertTrue(any(name.endswith("asset.glb" if workflow == "asset" else "world.zip") for name in names))
                    self.assertIn("artifact_inventory.json", names)
                    self.assertIn("project.json", names)
                    self.assertNotIn("fixture-key", archive.read("project.json").decode())

    def test_motion_demo_routes_around_paid_reference_and_neural_setup(self):
        self.configure_commands()
        self.namespace["WORKFLOW"] = "motion-demo"
        for name in ("brief", "reference", "generation-plan", "download-preflight", "install", "models", "generate"):
            self.execute(name)
        self.assertFalse(self.namespace["NEEDS_TRELLIS"])
        self.assertEqual(self.calls, [])
        self.namespace["run_command"].assert_not_called()
        self.execute("motion-settings")
        self.assertTrue(self.namespace["MOTION_ENABLED"])
        self.assertFalse(self.namespace["RUN_MOTION_SEARCH"])

    def test_optional_motion_and_game_export_are_disabled_by_default(self):
        self.configure_commands()
        self.namespace.update(output_mesh=None, world_archive=None)
        self.execute("motion-settings")
        self.execute("motion-inputs")
        self.execute("motion-search")
        self.execute("motion")
        self.execute("animation-library")
        self.execute("rig-audit")
        self.execute("game-export")
        self.assertFalse(self.namespace["MOTION_ENABLED"])
        self.assertFalse(self.namespace["REPAIR_FOOT_CONTACTS"])
        self.assertFalse(self.namespace["BUILD_ACTION_LIBRARY"])
        self.assertFalse(self.namespace["RUN_RIG_AUDIT"])
        self.assertFalse(self.namespace["RIG_AUDIT_GATE"])
        self.assertFalse(self.namespace["EXPORT_PLAYABLE_GAME"])
        self.namespace["run_command"].assert_not_called()

    def test_motion_routes_to_real_cli_and_reuses_saved_silent_preview(self):
        self.configure_commands()
        self.namespace.update(output_mesh=None, world_archive=None, WORKFLOW="motion-demo")
        self.execute("motion-settings")
        self.execute("motion-inputs")
        tools = Mock(return_value={"environment": {"PATH": "/fixture/bin"}, "blender": "/fixture/blender",
                                   "blender_version": "4.3.2", "ffmpeg": "/fixture/ffmpeg", "ffprobe": "/fixture/ffprobe"})
        self.namespace["ensure_motion_tools"] = tools
        commands = []
        def generate(command, **kwargs):
            commands.append((command, kwargs))
            root = Path(command[command.index("--output-root") + 1])
            folder = root / "motion-fixture"
            folder.mkdir(parents=True)
            names = ["scene.blend", "character.glb"]
            if "--no-render" not in command:
                names.extend(["preview.mp4", "poster.png"])
            for name in names:
                (folder / name).write_bytes(b"fixture")
            jobs.atomic_json(folder / "receipt.json", {"status": "completed", "video_validation": {"audio_streams": 0}})
            (folder / "frames").mkdir()
            (folder / "frames" / "frame_1.png").write_bytes(b"intermediate")
            return json.dumps({"status": "completed", "job_dir": str(folder)})
        self.namespace["run_command"] = generate
        ipython = ModuleType("IPython.display")
        ipython.Video = Mock(return_value="video-preview")
        with patch.dict(sys.modules, {"IPython.display": ipython}):
            self.execute("motion")
            self.execute("motion")
        self.assertEqual(len(commands), 1)
        tools.assert_called_once()
        command, kwargs = commands[0]
        self.assertIn("demo", command)
        self.assertNotIn("--no-render", command)
        self.assertNotIn("--repair-contacts", command)
        self.assertFalse(kwargs["resource_gpu"])
        self.assertEqual(kwargs["resource_log"].name, "motion.resources.json")
        self.assertTrue(any(str(path).endswith("blender.log") for path in kwargs["follow_globs"]))
        self.assertEqual(ipython.Video.call_count, 2)
        artifacts = self.namespace["motion_result"].artifacts
        self.assertTrue(artifacts["video"].is_file())
        self.assertFalse(any("frames" in path.parts for path in artifacts.values()))

        bvh = self.folder / "source.bvh"
        bvh.write_text("fixture")
        self.namespace.update(motion_bvh=bvh, REPAIR_FOOT_CONTACTS=True)
        with patch.dict(sys.modules, {"IPython.display": ipython}):
            self.execute("motion")
        self.assertEqual(len(commands), 2)
        self.assertIn("retarget", commands[-1][0])
        self.assertIn("--repair-contacts", commands[-1][0])
        self.namespace["MOTION_RENDER_PREVIEW"] = False
        with patch.dict(sys.modules, {"IPython.display": ipython}):
            self.execute("motion")
        self.assertEqual(len(commands), 3)
        self.assertIn("--no-render", commands[-1][0])
        self.assertNotIn("video", self.namespace["motion_result"].artifacts)
        self.assertTrue(self.namespace["motion_result"].artifacts["scene"].is_file())
        self.assertEqual(ipython.Video.call_count, 3)

    def test_neural_commands_get_resource_receipts_without_monitoring_paid_api_only_calls(self):
        self.execute("secrets")
        context = SimpleNamespace(directory=self.folder)
        runner = self.namespace["run_command"]
        for command in ("trellis-generate", "one-shot", "image-prompt", "openai-check", "openai-image", "download"):
            with self.subTest(command=command):
                self.namespace["forge_json"](command, context=context)
                kwargs = runner.call_args.kwargs
                if command in ("trellis-generate", "one-shot", "image-prompt"):
                    self.assertEqual(kwargs["resource_log"], self.folder / (command + ".resources.json"))
                else:
                    self.assertNotIn("resource_log", kwargs)

    def test_contact_repair_requires_bvh_before_starting_blender(self):
        self.configure_commands()
        self.namespace.update(output_mesh=None, WORKFLOW="motion-demo")
        self.execute("motion-settings")
        self.execute("motion-inputs")
        self.namespace["REPAIR_FOOT_CONTACTS"] = True
        with self.assertRaisesRegex(ValueError, "needs uploaded or searched BVH"):
            self.execute("motion")
        self.namespace["run_command"].assert_not_called()

    def test_action_library_and_audit_reuse_outputs_and_game_selects_library(self):
        self.configure_commands()
        character = self.folder / "original.glb"
        character.write_bytes(b"original-character")
        self.namespace["motion_result"] = SimpleNamespace(artifacts={"character": character})
        self.namespace["ensure_motion_tools"] = Mock(return_value={"environment": {}, "blender": "/fixture/blender"})
        calls = []
        def run_creation(command, **kwargs):
            calls.append((command, kwargs))
            root = Path(command[command.index("--output-root") + 1])
            is_library = Path(command[1]).name == "animation_library.py"
            folder = root / ("actions-fixture" if is_library else "audit-fixture")
            folder.mkdir(parents=True)
            result = {"status": "completed", "job_dir": str(folder)}
            if is_library:
                for key, filename in (("character", "character.glb"), ("scene", "actions.blend"), ("manifest", "manifest.json")):
                    target = folder / filename
                    target.write_text("{}" if filename.endswith(".json") else "fixture-library")
                    result[key] = str(target)
                result.update(clips={name: {} for name in ("idle", "walk", "run", "jump")}, validation={"status": "passed"})
            else:
                target = folder / "audit.json"
                jobs.atomic_json(target, {"review": True, "fixture": True})
                result.update(report=str(target), preview=None)
            return json.dumps(result)
        self.namespace["run_command"] = run_creation
        library_code = notebook_cell("animation-library").replace("BUILD_ACTION_LIBRARY = False", "BUILD_ACTION_LIBRARY = True")
        audit_code = notebook_cell("rig-audit").replace("RUN_RIG_AUDIT = False", "RUN_RIG_AUDIT = True")
        with redirect_stdout(io.StringIO()):
            exec(library_code, self.namespace)
            exec(library_code, self.namespace)
            exec(audit_code, self.namespace)
            exec(audit_code, self.namespace)
        self.assertEqual(len(calls), 2)
        chosen = self.namespace["animation_library_result"].artifacts["character"]
        self.assertEqual(self.namespace["selected_animation_result"]().artifacts["character"], chosen)
        self.assertIn(chosen, calls[1][0])
        self.assertNotIn("--gate", calls[1][0])
        for _, kwargs in calls:
            self.assertFalse(kwargs["resource_gpu"])
            self.assertTrue(kwargs["resource_log"].name.endswith(".resources.json"))
        def create_project(**kwargs):
            self.assertEqual(kwargs["input_glb"], chosen)
            root = Path(kwargs["output_root"])
            root.mkdir(parents=True)
            archive, manifest = root / "game.zip", root / "manifest.json"
            archive.write_bytes(b"fixture")
            jobs.atomic_json(manifest, {"validation": {"status": "not_run"}})
            return {"archive": str(archive), "manifest": str(manifest), "validation": {"status": "not_run"}}
        module = ModuleType("game_starter")
        module.create_project = Mock(side_effect=create_project)
        game_code = notebook_cell("game-export").replace("EXPORT_PLAYABLE_GAME = False", "EXPORT_PLAYABLE_GAME = True")
        with patch.dict(sys.modules, {"game_starter": module}), redirect_stdout(io.StringIO()):
            exec(game_code, self.namespace)
        module.create_project.assert_called_once()
        self.assertEqual(self.calls, [])
        character.write_bytes(b"changed-character")
        with self.assertRaisesRegex(ValueError, "changed after the action library"):
            self.namespace["selected_animation_result"]()

    def test_creation_outputs_must_belong_to_this_attempt(self):
        self.execute("secrets")
        root = self.folder / "actions"
        root.mkdir()
        other = self.folder / "other"
        other.mkdir()
        target = other / "character.glb"
        target.write_bytes(b"fixture")
        collect = self.namespace["creation_artifacts"]
        with self.assertRaisesRegex(RuntimeError, "inside this attempt"):
            collect({"status": "completed", "job_dir": str(other)}, root, {"character": target})
        with self.assertRaisesRegex(RuntimeError, "out-of-job artifact"):
            collect({"status": "completed", "job_dir": str(root)}, root, {"character": target})

    def test_synthetic_search_routes_complete_cycle_bvh_and_duration_to_motion(self):
        self.configure_commands()
        self.namespace.update(WORKFLOW="motion-demo", output_mesh=None)
        self.execute("motion-settings")
        self.namespace["RUN_MOTION_SEARCH"] = True
        self.execute("motion-inputs")
        def search(**kwargs):
            root = Path(kwargs["output_root"])
            root.mkdir(parents=True)
            result = {"candidates_evaluated": 2048, "best_score": .1, "baseline_score": .4,
                      "loop_motion_studio_duration_s": 4.5416667, "loop_keyframe_duration_s": 4.5}
            for key, name in (("best_bvh", "best.bvh"), ("best_loop_bvh", "best_loop.bvh"),
                              ("baseline_bvh", "baseline.bvh"), ("candidates_csv", "candidates.csv"),
                              ("report", "report.json")):
                path = root / name
                path.write_text("fixture")
                result[key] = str(path)
            return result
        module = ModuleType("motion_search")
        module.run_search = Mock(side_effect=search)
        with patch.dict(sys.modules, {"motion_search": module}):
            self.execute("motion-search")
            self.execute("motion-search")
        module.run_search.assert_called_once()
        self.assertEqual(self.namespace["motion_bvh"].name, "best_loop.bvh")
        self.assertEqual(self.namespace["MOTION_EFFECTIVE_DURATION"], 4.5416667)
        self.assertIn("best_bvh", self.namespace["search_result"].artifacts)

    def test_game_export_packages_character_without_engine_or_api(self):
        self.configure_commands()
        character = self.folder / "character.glb"
        character.write_bytes(b"fixture-animated-glb")
        self.namespace["motion_result"] = SimpleNamespace(artifacts={"character": character})
        def create_project(**kwargs):
            self.assertNotIn("godot_bin", kwargs)
            root = Path(kwargs["output_root"])
            root.mkdir(parents=True)
            archive, manifest = root / "playable.zip", root / "manifest.json"
            with zipfile.ZipFile(archive, "w") as output:
                output.writestr("godot/project.godot", "fixture")
            jobs.atomic_json(manifest, {"validation": {"status": "not_run"}})
            return {"archive": str(archive), "manifest": str(manifest), "validation": {"status": "not_run"}}
        module = ModuleType("game_starter")
        module.create_project = Mock(side_effect=create_project)
        code = notebook_cell("game-export").replace("EXPORT_PLAYABLE_GAME = False", "EXPORT_PLAYABLE_GAME = True")
        with patch.dict(sys.modules, {"game_starter": module}), redirect_stdout(io.StringIO()):
            exec(code, self.namespace)
            exec(code, self.namespace)
        module.create_project.assert_called_once()
        self.assertEqual(self.namespace["game_result"].data["validation"]["status"], "not_run")
        self.namespace["run_command"].assert_not_called()
        self.assertEqual(self.calls, [])


class ColabSetupTests(unittest.TestCase):
    def test_wrapper_preserves_home_and_strips_install_credentials(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            repo = folder / "repo"
            scripts = repo / "scripts"
            scripts.mkdir(parents=True)
            shutil.copy2(ROOT / "scripts/setup-colab.sh", scripts / "setup-colab.sh")
            (scripts / "node-pipeline.sh").write_text("""#!/usr/bin/env bash
python3 - "$@" <<'PY'
import json,os,sys
print(json.dumps({'args':sys.argv[1:], 'home':os.environ.get('HOME'),
    'work':os.environ.get('TRELLIS_FORGE_HOME'), 'conda':os.environ.get('TRELLIS_CONDA_BASE'),
    'api':os.environ.get('OPENAI_API_KEY'), 'hf':os.environ.get('HF_TOKEN'),
    'pythonpath':os.environ.get('PYTHONPATH')}))
PY
""")
            for command in (["git", "init", "-q"], ["git", "add", "scripts"],
                            ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                             "-c", "commit.gpgsign=false", "commit", "-qm", "fixture"]):
                subprocess.run(command, cwd=repo, check=True, capture_output=True)
            environment = dict(os.environ, OPENAI_API_KEY="fixture-api", HF_TOKEN="fixture-hf", PYTHONPATH="/fixture/kernel")
            run = subprocess.run(
                ["bash", str(scripts / "setup-colab.sh"), "--home", str(folder / "work"),
                 "--conda-base", str(folder / "conda")], env=environment,
                text=True, capture_output=True, check=True,
            )
            result = json.loads(run.stdout)
            self.assertEqual(result["home"], os.environ.get("HOME"))
            self.assertEqual(result["work"], str(folder / "work"))
            self.assertEqual(result["conda"], str(folder / "conda"))
            self.assertIsNone(result["api"])
            self.assertIsNone(result["hf"])
            self.assertIsNone(result["pythonpath"])
            self.assertEqual(result["args"][9], "setup")
            self.assertEqual(result["args"][13], "16gb")

    def test_turing_install_uses_xformers_and_skips_flash_attention(self):
        source = (ROOT / "scripts/node-pipeline.sh").read_text()
        block = source.split("  STAGE='install_attention_backend'\n", 1)[1]
        block = block.split("\n  STAGE='install_cuda_extensions'", 1)[0]
        for backend, expected, excluded in (("xformers", "xformers==0.0.29.post3", "flash-attn=="),
                                            ("flash_attn", "flash-attn==2.7.3", "xformers==")):
            with self.subTest(backend=backend):
                environment = dict(os.environ, ATTN_BACKEND=backend, SPARSE_ATTN_BACKEND=backend)
                result = subprocess.run(
                    ["bash", "-euc", 'python() { printf "%s\\n" "$*"; }\n' + block],
                    env=environment, text=True, capture_output=True, check=True,
                )
                self.assertIn(expected, result.stdout)
                self.assertNotIn(excluded, result.stdout)

    def test_setup_exits_after_kernel_checks_before_model_downloads(self):
        source = (ROOT / "scripts/node-pipeline.sh").read_text()
        block = source.split("STAGE='trellis_dependency_preflight'\n", 1)[1]
        block = block.split("# Validate gated FLUX read permission", 1)[0]
        program = 'check_trellis_dependencies() { :; }\npython() { printf "%s\\n" "$*"; }\n'
        program += block + '\nprintf "UNEXPECTED_MODEL_DOWNLOAD\\n"\n'
        environment = dict(os.environ, MODE="setup", SKIP_SETUP="1", REPO="/fixture/repo",
                           WORK="/fixture/work", CONDA_BASE="/fixture/conda")
        result = subprocess.run(["bash", "-euc", program], env=environment,
                                text=True, capture_output=True, check=True)
        self.assertIn("gpu_compat_check.py", result.stdout)
        self.assertNotIn("UNEXPECTED_MODEL_DOWNLOAD", result.stdout)


if __name__ == "__main__":
    unittest.main()
