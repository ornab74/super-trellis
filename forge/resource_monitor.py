#!/usr/bin/env python3
"""Bounded, read-only memory telemetry for an explicitly launched process tree.

Linux /proc reports host RSS; nvidia-smi reports whole-device GPU memory, which
includes native CUDA allocations outside PyTorch. Both are sampled and can miss
short peaks. Missing telemetry is null/unavailable, never a fabricated zero.
No process command lines, environments, credentials, or model data are read.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import selectors
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time


SCHEMA = "super-trellis-resource-monitor-v1"
MIB = 1024**2


def _atomic_json(path: Path, data: dict):
    fd, temporary = tempfile.mkstemp(prefix=".resources-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _stat_record(text: str) -> dict:
    # The parenthesized comm field can itself contain spaces and parentheses.
    pid = int(text.split(" ", 1)[0])
    tail = text.rsplit(")", 1)[1].split()
    if len(tail) < 22:
        raise ValueError("Incomplete process stat record")
    return {"pid": pid, "ppid": int(tail[1]), "start_ticks": int(tail[19])}


def _memory_fields(text: str, names) -> dict:
    result = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        name, raw = line.split(":", 1)
        if name in names:
            pieces = raw.split()
            if len(pieces) >= 2 and pieces[1] == "kB":
                value = int(pieces[0])
                if value >= 0:
                    result[name] = value*1024
    return result


class ProcessTreeSampler:
    """Follow descendants of a known process identity, including observed orphans.

    PID plus start time avoids following an unrelated process after PID reuse.
    Very short-lived children can still start and exit between samples.
    """
    def __init__(self, root_pid: int, *, proc_root: Path = Path("/proc")):
        self.root_pid, self.proc_root = root_pid, Path(proc_root)
        self.known = {}
        self.errors = 0
        try:
            record = _stat_record((self.proc_root/str(root_pid)/"stat").read_text())
            self.known[root_pid] = record["start_ticks"]
        except (OSError, ValueError, IndexError):
            pass

    def sample(self) -> dict:
        records = {}
        try:
            paths = list(self.proc_root.iterdir())
        except OSError:
            return {"status": "unavailable", "process_count": 0, "rss_sum_bytes": None,
                    "max_process_hwm_bytes": None, "system_available_bytes": None}
        for path in paths:
            if not path.name.isdigit():
                continue
            try:
                record = _stat_record((path/"stat").read_text())
                records[record["pid"]] = record
            except (OSError, ValueError, IndexError):
                continue
        selected = {pid for pid, started in self.known.items()
                    if pid in records and records[pid]["start_ticks"] == started}
        while True:
            found = {pid for pid, row in records.items() if row["ppid"] in selected}
            if found <= selected:
                break
            selected.update(found)
        rss, hwm, read_count = 0, 0, 0
        for pid in sorted(selected):
            self.known[pid] = records[pid]["start_ticks"]
            try:
                values = _memory_fields((self.proc_root/str(pid)/"status").read_text(), {"VmRSS", "VmHWM"})
                if "VmRSS" in values:
                    rss += values["VmRSS"]
                    hwm = max(hwm, values.get("VmHWM", values["VmRSS"]))
                    read_count += 1
            except (OSError, ValueError):
                self.errors += 1
        try:
            available = _memory_fields((self.proc_root/"meminfo").read_text(), {"MemAvailable"}).get("MemAvailable")
        except (OSError, ValueError):
            available = None
        return {"status": "sampled" if read_count else "no_live_process_sample",
                "process_count": read_count, "rss_sum_bytes": rss if read_count else None,
                "max_process_hwm_bytes": hwm if read_count else None,
                "system_available_bytes": available}


def parse_gpu_line(line: str) -> dict | None:
    """Accept only the requested CSV columns; unrelated driver events are ignored."""
    try:
        row = next(csv.reader([line]))
        if len(row) != 7:
            return None
        index = int(row[0].strip())
        if index < 0 or len(row[1]) > 128 or len(row[2]) > 160:
            return None
        values = []
        for text in row[3:]:
            try:
                value = float(text.strip())
            except ValueError:
                value = None
            values.append(value if value is not None and math.isfinite(value) and value >= 0 else None)
        total, used, free, utilization = values
        if total is not None and (total == 0 or (used is not None and used > total+1)
                                   or (free is not None and free > total+1)):
            return None
        if utilization is not None and utilization > 100:
            utilization = None
        return {"index": index, "uuid": row[1].strip(), "name": row[2].strip(),
                "total_mib": total, "used_mib": used, "free_mib": free,
                "utilization_percent": utilization}
    except (ValueError, csv.Error, StopIteration):
        return None


class ResourceMonitor:
    def __init__(self, root_pid: int, output: str | Path, *, interval: float = .2,
                 gpu: bool = True, gpu_index: int = 0, max_rows: int = 100000,
                 nvidia_smi: str | None = None, proc_root: Path = Path("/proc")):
        if type(root_pid) is not int or root_pid <= 0:
            raise ValueError("root_pid must identify the launched process")
        if not math.isfinite(interval) or not .02 <= interval <= 10:
            raise ValueError("sampling interval must be between .02 and 10 seconds")
        if type(gpu_index) is not int or not 0 <= gpu_index <= 63:
            raise ValueError("gpu_index must be between 0 and 63")
        if type(max_rows) is not int or not 2 <= max_rows <= 1000000:
            raise ValueError("max_rows must be between 2 and 1,000,000")
        self.output = Path(output).expanduser().resolve()
        if self.output.suffix != ".json":
            raise ValueError("resource receipt must use a .json filename")
        self.samples_path = self.output.with_suffix(".samples.jsonl")
        self.interval, self.gpu_enabled, self.gpu_index = interval, gpu, gpu_index
        self.max_rows, self.nvidia_smi = max_rows, nvidia_smi
        self.sampler = ProcessTreeSampler(root_pid, proc_root=proc_root)
        self.root_pid = root_pid
        self.stop_event = threading.Event()
        self.thread = None
        self.process = None
        self.handle = None
        self.rows = self.dropped_rows = 0
        self.host_count = self.gpu_count = 0
        self.host_peak = self.hwm_peak = self.min_available = None
        self.gpu_peak = self.gpu_min_free = self.gpu_baseline = None
        self.gpu_identity = None
        self.gpu_first_sample_at = self.gpu_last_sample_at = None
        self.gpu_stream_ended_at = None
        self.gpu_sampler_returncode = None
        self.gpu_stopped_by_monitor = False
        self.gpu_status = "not_requested" if not gpu else "unavailable"
        self.errors = []
        self.started = None
        self._finished = None

    def _record(self, row):
        if self.rows < self.max_rows:
            self.handle.write(json.dumps(row, separators=(",", ":"), allow_nan=False)+"\n")
            self.handle.flush()
            self.rows += 1
        else:
            self.dropped_rows += 1

    def start(self):
        if self.started is not None:
            raise RuntimeError("Resource monitor is already started")
        self.output.parent.mkdir(parents=True, exist_ok=True)
        if self.output.exists() or self.samples_path.exists():
            raise FileExistsError("Resource telemetry already exists; choose a new attempt path")
        self.handle = self.samples_path.open("x", encoding="utf-8")
        self.started = time.monotonic()
        self.started_utc = datetime.now(timezone.utc).isoformat()
        if self.gpu_enabled:
            binary = self.nvidia_smi or shutil.which("nvidia-smi")
            if binary:
                try:
                    self.process = subprocess.Popen(
                        [binary, f"--id={self.gpu_index}",
                         "--query-gpu=index,uuid,name,memory.total,memory.used,memory.free,utilization.gpu",
                         "--format=csv,noheader,nounits", f"--loop-ms={max(20, round(self.interval*1000))}"],
                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
                    os.set_blocking(self.process.stdout.fileno(), False)
                    self.gpu_status = "waiting_for_sample"
                except OSError as exc:
                    self.errors.append("GPU sampler start: "+type(exc).__name__)
            else:
                self.errors.append("nvidia-smi is unavailable")
        self.thread = threading.Thread(target=self._run, name="trellis-resource-monitor", daemon=True)
        self.thread.start()
        return self

    def _host_sample(self):
        row = self.sampler.sample()
        self.host_count += int(row["rss_sum_bytes"] is not None)
        for field, attribute, reducer in (("rss_sum_bytes", "host_peak", max),
                                           ("max_process_hwm_bytes", "hwm_peak", max),
                                           ("system_available_bytes", "min_available", min)):
            value = row[field]
            if value is not None:
                previous = getattr(self, attribute)
                setattr(self, attribute, value if previous is None else reducer(previous, value))
        self._record({"kind": "host", "elapsed_s": round(time.monotonic()-self.started, 6), **row})

    def _gpu_sample(self, line):
        row = parse_gpu_line(line)
        if row is None:
            return
        self.gpu_count += 1
        self.gpu_last_sample_at = time.monotonic()-self.started
        if self.gpu_first_sample_at is None:
            self.gpu_first_sample_at = self.gpu_last_sample_at
        self.gpu_identity = {key: row[key] for key in ("index", "uuid", "name", "total_mib")}
        self.gpu_status = "sampled" if row["used_mib"] is not None else "unsupported_memory_metric"
        if row["used_mib"] is not None:
            if self.gpu_baseline is None:
                self.gpu_baseline = row["used_mib"]
            self.gpu_peak = row["used_mib"] if self.gpu_peak is None else max(self.gpu_peak, row["used_mib"])
        if row["free_mib"] is not None:
            self.gpu_min_free = row["free_mib"] if self.gpu_min_free is None else min(self.gpu_min_free, row["free_mib"])
        self._record({"kind": "gpu", "elapsed_s": round(time.monotonic()-self.started, 6), **row})

    def _run(self):
        selector, pending = selectors.DefaultSelector(), b""
        if self.process is not None:
            selector.register(self.process.stdout, selectors.EVENT_READ)
        next_host = time.monotonic()
        try:
            while not self.stop_event.is_set():
                now = time.monotonic()
                if now >= next_host:
                    self._host_sample()
                    next_host = now+self.interval
                wait = max(.005, min(.1, next_host-time.monotonic()))
                if not selector.get_map():
                    self.stop_event.wait(wait)
                    continue
                for key, _ in selector.select(wait):
                    block = os.read(key.fileobj.fileno(), 65536)
                    if not block:
                        self.gpu_stream_ended_at = time.monotonic()-self.started
                        selector.unregister(key.fileobj)
                        continue
                    pending += block
                    if len(pending) > 1024**2:
                        raise RuntimeError("GPU sampler emitted an oversized line")
                    while b"\n" in pending:
                        line, pending = pending.split(b"\n", 1)
                        self._gpu_sample(line.decode("utf-8", errors="replace"))
            self._host_sample()
        except Exception as exc:
            self.errors.append("Monitoring stopped: "+type(exc).__name__)
        finally:
            selector.close()

    def finish(self, *, returncode=None) -> dict:
        if self._finished is not None:
            return self._finished
        if self.started is None:
            raise RuntimeError("Resource monitor was not started")
        self.stop_event.set()
        if self.thread is not None:
            self.thread.join(timeout=3)
            if self.thread.is_alive():
                raise RuntimeError("Resource sampling thread did not stop")
        if self.process is not None:
            exited_before_stop = self.process.poll() is not None
            if not exited_before_stop:
                self.gpu_stopped_by_monitor = True
                self.process.terminate()
                try:
                    self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=2)
            self.gpu_sampler_returncode = self.process.poll()
            self.process.stdout.close()
            if self.gpu_count == 0:
                self.gpu_status = "unavailable"
                self.errors.append("GPU query returned no parseable samples")
            elif self.gpu_stream_ended_at is not None or exited_before_stop:
                self.gpu_status = "partial" if self.gpu_peak is not None else "unavailable"
                self.errors.append("GPU query ended before monitoring stopped; preserved samples cover only part of the attempt")
        self.handle.close()
        elapsed = time.monotonic()-self.started
        status = "completed" if returncode == 0 else "failed" if returncode is not None else "unknown"
        report = {
            "schema": SCHEMA, "started_at": self.started_utc, "elapsed_s": round(elapsed, 6),
            "command_status": status, "returncode": returncode,
            "sampling_interval_s": self.interval, "root_pid": self.root_pid,
            "host": {"status": "sampled" if self.host_count else "unavailable",
                     "samples": self.host_count, "observed_process_identities": len(self.sampler.known),
                     "sampled_peak_tree_rss_bytes": self.host_peak,
                     "largest_observed_process_hwm_bytes": self.hwm_peak,
                     "minimum_system_available_bytes": self.min_available,
                     "scope": "launched root and observed descendants; RSS sums count shared pages per process; not proportional/exclusive memory"},
            "gpu": {"status": self.gpu_status, "requested_physical_index": self.gpu_index,
                    "samples": self.gpu_count, "device": self.gpu_identity,
                    "first_sample_elapsed_s": self.gpu_first_sample_at,
                    "last_sample_elapsed_s": self.gpu_last_sample_at,
                    "stream_ended_elapsed_s": self.gpu_stream_ended_at,
                    "sampler_returncode": self.gpu_sampler_returncode,
                    "sampler_stopped_by_monitor": self.gpu_stopped_by_monitor,
                    "first_sample_used_mib": self.gpu_baseline, "sampled_peak_used_mib": self.gpu_peak,
                    "minimum_sampled_free_mib": self.gpu_min_free,
                    "scope": "whole selected device including driver, native CUDA and other processes; not attribution to this command"},
            "samples": {"file": self.samples_path.name, "rows": self.rows, "omitted_rows": self.dropped_rows,
                        "sha256": hashlib.sha256(self.samples_path.read_bytes()).hexdigest()},
            "limitations": [
                "Sampling can miss short peaks and short-lived child processes; sampled maximum is not a hard memory bound.",
                "Linux RSS accounting can be approximate; summed RSS double-counts pages shared by multiple processes.",
                "Whole-device GPU usage includes concurrent work; first sample may occur after allocations have started.",
                "A CPU-only or unavailable-GPU receipt does not establish that a T4 neural run fits.",
            ],
            "monitor_errors": self.errors,
        }
        _atomic_json(self.output, report)
        self._finished = report
        return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    parser.add_argument("--interval", type=float, default=.2)
    parser.add_argument("--gpu-index", type=int, default=0)
    parser.add_argument("--no-gpu", action="store_true")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("provide a command after --")
    output = Path(args.output).expanduser().resolve()
    if output.exists() or output.with_suffix(".samples.jsonl").exists():
        parser.error("telemetry output already exists; choose a new attempt path")
    process = subprocess.Popen(command, start_new_session=True)
    monitor = None
    try:
        monitor = ResourceMonitor(process.pid, output, interval=args.interval, gpu=not args.no_gpu,
                                  gpu_index=args.gpu_index).start()
        returncode = process.wait()
    except BaseException:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=3)
        raise
    finally:
        if monitor is not None:
            monitor.finish(returncode=process.poll())
    print(json.dumps({"receipt": str(output), "samples": str(monitor.samples_path),
                      "returncode": returncode}, indent=2))
    return returncode if returncode >= 0 else 128-returncode


if __name__ == "__main__":
    raise SystemExit(main())
