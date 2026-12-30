"""Offline tests of the CUDA gate's reporting and dependency policy.

These tests deliberately do not emulate kernels or claim GPU validation.
"""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

FORGE_DIR = Path(__file__).resolve().parents[1] / "forge"
sys.path.insert(0, str(FORGE_DIR))
import gpu_compat_check as check


class GPUCompatCheckTests(unittest.TestCase):
    def test_module_import_does_not_load_gpu_or_model_libraries(self):
        code = (
            "import sys; sys.path.insert(0, sys.argv[1]); import gpu_compat_check; "
            "assert not any(name in sys.modules for name in "
            "('torch', 'triton', 'xformers', 'cumesh', 'nvdiffrast', 'huggingface_hub', 'trellis2'))"
        )
        result = subprocess.run([sys.executable, "-c", code, str(FORGE_DIR)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_t4_requires_matching_runtime_and_extension_versions(self):
        hardware = {"native_bfloat16": False}
        versions = {**check.T4_VERSIONS, "torch": "2.6.0+cu124"}
        check.require_supported_versions(versions, hardware)
        for package, replacement in (
            ("torch", "2.7.0+cu126"), ("cuda", "12.6"), ("triton", "3.3.0"),
            ("xformers", "0.0.30"), ("xformers", None),
        ):
            with self.subTest(package=package, replacement=replacement):
                with self.assertRaisesRegex(RuntimeError, package):
                    check.require_supported_versions({**versions, package: replacement}, hardware)

    def test_t4_pins_do_not_replace_the_standard_ampere_stack(self):
        check.require_supported_versions({"torch": "2.9.0", "cuda": "12.8"},
                                         {"native_bfloat16": True})

    def test_source_revision_is_verified_before_execution(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp)
            (source / "trellis2/modules/sparse").mkdir(parents=True)
            with patch.object(check.subprocess, "check_output", return_value="wrong\n"):
                with self.assertRaisesRegex(RuntimeError, "Unexpected TRELLIS"):
                    check.verify_source(source)
            with patch.object(check.subprocess, "check_output", return_value=check.SOURCE_COMMIT + "\n"):
                self.assertEqual(check.verify_source(source), source.resolve())

    def test_checks_pass_only_after_synchronization(self):
        events, results = [], []

        def synchronize():
            self.assertEqual(results[-1]["status"], "running")
            events.append("synchronize")

        def operation():
            events.append("kernel")
            return {"scope": "offline orchestration test"}

        with redirect_stderr(io.StringIO()):
            check.run_checks([("first", operation), ("second", operation)], synchronize, results)
        self.assertEqual(events, ["kernel", "synchronize", "kernel", "synchronize"])
        self.assertEqual([entry["status"] for entry in results], ["passed", "passed"])
        self.assertEqual(results[-1]["detail"], {"scope": "offline orchestration test"})

    def test_async_failure_stops_checks_and_preserves_failed_stage(self):
        results, later_calls = [], []

        def synchronize():
            raise RuntimeError("asynchronous kernel error")

        with redirect_stderr(io.StringIO()), self.assertRaises(check.CheckFailure) as raised:
            check.run_checks([("bad_kernel", lambda: None),
                              ("later", lambda: later_calls.append(True))], synchronize, results)
        self.assertEqual(raised.exception.stage, "bad_kernel")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["status"], "failed")
        self.assertIn("asynchronous kernel error", results[0]["error"])
        self.assertEqual(later_calls, [])

    def test_failure_receipt_retains_completed_checks_and_returns_nonzero(self):
        def preflight(source, profile, receipt):
            def fail():
                raise RuntimeError("unsupported kernel")
            check.run_checks([("first", lambda: {"ok": True}), ("second", fail)],
                             lambda: None, receipt["checks"])

        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "logs/check.json"
            with patch.object(check, "preflight", preflight), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                status = check.main(["--source", temp, "--output", str(output), "--memory-profile", "16gb"])
            receipt = json.loads(output.read_text())
        self.assertEqual(status, 1)
        self.assertEqual(receipt["status"], "failed")
        self.assertEqual(receipt["stage"], "second")
        self.assertEqual([entry["status"] for entry in receipt["checks"]], ["passed", "failed"])
        self.assertIn("No model weights are loaded", receipt["limitation"])

    def test_missing_source_writes_failure_without_importing_torch(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "check.json"
            with redirect_stdout(io.StringIO()):
                status = check.main(["--source", str(Path(temp) / "absent"), "--output", str(output),
                                     "--memory-profile", "16gb"])
            receipt = json.loads(output.read_text())
        self.assertEqual(status, 1)
        self.assertEqual(receipt["stage"], "source")
        self.assertEqual(receipt["checks"], [])
        self.assertIn("pinned TRELLIS.2 checkout", receipt["error"])

    def test_dependency_banners_do_not_corrupt_stdout_receipt(self):
        def preflight(source, profile, receipt):
            print("dependency backend banner")
            raise RuntimeError("offline test failure")

        out, err = io.StringIO(), io.StringIO()
        with patch.object(check, "preflight", preflight), redirect_stdout(out), redirect_stderr(err):
            status = check.main(["--source", "/unused", "--memory-profile", "16gb"])
        self.assertEqual(status, 1)
        self.assertEqual(json.loads(out.getvalue())["status"], "failed")
        self.assertIn("dependency backend banner", err.getvalue())


if __name__ == "__main__":
    unittest.main()
