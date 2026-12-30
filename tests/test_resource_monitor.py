"""Actual CPU allocation/descendant tests plus GPU CSV protocol fixtures.

The simulated nvidia-smi stream checks parsing/lifecycle only. No GPU fit is
claimed by this test suite.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"forge"))
import resource_monitor as resources
import colab_jobs


class ResourceMonitorTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_actual_child_allocation_is_measured_and_missing_gpu_is_not_zero(self):
        code = "import time; value=bytearray(48*1024*1024); time.sleep(.45)"
        process = subprocess.Popen([sys.executable, "-c", code])
        self.addCleanup(lambda: process.poll() is None and process.kill())
        with patch.object(resources.shutil, "which", return_value=None):
            monitor = resources.ResourceMonitor(process.pid, self.root/"memory.json", interval=.02).start()
        self.assertEqual(process.wait(timeout=5), 0)
        report = monitor.finish(returncode=0)
        self.assertGreaterEqual(report["host"]["sampled_peak_tree_rss_bytes"], 48*1024**2)
        self.assertGreaterEqual(report["host"]["largest_observed_process_hwm_bytes"], 48*1024**2)
        self.assertEqual(report["gpu"]["status"], "unavailable")
        self.assertIsNone(report["gpu"]["sampled_peak_used_mib"])
        self.assertGreater(report["host"]["samples"], 2)
        self.assertEqual(report, json.loads((self.root/"memory.json").read_text()))
        self.assertEqual(monitor.finish(returncode=0), report)

    def test_actual_grandchild_is_included_and_row_cap_does_not_cap_peak_tracking(self):
        child = "import time; value=bytearray(40*1024*1024); time.sleep(.45)"
        parent = "import subprocess,sys; child=subprocess.Popen([sys.executable,'-c',"+repr(child)+"]); child.wait()"
        process = subprocess.Popen([sys.executable, "-c", parent])
        self.addCleanup(lambda: process.poll() is None and process.kill())
        monitor = resources.ResourceMonitor(process.pid, self.root/"tree.json", interval=.02, gpu=False, max_rows=2).start()
        process.wait(timeout=5)
        report = monitor.finish(returncode=process.returncode)
        self.assertGreaterEqual(report["host"]["observed_process_identities"], 2)
        self.assertGreaterEqual(report["host"]["sampled_peak_tree_rss_bytes"], 40*1024**2)
        self.assertEqual(report["samples"]["rows"], 2)
        self.assertGreater(report["samples"]["omitted_rows"], 0)
        self.assertEqual(report["gpu"]["status"], "not_requested")

    def test_gpu_protocol_handles_unknown_fields_and_rejects_impossible_readings(self):
        row = resources.parse_gpu_line('0, GPU-fixture, Tesla T4, 15360, 12000, 3360, 99')
        self.assertEqual(row["used_mib"], 12000)
        unsupported = resources.parse_gpu_line('0, GPU-fixture, Tesla T4, 15360, N/A, N/A, [Not Supported]')
        self.assertIsNone(unsupported["used_mib"])
        self.assertIsNone(unsupported["utilization_percent"])
        for line in ('Xid driver message', '0, GPU-x, T4, 15360, 20000, 0, 10',
                     '0, GPU-x, T4, 0, 0, 0, 0'):
            self.assertIsNone(resources.parse_gpu_line(line))

    def test_simulated_gpu_stream_preserves_peak_and_monitor_process_exits(self):
        binary = self.root/"fake-smi"
        binary.write_text("#!"+sys.executable+"\nimport time\n"
                          "print('0, GPU-fixture, Simulated T4, 15360, 100, 15260, 0',flush=True)\n"
                          "time.sleep(.08)\n"
                          "print('0, GPU-fixture, Simulated T4, 15360, 14000, 1360, 95',flush=True)\n"
                          "time.sleep(5)\n")
        binary.chmod(0o755)
        process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(.3)"])
        self.addCleanup(lambda: process.poll() is None and process.kill())
        monitor = resources.ResourceMonitor(process.pid, self.root/"gpu-protocol.json", interval=.02,
                                             nvidia_smi=str(binary)).start()
        process.wait(timeout=5)
        report = monitor.finish(returncode=0)
        self.assertEqual(report["gpu"]["sampled_peak_used_mib"], 14000)
        self.assertEqual(report["gpu"]["minimum_sampled_free_mib"], 1360)
        self.assertEqual(report["gpu"]["samples"], 2)
        self.assertIsNotNone(monitor.process.poll())

    def test_stat_parser_handles_parentheses_and_pid_reuse_is_not_followed(self):
        def write_process(pid, parent, started, rss):
            folder = self.root/str(pid); folder.mkdir(exist_ok=True)
            tail = ["S", str(parent), "1", "1"]+["0"]*15+[str(started), "0", "0"]
            (folder/"stat").write_text(str(pid)+" (odd ) process name) "+" ".join(tail))
            (folder/"status").write_text(f"VmRSS: {rss} kB\nVmHWM: {rss} kB\n")
        (self.root/"meminfo").write_text("MemAvailable: 1000000 kB\n")
        write_process(100, 1, 50, 100)
        sampler = resources.ProcessTreeSampler(100, proc_root=self.root)
        self.assertEqual(sampler.sample()["rss_sum_bytes"], 100*1024)
        write_process(100, 1, 999, 99999)
        self.assertIsNone(sampler.sample()["rss_sum_bytes"])

    def test_failed_logged_command_keeps_resource_receipt_without_secrets(self):
        log = self.root/"worker.log"
        receipt = self.root/"worker.resources.json"
        with self.assertRaisesRegex(RuntimeError, "exit 7"):
            colab_jobs.run_command([sys.executable, "-c", "import time,sys; print('fixture-secret'); time.sleep(.12); sys.exit(7)"],
                                   log=log, secrets=["fixture-secret"], resource_log=receipt,
                                   resource_gpu=False, resource_interval=.02, emit=lambda _: None)
        report = json.loads(receipt.read_text())
        self.assertEqual(report["returncode"], 7)
        self.assertEqual(report["command_status"], "failed")
        for file in self.root.iterdir():
            self.assertNotIn("fixture-secret", file.read_text())

    def test_existing_measurement_is_never_overwritten(self):
        target = self.root/"resources.json"
        target.write_text('{"preserved":true}')
        monitor = resources.ResourceMonitor(os.getpid(), target, gpu=False)
        with self.assertRaises(FileExistsError):
            monitor.start()
        self.assertEqual(target.read_text(), '{"preserved":true}')

    def test_sampler_exit_after_one_valid_sample_reports_partial_gpu_coverage(self):
        binary = self.root/"exiting-smi"
        binary.write_text("#!"+sys.executable+"\nimport sys\n"
                          "print('0, GPU-fixture, Simulated T4, 15360, 100, 15260, 0',flush=True)\n"
                          "sys.exit(9)\n")
        binary.chmod(0o755)
        process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(.3)"])
        self.addCleanup(lambda: process.poll() is None and process.kill())
        monitor = resources.ResourceMonitor(process.pid, self.root/"partial.json", interval=.02,
                                             nvidia_smi=str(binary)).start()
        process.wait(timeout=5)
        report = monitor.finish(returncode=0)
        self.assertEqual(report["command_status"], "completed")
        self.assertEqual(report["gpu"]["status"], "partial")
        self.assertEqual(report["gpu"]["sampled_peak_used_mib"], 100)
        self.assertEqual(report["gpu"]["sampler_returncode"], 9)
        self.assertFalse(report["gpu"]["sampler_stopped_by_monitor"])
        self.assertLess(report["gpu"]["last_sample_elapsed_s"], report["elapsed_s"])
        self.assertLess(report["gpu"]["stream_ended_elapsed_s"], report["elapsed_s"])
        self.assertTrue(any("ended before" in error for error in report["monitor_errors"]))

    def test_project_packages_verified_resource_summaries_and_samples(self):
        job = colab_jobs.ProjectJob(self.root/"workspace", "telemetry", "v1", "fixture", emit=lambda _: None)
        def execute(context):
            output = context.directory/"output.txt"
            output.write_text("fixture output")
            colab_jobs.run_command([sys.executable, "-c", "import time; time.sleep(.08)"],
                log=context.directory/"worker.log", resource_log=context.directory/"worker.resources.json",
                resource_gpu=False, resource_interval=.02, emit=lambda _: None)
            return {"artifacts": {"output": output}}
        result = job.run_stage("measured-command", {}, execute)
        self.assertEqual(len([key for key in result.artifacts if key.startswith("resource_")]), 2)
        self.assertTrue(job.package().is_file())


if __name__ == "__main__":
    unittest.main()
