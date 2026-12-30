"""Offline project/cache/logging tests. No paid APIs, model downloads or CUDA."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "forge"))
import colab_jobs as jobs


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name)
        self.messages = []
        self.job = jobs.ProjectJob(self.folder / "work", "chest", "v1", "source-a", emit=self.messages.append)
        self.calls = 0

    def paid_output(self, context):
        context.mark_billable()
        self.calls += 1
        image = context.directory / "reference.png"
        image.write_bytes(b"fixture image " + str(self.calls).encode())
        receipt = context.directory / "receipt.json"
        jobs.atomic_json(receipt, {"model": "fixture", "result_sha256": jobs.digest(image)})
        return {"artifacts": {"image": image, "receipt": receipt}, "data": {"request_count": self.calls}}

    def test_matching_paid_stage_is_reused_across_sessions_without_executor(self):
        request = {"model": "fixture", "prompt": "A wooden chest", "quality": "medium"}
        original = self.job.run_stage("reference", request, self.paid_output, paid=True)
        restored = jobs.ProjectJob(self.folder / "work", "chest", "v1", "source-b", emit=self.messages.append)
        no_request = Mock(side_effect=AssertionError("A cached stage must not call the API"))
        result = restored.run_stage("reference", dict(reversed(list(request.items()))), no_request, paid=True)
        self.assertTrue(result.reused)
        self.assertEqual(original.artifacts, result.artifacts)
        no_request.assert_not_called()
        self.assertEqual(self.calls, 1)
        self.assertEqual(restored.manifest["source_commits"], ["source-a", "source-b"])
        self.assertGreaterEqual(original.record["elapsed_seconds"], 0)
        self.assertIn("no new paid request", "\n".join(self.messages))

    def test_changed_paid_input_requires_force_and_preserves_older_attempt(self):
        first = self.job.run_stage("brief", {"prompt": "chest"}, self.paid_output, paid=True)
        old_bytes = first.artifacts["image"].read_bytes()
        with self.assertRaisesRegex(jobs.ResumeBlocked, "settings changed"):
            self.job.run_stage("brief", {"prompt": "humanoid"}, self.paid_output, paid=True)
        self.assertEqual(self.calls, 1)
        second = self.job.run_stage("brief", {"prompt": "humanoid"}, self.paid_output, paid=True, force=True)
        self.assertFalse(second.reused)
        self.assertEqual(self.calls, 2)
        self.assertEqual(first.artifacts["image"].read_bytes(), old_bytes)
        self.assertNotEqual(first.artifacts["image"].parent, second.artifacts["image"].parent)
        self.assertEqual(len(self.job.manifest["stages"]["brief"]), 2)

    def test_missing_or_modified_paid_artifact_never_silently_rebills(self):
        for mutation in ("missing", "modified"):
            with self.subTest(mutation=mutation):
                stage = "reference-" + mutation
                result = self.job.run_stage(stage, {"prompt": "chest"}, self.paid_output, paid=True)
                if mutation == "missing":
                    result.artifacts["receipt"].unlink()
                else:
                    # Same-size corruption must be detected by SHA-256, not just stat size.
                    old = result.artifacts["image"].read_bytes()
                    result.artifacts["image"].write_bytes(b"X" * len(old))
                before = self.calls
                with self.assertRaisesRegex(jobs.ResumeBlocked, "missing or changed"):
                    self.job.run_stage(stage, {"prompt": "chest"}, self.paid_output, paid=True)
                self.assertEqual(self.calls, before)

    def test_failed_or_interrupted_paid_request_requires_explicit_retry(self):
        for error in (RuntimeError("provider outcome unknown"), KeyboardInterrupt()):
            stage = "failure" if isinstance(error, RuntimeError) else "interrupted"
            def fail(context):
                context.mark_billable()
                (context.directory / "partial.json").write_text('{"received":true}')
                raise error
            with self.assertRaises(type(error)):
                self.job.run_stage(stage, {"prompt": "chest"}, fail, paid=True)
            record = self.job.manifest["stages"][stage][-1]
            self.assertIn(record["status"], ("failed", "interrupted"))
            self.assertTrue(record["billing_started"])
            self.assertTrue(record["artifacts"])
            with self.assertRaisesRegex(jobs.ResumeBlocked, "billing outcome may be uncertain"):
                self.job.run_stage(stage, {"prompt": "chest"}, self.paid_output, paid=True)
        self.assertEqual(self.calls, 0)

    def test_crashed_running_stage_and_paid_flag_downgrade_are_blocked(self):
        result = self.job.run_stage("image", {"prompt": "chest"}, self.paid_output, paid=True)
        result.record["status"] = "running"
        self.job._save()
        restored = jobs.ProjectJob(self.folder / "work", "chest", "v1", "source-a", emit=self.messages.append)
        with self.assertRaises(jobs.ResumeBlocked):
            restored.run_stage("image", {"prompt": "chest"}, self.paid_output, paid=False)
        self.assertEqual(self.calls, 1)

    def test_failure_before_billable_boundary_can_be_retried_without_force(self):
        def no_key(context):
            raise RuntimeError("No key entered; no request issued")
        with self.assertRaises(RuntimeError):
            self.job.run_stage("brief", {"prompt": "chest"}, no_key, paid=True)
        result = self.job.run_stage("brief", {"prompt": "chest"}, self.paid_output, paid=True)
        self.assertFalse(result.reused)
        self.assertEqual(self.calls, 1)

    def test_local_stage_can_regenerate_changed_input_without_touching_prior_output(self):
        def local(context):
            path = context.directory / "mesh.glb"
            path.write_bytes(b"fixture-mesh")
            return {"artifacts": {"mesh": path}}
        first = self.job.run_stage("mesh", {"seed": 1}, local)
        second = self.job.run_stage("mesh", {"seed": 2}, local)
        self.assertNotEqual(first.artifacts["mesh"], second.artifacts["mesh"])
        self.assertTrue(first.artifacts["mesh"].is_file())

    def test_credentials_cannot_enter_metadata_and_errors_are_redacted(self):
        self.job.set_secrets(["fixture-private-value"])
        for request in ({"OPENAI_API_KEY": "fixture"}, {"prompt": "fixture-private-value"}):
            with self.assertRaises(ValueError):
                self.job.run_stage("brief", request, self.paid_output, paid=True)
        def failed(context):
            raise RuntimeError("Problem containing fixture-private-value")
        with self.assertRaisesRegex(RuntimeError, r"\[redacted\]"):
            self.job.run_stage("broken", {"public": True}, failed)
        self.assertNotIn("fixture-private-value", self.job.manifest_path.read_text())
        self.assertNotIn("fixture-private-value", "\n".join(self.messages))

    def test_artifacts_cannot_escape_the_attempt_or_use_symlinks(self):
        outside = self.folder / "outside.txt"
        outside.write_text("fixture")
        def escape(context):
            return {"artifacts": {"file": outside}}
        with self.assertRaisesRegex(ValueError, "attempt directory"):
            self.job.run_stage("escape", {}, escape)
        def linked(context):
            path = context.directory / "linked.txt"
            path.symlink_to(outside)
            return {"artifacts": {"file": path}}
        with self.assertRaisesRegex(ValueError, "symlinks"):
            self.job.run_stage("linked", {}, linked)
        self.assertEqual(outside.read_text(), "fixture")

    def test_stage_lock_prevents_a_second_job_from_starting(self):
        other = jobs.ProjectJob(self.folder / "work", "chest", "v1", "source-a", emit=self.messages.append)
        with self.job._lock(self.job.root / ".project.lock"):
            with self.assertRaisesRegex(RuntimeError, "Another job"):
                other.run_stage("image", {}, self.paid_output, paid=True)
        with self.job.workspace_lock():
            with self.assertRaisesRegex(RuntimeError, "Another job"):
                with other.workspace_lock():
                    self.fail("The shared workspace lock must be exclusive")
        self.assertEqual(self.calls, 0)

    def test_drive_restore_verifies_hashes_and_excludes_weights_and_credentials(self):
        mirror = self.folder / "drive"
        mirror.mkdir()
        original = jobs.ProjectJob(self.folder / "one", "asset", "v1", "a", mirror_root=mirror, emit=self.messages.append)
        self.job = original
        result = original.run_stage("reference", {"prompt": "chest"}, self.paid_output, paid=True)
        (original.work_root / "models").mkdir()
        (original.work_root / "models" / "large.bin").write_bytes(b"not-project-evidence")
        archive = original.package()
        restored = jobs.ProjectJob(self.folder / "two", "asset", "v1", "b", mirror_root=mirror, emit=self.messages.append)
        cached = restored.run_stage("reference", {"prompt": "chest"}, Mock(side_effect=AssertionError), paid=True)
        self.assertTrue(cached.reused)
        self.assertEqual(jobs.digest(cached.artifacts["image"]), jobs.digest(result.artifacts["image"]))
        self.assertTrue((restored.root / archive.relative_to(original.root)).is_file())
        self.assertFalse((mirror / "asset" / "v1" / "models").exists())
        with zipfile.ZipFile(archive) as zipped:
            self.assertIn("artifact_inventory.json", zipped.namelist())
            self.assertIn("project.json", zipped.namelist())
            self.assertFalse(any("large.bin" in name for name in zipped.namelist()))

    def test_corrupt_drive_artifact_preserves_paid_history_and_blocks_rebill(self):
        mirror = self.folder / "drive"
        mirror.mkdir()
        original = jobs.ProjectJob(self.folder / "one", "asset", "v1", "a", mirror_root=mirror, emit=self.messages.append)
        self.job = original
        result = original.run_stage("reference", {}, self.paid_output, paid=True)
        remote = original.mirror / result.artifacts["image"].relative_to(original.root)
        remote.write_bytes(b"corrupted")
        restored = jobs.ProjectJob(self.folder / "two", "asset", "v1", "a", mirror_root=mirror, emit=self.messages.append)
        with self.assertRaises(jobs.ResumeBlocked):
            restored.run_stage("reference", {}, self.paid_output, paid=True)
        self.assertEqual(self.calls, 1)
        self.assertTrue(restored.manifest["stages"]["reference"])

    def test_package_refuses_changed_evidence_and_preserves_valid_receipts(self):
        result = self.job.run_stage("reference", {}, self.paid_output, paid=True)
        archive = self.job.package()
        with zipfile.ZipFile(archive) as zipped:
            inventory = json.loads(zipped.read("artifact_inventory.json"))
            for item in inventory["files"]:
                self.assertIn(item["path"], zipped.namelist())
                self.assertEqual(len(zipped.read(item["path"])), item["bytes"])
        result.artifacts["receipt"].write_text("changed")
        with self.assertRaisesRegex(RuntimeError, "changed/missing"):
            self.job.package()

    def test_drive_failure_after_paid_success_preserves_a_reusable_local_result(self):
        mirror = self.folder / "drive"
        mirror.mkdir()
        job = jobs.ProjectJob(self.folder / "one", "asset", "v1", "a", mirror_root=mirror, emit=self.messages.append)
        original_sync = job._sync
        def disconnected_after_success():
            attempts = job.manifest["stages"].get("reference", [])
            if attempts and attempts[-1]["status"] == "complete":
                raise OSError("Drive disconnected")
            original_sync()
        with patch.object(job, "_sync", side_effect=disconnected_after_success):
            result = job.run_stage("reference", {}, self.paid_output, paid=True)
            self.assertEqual(result.record["status"], "complete")
            cached = job.run_stage("reference", {}, Mock(side_effect=AssertionError), paid=True)
            self.assertTrue(cached.reused)
        self.assertEqual(job.manifest["mirror_sync"]["status"], "pending")
        # A later session with the same local disk can safely finish the pending sync.
        reopened = jobs.ProjectJob(self.folder / "one", "asset", "v1", "a", mirror_root=mirror, emit=self.messages.append)
        self.assertEqual(reopened.manifest["mirror_sync"]["status"], "synced")
        self.assertEqual(self.calls, 1)

    def test_drive_failure_before_paid_command_does_not_mark_it_as_billed(self):
        mirror = self.folder / "drive"
        mirror.mkdir()
        job = jobs.ProjectJob(self.folder / "one", "asset", "v1", "a", mirror_root=mirror, emit=self.messages.append)
        original_sync = job._sync
        def fail_boundary():
            attempts = job.manifest["stages"].get("reference", [])
            if attempts and attempts[-1].get("billing_started"):
                raise OSError("Drive full before request")
            original_sync()
        with patch.object(job, "_sync", side_effect=fail_boundary):
            with self.assertRaises(jobs.MirrorSyncError):
                job.run_stage("reference", {}, self.paid_output, paid=True)
        self.assertFalse(job.manifest["stages"]["reference"][-1]["billing_started"])
        self.assertEqual(self.calls, 0)
        result = job.run_stage("reference", {}, self.paid_output, paid=True)
        self.assertFalse(result.reused)
        self.assertEqual(self.calls, 1)

    def test_explicit_replacement_can_export_even_if_an_older_artifact_was_lost(self):
        first = self.job.run_stage("reference", {}, self.paid_output, paid=True)
        lost = first.artifacts["image"]
        lost.unlink()
        replacement = self.job.run_stage("reference", {}, self.paid_output, paid=True, force=True)
        archive = self.job.package()
        with zipfile.ZipFile(archive) as zipped:
            excluded = json.loads(zipped.read("excluded_historical_artifacts.json"))
            self.assertEqual([item["path"] for item in excluded], [lost.relative_to(self.job.root).as_posix()])
            self.assertIn(replacement.artifacts["image"].relative_to(self.job.root).as_posix(), zipped.namelist())


class LiveCommandTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name)

    def test_progress_redaction_handles_split_pipe_reads_and_preserves_final_json(self):
        log = self.folder / "run.log"
        messages = []
        secret = "fixture-super-secret"
        program = "import sys,time;sys.stderr.write('progress fixture-');sys.stderr.flush();time.sleep(.08);sys.stderr.write('super-secret\\n');sys.stderr.flush();print('{\\\"result\\\": \\\"ready\\\"}')"
        output = jobs.run_command([sys.executable, "-u", "-c", program], log=log, secrets=[secret],
                                  show_stdout=False, emit=messages.append, heartbeat_seconds=.03)
        self.assertEqual(jobs.parse_json_output(output), {"result": "ready"})
        self.assertNotIn(secret, log.read_text())
        self.assertNotIn(secret, "\n".join(messages))
        self.assertIn("progress [redacted]", "\n".join(messages))
        self.assertTrue(any("Still active" in line for line in messages))

    def test_nested_log_tail_follows_new_motion_folder(self):
        folder = self.folder / "motion"
        folder.mkdir()
        messages = []
        program = ("from pathlib import Path;import sys,time;"
                   "p=Path(sys.argv[1])/'motion-fixture';p.mkdir();"
                   "f=(p/'blender.log').open('w');f.write('Frame 1 complete\\n');f.flush();"
                   "time.sleep(.35);f.write('Frame 2 complete\\n');f.close();print('{}')")
        jobs.run_command([sys.executable, "-u", "-c", program, str(folder)], log=self.folder / "outer.log",
                         show_stdout=False, emit=messages.append, follow_globs=[folder / "motion-*" / "blender.log"])
        self.assertIn("Frame 1 complete", messages)
        self.assertIn("Frame 2 complete", messages)

    def test_failed_child_returns_redacted_error_and_saves_progress(self):
        log = self.folder / "failure.log"
        program = "import sys;print('saved progress');sys.stderr.write('bad fixture-key\\n');sys.exit(3)"
        with self.assertRaisesRegex(RuntimeError, "exit 3") as raised:
            jobs.run_command([sys.executable, "-c", program], log=log, secrets=["fixture-key"], emit=lambda _: None)
        self.assertNotIn("fixture-key", str(raised.exception))
        self.assertIn("saved progress", log.read_text())
        self.assertIn("[redacted]", log.read_text())

    def test_timeout_stops_the_started_child_without_a_retry(self):
        log = self.folder / "timeout.log"
        with self.assertRaises(TimeoutError):
            jobs.run_command([sys.executable, "-u", "-c", "import time;print('started');time.sleep(30)"],
                             log=log, timeout=.1, emit=lambda _: None)
        self.assertEqual(log.read_text().count("started"), 1)

    def test_final_json_parser_accepts_forge_progress_but_rejects_incomplete_output(self):
        self.assertEqual(jobs.parse_json_output('[exec] command ...\n{\n  "glb": "fixture.glb"\n}\n'), {"glb": "fixture.glb"})
        with self.assertRaises(RuntimeError):
            jobs.parse_json_output('{"result":true}\nnot final JSON')

    def test_provider_audits_are_preserved_when_later_gpu_work_fails(self):
        source = self.folder / "shared"
        source.mkdir()
        unchanged = source / "old.json"
        unchanged.write_text('{"old":true}')
        destination = self.folder / "attempt" / "planning"
        with self.assertRaisesRegex(RuntimeError, "CUDA failure"):
            with jobs.preserve_changed_evidence([source / "*.json"], destination) as artifacts:
                (source / "new.json").write_text('{"provider":"fixture","billed":true}')
                raise RuntimeError("CUDA failure after successful planning")
        self.assertEqual(len(artifacts), 1)
        saved = next(iter(artifacts.values()))
        self.assertTrue(saved.is_file())
        self.assertEqual(jobs.read_json(saved)["provider"], "fixture")
        self.assertFalse(any(path.name.endswith("old.json") for path in artifacts.values()))


class ResourceTests(unittest.TestCase):
    def test_t4_gpu_and_disk_are_gates_while_low_ram_is_a_warning(self):
        report = {"gpus": [{"name": "T4", "total_mib": 15109, "free_mib": 14500}],
                  "ram_total_gib": 12.7, "ram_available_gib": 10, "disk_free_gib": 75}
        result = jobs.resource_issues(report, required_disk_gib=60)
        self.assertEqual(result["errors"], [])
        self.assertTrue(result["warnings"])
        self.assertIn("no minimum has been measured", result["warnings"][0])
        for replacement in ({"disk_free_gib": 2}, {"gpus": []},
                            {"gpus": [{"name": "T4", "total_mib": 15109, "free_mib": 13999}]}):
            changed = dict(report, **replacement)
            self.assertTrue(jobs.resource_issues(changed, required_disk_gib=60)["errors"])
        self.assertEqual(jobs.resource_issues(dict(report, gpus=[]), require_gpu=False)["errors"], [])

    def test_download_budget_uses_metadata_and_counts_only_missing_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            model = root / "models" / "microsoft--TRELLIS.2-4B"
            model.mkdir(parents=True)
            (model / "already.bin").write_bytes(b"1234")
            metadata = {"sha": "fixture-revision", "siblings": [
                {"rfilename": "already.bin", "size": 4},
                {"rfilename": "missing.bin", "lfs": {"size": 8 * jobs.GIB}},
                {"rfilename": "config.json", "size": 128},
            ]}
            fetch = Mock(return_value=metadata)
            budget = jobs.download_budget(root, fetch=fetch, environment_ready=True)
            self.assertEqual(budget["models"][0]["remaining_bytes"], 8 * jobs.GIB + 128)
            self.assertAlmostEqual(budget["required_disk_gib"], 20, places=1)
            self.assertEqual(fetch.call_count, 1)
            self.assertIn("microsoft/TRELLIS.2-4B", fetch.call_args.args[0])
            self.assertNotIn("flux", str(budget).lower())

    def test_missing_file_size_or_traversal_never_yields_an_optimistic_budget(self):
        with tempfile.TemporaryDirectory() as temporary:
            for metadata in ({"siblings": [{"rfilename": "weights.bin"}]},
                             {"siblings": [{"rfilename": "../outside", "size": 10}]}):
                with self.assertRaises((RuntimeError, ValueError)):
                    jobs.download_budget(temporary, fetch=lambda _: metadata)


if __name__ == "__main__":
    unittest.main()
