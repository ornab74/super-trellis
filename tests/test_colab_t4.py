"""Offline notebook/installer checks; these never run CUDA or contact an API."""
from contextlib import redirect_stdout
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


def notebook_cell(name):
    notebook = json.loads(NOTEBOOK.read_text())
    return "".join(next(cell["source"] for cell in notebook["cells"] if cell["id"] == name))


class ColabNotebookTests(unittest.TestCase):
    def test_notebook_has_no_saved_outputs_and_all_cells_compile(self):
        notebook = json.loads(NOTEBOOK.read_text())
        self.assertEqual(notebook["nbformat"], 4)
        for cell in notebook["cells"]:
            if cell["cell_type"] == "code":
                self.assertIsNone(cell["execution_count"])
                self.assertEqual(cell["outputs"], [])
                compile("".join(cell["source"]), cell["id"], "exec")

    def test_default_image_workflow_downloads_no_flux(self):
        namespace = {}
        exec(notebook_cell("settings"), namespace)
        self.assertEqual(namespace["REFERENCE_MODE"], "upload")
        self.assertEqual(namespace["OPENAI_MODEL"], "gpt-6.3-astra")
        forge = Mock()
        namespace.update(forge_command=forge, FORGE_PYTHON="isolated-python", runtime_env={})
        exec(notebook_cell("models"), namespace)
        self.assertEqual([call.args[:2] for call in forge.call_args_list],
                         [("download", "trellis"), ("verify", "trellis")])

    def test_api_key_is_environment_only_and_errors_redact_it(self):
        secret = "fixture-api-key-not-a-real-credential"
        colab = ModuleType("google.colab")
        colab.userdata = SimpleNamespace(get=lambda name: secret if name == "OPENAI_API_KEY" else "")
        google = ModuleType("google")
        google.colab = colab
        namespace = dict(os=os, subprocess=subprocess, sys=sys, json=json,
                         REPO_DIR=ROOT, WORK_DIR=Path("/fixture/work"), OPENAI_MODEL="gpt-6.3-astra")
        result = SimpleNamespace(returncode=0, stdout='{"model":"gpt-6.3-astra"}', stderr="")
        output = io.StringIO()
        with patch.dict(sys.modules, {"google": google, "google.colab": colab}), \
                patch.dict(os.environ, {}, clear=True), \
                patch.object(subprocess, "run", return_value=result) as run, redirect_stdout(output):
            exec(notebook_cell("secrets"), namespace)
        arguments = run.call_args.args[0]
        self.assertNotIn(secret, repr(arguments))
        self.assertNotIn(secret, output.getvalue())
        self.assertEqual(run.call_args.kwargs["env"]["OPENAI_API_KEY"], secret)
        failed = SimpleNamespace(returncode=1, stdout="", stderr="failure containing " + secret)
        with patch.object(subprocess, "run", return_value=failed):
            with self.assertRaises(RuntimeError) as failure:
                namespace["forge_command"]("openai-check", capture=True)
        self.assertNotIn(secret, str(failure.exception))
        self.assertIn("[redacted]", str(failure.exception))
        # Cleanup must work even if setup failed before runtime_env was created.
        with redirect_stdout(io.StringIO()):
            exec(notebook_cell("cleanup"), namespace)
        self.assertNotIn("OPENAI_API_KEY", namespace["child_env"])

    def test_runtime_can_find_the_isolated_conda_executable(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            conda = folder / "miniforge"
            environment = conda / "envs" / "trellis2"
            (environment / "bin").mkdir(parents=True)
            for name in ("python", "nvcc"):
                (environment / "bin" / name).touch()
            work = folder / "work"
            (work / "logs").mkdir(parents=True)
            (work / "logs" / "gpu-compat.json").write_text('{"status":"passed"}')
            namespace = dict(Path=Path, os=os, json=json, subprocess=subprocess,
                             child_env={"PATH": "/usr/bin", "OPENAI_API_KEY": "fixture"},
                             REPO_DIR=ROOT, WORK_DIR=work, CONDA_DIR=conda, ENV_DIR=environment)
            with patch.object(subprocess, "run") as run, redirect_stdout(io.StringIO()):
                exec(notebook_cell("install"), namespace)
            runtime = namespace["runtime_env"]
            self.assertIn(str(conda / "bin"), runtime["PATH"].split(os.pathsep))
            self.assertEqual(runtime["CONDA_EXE"], str(conda / "bin" / "conda"))
            self.assertEqual(namespace["FORGE_PYTHON"], environment / "bin" / "python")
            self.assertNotIn("OPENAI_API_KEY", run.call_args.kwargs["env"])

    def test_world_archive_contains_common_evidence(self):
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            for name in ("logs/gpu-compat.json", "assets/openai-asset-brief.json",
                         "assets/openai-asset-brief.audit.json", "source_commit.txt",
                         "worlds/fixture.zip"):
                path = work / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("fixture")
            files = Mock()
            namespace = dict(WORK_DIR=work, WORKFLOW="world", files=files,
                             world_archive=work / "worlds" / "fixture.zip")
            with redirect_stdout(io.StringIO()):
                exec(notebook_cell("download"), namespace)
            with zipfile.ZipFile(namespace["result_archive"]) as archive:
                self.assertEqual(set(archive.namelist()), {
                    "logs/gpu-compat.json", "assets/openai-asset-brief.json",
                    "assets/openai-asset-brief.audit.json", "source_commit.txt",
                    "worlds/fixture.zip",
                })
            files.download.assert_called_once_with(str(namespace["result_archive"]))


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
