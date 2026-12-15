"""Offline coverage of the 16 GB launcher preflight and interactive workflow."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import history_vault
import trellis_tui as tui


class MemoryTuiTests(unittest.TestCase):
    def test_default_preserves_standard_settings(self):
        session = tui.Session()
        self.assertEqual((session.memory_profile, session.quality, session.planner),
                         ("standard", "quality", "muse"))

    def test_profile_reaches_launcher_with_bounded_settings(self):
        session = tui.Session("16gb")
        session.target = "worker@gpu.example.invalid"
        # A stale high-memory preference must not escape the selected profile.
        session.quality, session.planner, session.muse_profile = "ultra", "muse", "deep"
        with patch.object(tui, "execute", return_value=0) as execute:
            tui.launch(None, session, "assets", "A low-poly wooden chair")
        args = execute.call_args.args[1]
        for flag, expected in (("--memory-profile", "16gb"), ("--quality", "draft"),
                               ("--planner", "deterministic"), ("--muse-profile", "fast")):
            self.assertEqual(args[args.index(flag) + 1], expected)

    def test_unsupported_workflows_never_launch(self):
        session = tui.Session("16gb")
        session.target = "worker@gpu.example.invalid"
        for mode in ("advanced", "agent", "review", "mechanic", "cycle"):
            with self.subTest(mode=mode), patch.object(tui, "execute") as execute:
                tui.launch(None, session, mode, "existing-world")
                execute.assert_not_called()
                self.assertIn("standard", session.note)

    def test_openai_planner_is_preserved_for_asset_generation(self):
        session = tui.Session("16gb")
        session.target = "worker@gpu.example.invalid"
        session.planner = "openai"
        with patch.object(tui, "execute", return_value=0) as execute:
            tui.launch(None, session, "assets", "A low-poly wooden chair")
        args = execute.call_args.args[1]
        self.assertEqual(args[args.index("--planner") + 1], "openai")
        self.assertEqual(history_vault.validate_settings(tui.snapshot(session))["planner"], "openai")

    def test_history_keeps_profile_and_normalizes_conflicting_settings(self):
        session = tui.Session()
        tui.restore_settings(session, {"memory_profile": "16gb", "quality": "ultra",
                                       "planner": "muse", "muse_profile": "deep"})
        snapshot = tui.snapshot(session)
        self.assertEqual(snapshot["memory_profile"], "16gb")
        self.assertEqual(snapshot["quality"], "draft")
        self.assertEqual(snapshot["planner"], "deterministic")
        self.assertEqual(snapshot["muse_profile"], "fast")
        self.assertEqual(history_vault.validate_settings(snapshot), snapshot)
        # Records from before memory profiles must not remove an active limit.
        tui.restore_settings(session, {"quality": "ultra", "planner": "muse"})
        self.assertEqual((session.memory_profile, session.quality), ("16gb", "draft"))


class MemoryNodePreflightTests(unittest.TestCase):
    def run_preflight(self, *, profile="16gb", total=16376, free=15360, recorded_muse=False):
        source = (ROOT / "scripts/node-pipeline.sh").read_text()
        # Run the actual hardware gate without setup, downloads or SSH.
        block = source.split('echo "START $RUN_ID on $(hostname)"\n', 1)[1]
        block = block.split('command -v git >/dev/null', 1)[0]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "nvidia-smi").write_text(
                '#!/usr/bin/env bash\n'
                'case "$1" in\n'
                '  --query-gpu=memory.total) echo "$TEST_TOTAL_MIB";;\n'
                '  --query-gpu=memory.free) echo "$TEST_FREE_MIB";;\n'
                '  *) echo "Mock NVIDIA, $TEST_TOTAL_MIB MiB, $TEST_FREE_MIB MiB";;\n'
                'esac\n')
            (root / "nvidia-smi").chmod(0o755)
            if recorded_muse:
                (root / "jobs").mkdir()
                (root / "jobs/muse.pid.json").write_text('{"pid": 42}\n')
            environment = dict(os.environ, MEMORY_PROFILE=profile, WORK=str(root),
                               TEST_TOTAL_MIB=str(total), TEST_FREE_MIB=str(free),
                               PATH=str(root) + os.pathsep + os.environ["PATH"])
            return subprocess.run(["bash", "-euc", block], env=environment,
                                  text=True, capture_output=True, check=False)

    def test_16gb_card_accepted_only_with_low_memory_profile(self):
        self.assertEqual(self.run_preflight().returncode, 0)
        self.assertEqual(self.run_preflight(total=15109, free=14000).returncode, 0)
        standard = self.run_preflight(profile="standard")
        self.assertEqual(standard.returncode, 3)
        self.assertIn("--memory-profile 16gb", standard.stderr)

    def test_small_busy_and_recorded_planner_gpus_fail_before_inference(self):
        for options, message in (({"total": 12288}, "14500 MiB"),
                                 ({"free": 9000}, "14000 MiB free"),
                                 ({"recorded_muse": True}, "muse-stop")):
            with self.subTest(options=options):
                result = self.run_preflight(**options)
                self.assertEqual(result.returncode, 3)
                self.assertIn(message, result.stderr)


if __name__ == "__main__":
    unittest.main()
