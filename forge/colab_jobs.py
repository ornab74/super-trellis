"""Resumable Colab projects, with explicit consent for repeating paid work.

This module has no CUDA or notebook dependency. Only public request settings,
artifact hashes and redacted logs enter a project. Model caches and credentials
are deliberately outside project exports and optional Google Drive mirrors.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import codecs
import fcntl
import glob
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import selectors
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import uuid
import zipfile

GIB = 1024 ** 3
FORMAT = "trellis-colab-project-v1"
MODEL_REPOS = {"trellis": "microsoft/TRELLIS.2-4B", "flux": "black-forest-labs/FLUX.1-schnell"}


def stamp():
    return datetime.now(timezone.utc).isoformat()


def digest(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected an ordinary artifact file: " + str(path))
    result = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(4 * 1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(value, output, indent=2, ensure_ascii=False, allow_nan=False)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def read_json(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("Missing or oversized project JSON: " + str(path))
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


def _slug(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", value):
        raise ValueError("Use 1–64 letters, digits, underscores or hyphens for project, variation and stage names")
    return value


def _relative(root, name):
    rel = PurePosixPath(name)
    if rel.is_absolute() or not rel.parts or any(part in (".", "..") for part in rel.parts):
        raise ValueError("Artifact path must stay inside its project")
    path = Path(root)
    for part in rel.parts:
        path = path / part
        if path.is_symlink():
            raise ValueError("Project artifacts cannot follow symlinks")
    if not path.resolve().is_relative_to(Path(root).resolve()):
        raise ValueError("Artifact path escapes project")
    return path


def _public(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or re.search(r"(?i)(api[_-]?key|password|authorization|secret|access[_-]?token|hf_token)", key):
                raise ValueError("Only public request settings belong in project metadata")
            _public(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _public(item)
    elif value is not None and not isinstance(value, (str, int, float, bool)):
        raise ValueError("Project settings must be JSON values")
    json.dumps(value, allow_nan=False)


class ResumeBlocked(RuntimeError):
    """A paid outcome must be reviewed before another paid attempt."""


class MirrorSyncError(RuntimeError):
    """Local state is durable but its optional Drive mirror is not current."""


@dataclass
class StageResult:
    artifacts: dict
    data: dict
    reused: bool
    record: dict


class StageContext:
    def __init__(self, job, record, directory):
        self.job, self.record, self.directory = job, record, directory

    def mark_billable(self):
        """Persist the uncertainty boundary BEFORE issuing a paid API request."""
        if not self.record["paid"]:
            raise ValueError("This stage was not declared paid")
        self.record["billing_started"] = True
        self.record["billing_started_at"] = stamp()
        try:
            self.job._save()
        except MirrorSyncError:
            # The caller has not issued its API command yet. Do not label this
            # known pre-request failure as an uncertain provider outcome.
            self.record["billing_started"] = False
            self.record.pop("billing_started_at", None)
            self.job._save(require_mirror=False)
            raise


class ProjectJob:
    def __init__(self, work_root, project, variation, source_commit, *, mirror_root=None, emit=print):
        self.work_root = Path(work_root).expanduser().resolve()
        self.project, self.variation = _slug(project), _slug(variation)
        self.root = self.work_root / "projects" / self.project / self.variation
        self.root.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.root / "project.json"
        self.source_commit, self.emit = str(source_commit), emit
        self.secrets = []
        self.mirror = None
        self._mirror_revision = None
        with self._lock(self.root / ".project.lock"):
            self._initialize(mirror_root)

    def _initialize(self, mirror_root):
        if mirror_root is not None:
            base = Path(mirror_root)
            if not base.is_dir():
                raise RuntimeError("Drive storage is not mounted. Mount it before opening this project.")
            self.mirror = base / self.project / self.variation
            self.mirror.mkdir(parents=True, exist_ok=True)
            if (self.mirror / "project.json").exists():
                remote = self._check_manifest(read_json(self.mirror / "project.json"))
                self._mirror_revision = remote["revision"]
                if not self.manifest_path.exists():
                    self._restore(remote)
        if self.manifest_path.exists():
            self.manifest = self._check_manifest(read_json(self.manifest_path))
            if self._mirror_revision and self.manifest["revision"] != self._mirror_revision:
                pending = self.manifest.get("mirror_sync", {})
                if pending.get("status") != "pending" or pending.get("base_revision") != self._mirror_revision:
                    raise RuntimeError("Local and Drive project histories differ. Preserve both and choose a new variation; do not run the same project in two sessions.")
        else:
            self.manifest = {"format": FORMAT, "project": self.project, "variation": self.variation,
                             "created_at": stamp(), "revision": uuid.uuid4().hex,
                             "source_commits": [], "stages": {}, "exports": []}
        if self.source_commit not in self.manifest["source_commits"]:
            self.manifest["source_commits"].append(self.source_commit)
        self._save()

    def _check_manifest(self, value):
        if (value.get("format"), value.get("project"), value.get("variation")) != (FORMAT, self.project, self.variation):
            raise ValueError("Project identity or format does not match")
        if not isinstance(value.get("stages"), dict) or not isinstance(value.get("revision"), str):
            raise ValueError("Invalid project state")
        for name, attempts in value["stages"].items():
            _slug(name)
            if not isinstance(attempts, list):
                raise ValueError("Invalid stage history")
            for record in attempts:
                for artifact in record.get("artifacts", {}).values():
                    _relative(self.root, artifact["path"])
        for artifact in value.get("exports", []):
            _relative(self.root, artifact["path"])
        return value

    def set_secrets(self, values):
        self.secrets = sorted({str(value) for value in values if value}, key=len, reverse=True)

    def redact(self, value):
        text = str(value)
        for secret in self.secrets:
            text = text.replace(secret, "[redacted]")
        return text

    def _records(self, manifest=None):
        state = self.manifest if manifest is None else manifest
        for attempts in state["stages"].values():
            for attempt in attempts:
                yield from attempt.get("artifacts", {}).values()
        yield from state.get("exports", [])

    def _restore(self, remote):
        for item in self._records(remote):
            source = _relative(self.mirror, item["path"])
            if not source.is_file() or source.stat().st_size != item["bytes"] or digest(source) != item["sha256"]:
                # Retain the manifest so a lost/corrupt paid result cannot become a new request.
                self.emit("Drive artifact is missing or changed: " + item["path"])
                continue
            target = _relative(self.root, item["path"])
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        atomic_json(self.manifest_path, remote)
        self.emit("Restored project artifacts and receipts from Drive.")

    def _sync(self):
        if self.mirror is None:
            return
        remote_path = self.mirror / "project.json"
        current = read_json(remote_path)["revision"] if remote_path.exists() else None
        if current != self._mirror_revision:
            raise RuntimeError("Drive project changed in another session. Local results are preserved; stop and choose a new variation.")
        for item in self._records():
            source = _relative(self.root, item["path"])
            if not source.is_file() or source.stat().st_size != item["bytes"] or digest(source) != item["sha256"]:
                continue  # Invalid cache remains invalid; never overwrite evidence with changed bytes.
            target = _relative(self.mirror, item["path"])
            if target.is_file() and target.stat().st_size == item["bytes"] and digest(target) == item["sha256"]:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, temporary = tempfile.mkstemp(prefix=".sync-", dir=target.parent)
            os.close(fd)
            try:
                shutil.copyfile(source, temporary)
                if digest(temporary) != item["sha256"]:
                    raise RuntimeError("Drive copy failed its hash check")
                os.replace(temporary, target)
            finally:
                Path(temporary).unlink(missing_ok=True)
        self.manifest["mirror_sync"] = {"status": "synced", "synced_at": stamp()}
        atomic_json(remote_path, self.manifest)
        self._mirror_revision = self.manifest["revision"]
        atomic_json(self.manifest_path, self.manifest)

    def _save(self, *, require_mirror=True):
        self.manifest["updated_at"] = stamp()
        self.manifest["revision"] = uuid.uuid4().hex
        if self.mirror is not None:
            self.manifest["mirror_sync"] = {"status": "pending", "base_revision": self._mirror_revision}
        atomic_json(self.manifest_path, self.manifest)
        try:
            self._sync()
        except Exception as exc:
            self.manifest["mirror_sync"] = {"status": "pending", "base_revision": self._mirror_revision,
                                             "error": self.redact(str(exc))[-2000:]}
            atomic_json(self.manifest_path, self.manifest)
            message = "Local results are saved; Drive sync is pending: " + self.redact(str(exc))
            if require_mirror:
                raise MirrorSyncError(message) from None
            self.emit(message)

    @contextmanager
    def _lock(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as stream:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError("Another job is using this project or GPU workspace; wait for it to finish.") from exc
            try:
                yield
            finally:
                fcntl.flock(stream, fcntl.LOCK_UN)

    def workspace_lock(self):
        """Serialize operations that use Forge's shared output paths or GPU."""
        return self._lock(self.work_root / ".colab-runtime.lock")

    def _verify(self, record):
        if not record.get("artifacts"):
            return False
        try:
            for item in record["artifacts"].values():
                path = _relative(self.root, item["path"])
                if not path.is_file() or path.stat().st_size != item["bytes"] or digest(path) != item["sha256"]:
                    return False
        except (OSError, ValueError):
            return False
        return True

    def plan(self, name, inputs, *, paid=False, force=False, cache=True):
        _slug(name)
        _public(inputs)
        encoded = json.dumps(inputs, sort_keys=True)
        if self.redact(encoded) != encoded:
            raise ValueError("Credentials cannot be included in project settings")
        key = fingerprint({"stage": name, "inputs": inputs})
        attempts = self.manifest["stages"].get(name, [])
        previous = attempts[-1] if attempts else None
        if previous and not force and cache:
            if previous["status"] == "complete" and previous["fingerprint"] == key and self._verify(previous):
                return {"action": "reuse", "fingerprint": key, "record": previous}
        if previous and (paid or previous.get("paid")) and not force:
            uncertain = previous.get("billing_started") or previous["status"] == "complete"
            if uncertain:
                reason = ("request settings changed" if previous["fingerprint"] != key else
                          "saved artifacts are missing or changed" if previous["status"] == "complete" else
                          "the previous paid request failed or was interrupted; its billing outcome may be uncertain")
                raise ResumeBlocked(f"{name}: {reason}. No new API call was made. Choose a new VARIATION or explicitly enable this stage's force control after reviewing its receipt.")
        return {"action": "run", "fingerprint": key, "record": previous}

    def cached_result(self, name, inputs, *, paid=False, force=False):
        decision = self.plan(name, inputs, paid=paid, force=force)
        return self._result(decision["record"], True) if decision["action"] == "reuse" else None

    def _result(self, record, reused):
        return StageResult({name: _relative(self.root, item["path"]) for name, item in record["artifacts"].items()},
                           record.get("data", {}), reused, record)

    def run_stage(self, name, inputs, executor, *, paid=False, force=False, cache=True, exclude_partial_dirs=()):
        """executor(context) returns {'artifacts': {role: Path}, 'data': JSON}.

        Paid executors call context.mark_billable() immediately before the first
        paid command. A crash after that marker is never retried automatically.
        """
        with self._lock(self.root / ".project.lock"):
            # Another ProjectJob object in the same runtime may have saved since construction.
            self.manifest = self._check_manifest(read_json(self.manifest_path))
            decision = self.plan(name, inputs, paid=paid, force=force, cache=cache)
            if decision["action"] == "reuse":
                self.emit(f"[{name}] Reused verified artifacts; no new {'paid request' if paid else 'generation'}.")
                return self._result(decision["record"], True)
            attempts = self.manifest["stages"].setdefault(name, [])
            directory = self.root / "stages" / name / f"{len(attempts) + 1:03d}-{decision['fingerprint'][:10]}"
            directory.mkdir(parents=True, exist_ok=False)
            record = {"status": "running", "fingerprint": decision["fingerprint"], "inputs": inputs,
                      "source_commit": self.source_commit, "paid": bool(paid), "billing_started": False,
                      "started_at": stamp(), "attempt": len(attempts) + 1, "artifacts": {}}
            attempts.append(record)
            self._save()
            context = StageContext(self, record, directory)
            started = time.monotonic()
            self.emit(f"[{name}] Started attempt {record['attempt']}.")
            try:
                outcome = executor(context)
                if not isinstance(outcome, dict) or not outcome.get("artifacts"):
                    raise ValueError("A completed stage must declare its output artifacts")
                if paid and not record["billing_started"]:
                    raise ValueError("A paid stage must record its billing boundary before making the request")
                _public(outcome.get("data", {}))
                encoded = json.dumps(outcome.get("data", {}), sort_keys=True)
                if self.redact(encoded) != encoded:
                    raise ValueError("Credentials cannot be included in project result metadata")
                for role, value in outcome["artifacts"].items():
                    _slug(role)
                    path = Path(value).absolute()
                    if not path.is_relative_to(directory):
                        raise ValueError("Stage artifacts must be copied into this attempt directory")
                    _relative(directory, path.relative_to(directory).as_posix())
                    record["artifacts"][role] = self._artifact(path)
                self._include_logs(record, directory)
                record.update(status="complete", data=outcome.get("data", {}), finished_at=stamp(),
                              elapsed_seconds=round(time.monotonic() - started, 2))
                # A full Drive or disconnected mount must not turn a completed
                # paid result into a retryable/uncertain provider request.
                self._save(require_mirror=False)
                self.emit(f"[{name}] Complete in {record['elapsed_seconds']:.1f}s. {len(record['artifacts'])} files saved.")
                return self._result(record, False)
            except BaseException as exc:
                record.update(status="interrupted" if isinstance(exc, KeyboardInterrupt) else "failed",
                              error=self.redact(str(exc))[-4000:], finished_at=stamp(),
                              elapsed_seconds=round(time.monotonic() - started, 2))
                # Preserve partial receipts/output if the provider succeeded but a later step failed.
                for index, path in enumerate(sorted(directory.rglob("*"))):
                    excluded = set(path.relative_to(directory).parts[:-1]) & set(exclude_partial_dirs)
                    if path.is_file() and not path.is_symlink() and not excluded:
                        record["artifacts"][f"partial_{index}"] = self._artifact(path)
                try:
                    self._save(require_mirror=False)
                except Exception as sync_error:
                    self.emit("Could not update the failure receipt; available files remain at "
                              + str(directory) + ": " + self.redact(sync_error))
                self.emit(f"[{name}] {record['status']}: {record['error']}")
                if isinstance(exc, Exception) and self.redact(str(exc)) != str(exc):
                    raise RuntimeError(self.redact(str(exc))) from None
                raise

    def _artifact(self, path):
        path = _relative(self.root, Path(path).relative_to(self.root).as_posix())
        return {"path": path.relative_to(self.root).as_posix(), "bytes": path.stat().st_size, "sha256": digest(path)}

    def _include_logs(self, record, directory):
        for index, path in enumerate(sorted(directory.glob("*.log"))):
            record["artifacts"][f"log_{index}"] = self._artifact(path)
        # Resource receipts contain numeric measurements only, with no command
        # arguments or environment. Preserve both summaries and bounded samples.
        resources = sorted({*directory.glob("*.resources.json"), *directory.glob("*.resources.samples.jsonl")})
        for index, path in enumerate(resources):
            record["artifacts"][f"resource_{index}"] = self._artifact(path)

    def status(self):
        return [{"stage": name, "status": attempts[-1]["status"], "attempts": len(attempts),
                 "elapsed_seconds": attempts[-1].get("elapsed_seconds"),
                 "paid_request_started": attempts[-1].get("billing_started", False),
                 "error": attempts[-1].get("error", "")}
                for name, attempts in self.manifest["stages"].items() if attempts]

    def inventory(self):
        rows = []
        for name, attempts in self.manifest["stages"].items():
            for record in attempts:
                for role, artifact in record["artifacts"].items():
                    path = _relative(self.root, artifact["path"])
                    valid = path.is_file() and path.stat().st_size == artifact["bytes"] and digest(path) == artifact["sha256"]
                    rows.append(dict(artifact, stage=name, attempt=record["attempt"], role=role,
                                     status=record["status"], current=record is attempts[-1], verified=valid))
        return rows

    def package(self):
        """Export declared files, logs and receipts, never environment/model caches."""
        with self._lock(self.root / ".project.lock"):
            rows = self.inventory()
            invalid = [item["path"] for item in rows if item["current"] and not item["verified"]]
            if invalid:
                raise RuntimeError("Cannot package changed/missing evidence: " + ", ".join(invalid[:5]))
            historical_missing = [item for item in rows if not item["verified"]]
            if historical_missing:
                self.emit(f"{len(historical_missing)} historical files are missing/changed; their metadata is retained and they are explicitly excluded from this archive.")
            needed = sum(item["bytes"] for item in rows if item["verified"])
            if shutil.disk_usage(self.root).free < needed + 64 * 1024 ** 2:
                raise RuntimeError("Not enough local disk for an output archive; download individual files first.")
            destination = self.root / "exports" / f"{self.project}-{self.variation}-{uuid.uuid4().hex[:8]}.zip"
            destination.parent.mkdir(exist_ok=True)
            with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=3, allowZip64=True) as archive:
                seen = set()
                for item in rows:
                    if item["verified"] and item["path"] not in seen:
                        archive.write(_relative(self.root, item["path"]), item["path"])
                        seen.add(item["path"])
                archive.writestr("project.json", json.dumps(self.manifest, indent=2) + "\n")
                archive.writestr("artifact_inventory.json", json.dumps({"format": "trellis-colab-inventory-v1", "files": rows}, indent=2) + "\n")
                archive.writestr("excluded_historical_artifacts.json", json.dumps(historical_missing, indent=2) + "\n")
                archive.writestr("README.txt", "Project settings, paid-call receipts, generation receipts, outputs and redacted logs.\nModel weights and credentials are not included.\nMissing/changed historical files, if any, are explicitly listed in excluded_historical_artifacts.json. Current artifacts must all verify.\nHash checks establish local consistency, not proof of an external provider's identity.\n")
            with zipfile.ZipFile(destination) as archive:
                if archive.testzip() is not None:
                    raise RuntimeError("Output archive failed its integrity check")
            self.manifest["exports"].append(self._artifact(destination))
            self._save(require_mirror=False)
            return destination


def parse_json_output(text):
    """Forge prints some progress before its final pretty-printed JSON object."""
    for match in reversed(list(re.finditer(r"(?m)^\s*\{", text))):
        try:
            value = json.loads(text[match.start():])
            if isinstance(value, dict):
                return value
        except json.JSONDecodeError:
            pass
    raise RuntimeError("Command did not return a final JSON object; inspect the saved log")


@contextmanager
def preserve_changed_evidence(patterns, destination):
    """Keep newly written shared Forge audits even if a later GPU step fails."""
    def candidates():
        return sorted({Path(name) for pattern in patterns for name in glob.glob(str(pattern))
                       if Path(name).is_file() and not Path(name).is_symlink()})
    previous = {path: (path.stat().st_mtime_ns, path.stat().st_size, digest(path)) for path in candidates()}
    artifacts = {}
    try:
        yield artifacts
    finally:
        for path in candidates():
            current = (path.stat().st_mtime_ns, path.stat().st_size, digest(path))
            if current != previous.get(path):
                target = Path(destination) / (hashlib.sha256(str(path).encode()).hexdigest()[:10] + "-" + path.name)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)
                artifacts["planning_audit_" + str(len(artifacts))] = target


def run_command(command, *, log, environment=None, cwd=None, show_stdout=True, follow=(), follow_globs=(),
                secrets=(), emit=print, heartbeat_seconds=15, timeout=4 * 3600, capture_stdout=True,
                resource_log=None, resource_gpu=True, resource_interval=.2):
    """Stream progress, follow Forge's nested logs, and preserve a redacted log.

    Child stdout is also returned for JSON parsing. Cancellation terminates only
    the process group started here. No shell interpolation or automatic retries.
    """
    log = Path(log)
    log.parent.mkdir(parents=True, exist_ok=True)
    values = sorted({str(value) for value in secrets if value}, key=len, reverse=True)
    def redact(value):
        for secret in values:
            value = value.replace(secret, "[redacted]")
        return value
    positions = {Path(path): Path(path).stat().st_size if Path(path).is_file() else 0 for path in follow}
    started, last_heartbeat = time.monotonic(), time.monotonic()
    raw_stdout, stderr_tail, pending = [], [], {}
    captured_bytes = 0
    with log.open("w", encoding="utf-8") as output:
        output.write("Started " + stamp() + "\n")
        process = subprocess.Popen(list(map(str, command)), env=environment, cwd=cwd,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        selector = selectors.DefaultSelector()
        for label, pipe in (("stdout", process.stdout), ("stderr", process.stderr)):
            os.set_blocking(pipe.fileno(), False)
            selector.register(pipe, selectors.EVENT_READ, label)
        decoders = {label: codecs.getincrementaldecoder("utf-8")("replace") for label in ("stdout", "stderr")}
        def consume(label, value, final=False):
            nonlocal captured_bytes
            if label == "stdout" and capture_stdout:
                captured_bytes += len(value.encode("utf-8"))
                if captured_bytes > 16 * 1024 * 1024:
                    raise RuntimeError("Command stdout exceeded the 16 MiB capture limit; inspect its log")
                raw_stdout.append(value)
            combined = pending.pop(label, "") + value
            lines = combined.splitlines(keepends=True)
            if lines and not lines[-1].endswith(("\n", "\r")) and not final:
                pending[label] = lines.pop()
            # Keep complete lines until redaction; secrets may straddle pipe reads.
            if len(pending.get(label, "")) > 1024 * 1024:
                raise RuntimeError("Command emitted an oversized unterminated log line")
            for line in lines:
                safe = redact(line.rstrip("\r\n"))
                output.write(f"[{label}] {safe}\n")
                output.flush()
                if label != "stdout" or show_stdout:
                    emit(safe)
                if label == "stderr":
                    stderr_tail.append(safe)
                    del stderr_tail[:-40]
        monitor = None
        try:
            if resource_log is not None:
                from resource_monitor import ResourceMonitor
                monitor = ResourceMonitor(process.pid, resource_log, interval=resource_interval,
                                          gpu=resource_gpu).start()
            while selector.get_map() or process.poll() is None:
                for key, _ in selector.select(timeout=0.25):
                    block = os.read(key.fileobj.fileno(), 65536)
                    label = key.data
                    if block:
                        consume(label, decoders[label].decode(block))
                    else:
                        consume(label, decoders[label].decode(b"", final=True), final=True)
                        selector.unregister(key.fileobj)
                        key.fileobj.close()
                for pattern in follow_globs:
                    for name in glob.glob(str(pattern)):
                        positions.setdefault(Path(name), 0)
                for path, position in list(positions.items()):
                    if path.is_file():
                        size = path.stat().st_size
                        if size < position:
                            position = 0
                        with path.open("rb") as source:
                            source.seek(position)
                            block = source.read(256 * 1024)
                            positions[path] = source.tell()
                        if block:
                            consume("log:" + path.name, block.decode("utf-8", errors="replace"))
                now = time.monotonic()
                if now - last_heartbeat >= heartbeat_seconds:
                    message = f"[running {now - started:.0f}s] Still active; log: {log.name}"
                    emit(message)
                    output.write(message + "\n")
                    output.flush()
                    last_heartbeat = now
                if now - started > timeout:
                    raise TimeoutError(f"Command exceeded {timeout:g}s; partial log saved to {log}")
            for label in list(pending):
                consume(label, "", final=True)
            returncode = process.wait()
            output.write(f"Exit {returncode}; elapsed {time.monotonic() - started:.2f}s\n")
            if returncode:
                raise RuntimeError(f"Command failed (exit {returncode}); log: {log}\n" + "\n".join(stderr_tail)[-3000:])
            return redact("".join(raw_stdout))
        except BaseException:
            try:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=5)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait(timeout=5)
            raise
        finally:
            selector.close()
            for pipe in (process.stdout, process.stderr):
                if not pipe.closed:
                    pipe.close()
            if monitor is not None:
                try:
                    monitor.finish(returncode=process.poll())
                except Exception as exc:
                    # A telemetry failure must not discard a successful mesh or
                    # hide the command's original failure. Partial rows remain.
                    message = "[resources] Receipt incomplete: " + type(exc).__name__
                    output.write(message + "\n")
                    emit(message)


def resource_report(work_root):
    root = Path(work_root)
    root.mkdir(parents=True, exist_ok=True)
    memory = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        name, value = line.split(":", 1)
        if name in ("MemTotal", "MemAvailable"):
            memory[name] = int(value.split()[0]) * 1024
    report = {"checked_at": stamp(), "ram_total_gib": round(memory.get("MemTotal", 0) / GIB, 2),
              "ram_available_gib": round(memory.get("MemAvailable", 0) / GIB, 2),
              "disk_free_gib": round(shutil.disk_usage(root).free / GIB, 2), "gpus": []}
    try:
        check = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
                               capture_output=True, text=True, timeout=20, check=True)
        for line in check.stdout.splitlines():
            name, total, free = [value.strip() for value in line.rsplit(",", 2)]
            report["gpus"].append({"name": name, "total_mib": int(total), "free_mib": int(free)})
    except (FileNotFoundError, subprocess.SubprocessError, ValueError) as exc:
        report["gpu_error"] = type(exc).__name__
    return report


def resource_issues(report, *, reference_mode="openai", required_disk_gib=0, require_gpu=True):
    errors, warnings = [], []
    if require_gpu:
        first = report.get("gpus", [{}])[0] if report.get("gpus") else {}
        if first.get("total_mib", 0) < 14500:
            errors.append("Select a T4 or larger NVIDIA GPU runtime: at least 14500 MiB visible VRAM is required.")
        elif first.get("free_mib", 0) < 14000:
            errors.append("At least 14000 MiB of GPU memory must be free. Stop your other GPU work before continuing.")
    if report["disk_free_gib"] < required_disk_gib:
        errors.append(f"Need about {required_disk_gib:.1f} GiB free local disk for remaining downloads and headroom; found {report['disk_free_gib']:.1f} GiB.")
    if report["ram_total_gib"] < 16 or report["ram_available_gib"] < 8:
        warnings.append("Models are loaded one stage at a time to reduce host RAM. Low-RAM Colab is experimental: free RAM, checkpoint loading and geometry complexity can still cause OOM. High-RAM is recommended; no minimum has been measured.")
    if reference_mode == "flux" and (report["ram_total_gib"] < 64 or report["ram_available_gib"] < 48):
        warnings.append("Optional local FLUX adds large CPU text encoders and weight downloads. 64 GB host RAM is recommended; hosted or uploaded references skip this stage.")
    return {"errors": errors, "warnings": warnings}


def download_budget(work_root, models=("trellis",), *, token=None, environment_ready=False, fetch=None):
    """Inspect HF metadata only; count exact missing snapshot bytes plus headroom.

    Existing same-size files reduce this estimate but are still hash-verified by
    Forge before inference. The extra allowance covers DINO/background caches,
    compiler/package caches and output; it is a planning estimate, not a quota.
    """
    root = Path(work_root)
    rows = []
    for name in models:
        repo = MODEL_REPOS[name]
        url = "https://huggingface.co/api/models/" + repo + "?blobs=true"
        if fetch is not None:
            metadata = fetch(url)
        else:
            headers = {"User-Agent": "super-trellis-colab-resource-check/1"}
            if token:
                headers["Authorization"] = "Bearer " + token
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as response:
                raw = response.read(8 * 1024 * 1024 + 1)
            if len(raw) > 8 * 1024 * 1024:
                raise RuntimeError("Model metadata exceeded its size limit")
            metadata = json.loads(raw)
        siblings = metadata.get("siblings")
        if not isinstance(siblings, list) or not siblings:
            raise RuntimeError("Cannot estimate model download size from Hugging Face metadata for " + repo)
        total, missing = 0, 0
        for item in siblings:
            size = item.get("size", (item.get("lfs") or {}).get("size"))
            if type(size) is not int or size < 0:
                raise RuntimeError("Model metadata does not include complete file sizes for " + repo)
            path = _relative(root / "models" / repo.replace("/", "--"), item["rfilename"])
            total += size
            if not path.is_file() or path.stat().st_size != size:
                missing += size
        rows.append({"model": name, "repository": repo, "revision": metadata.get("sha"),
                     "snapshot_bytes": total, "remaining_bytes": missing})
    headroom = 12 * GIB + (0 if environment_ready else 20 * GIB)
    return {"models": rows, "headroom_bytes": headroom,
            "required_disk_gib": round((sum(row["remaining_bytes"] for row in rows) + headroom) / GIB, 2),
            "estimate_only": True, "metadata_checked_at": stamp()}


def mesh_preview(source, output):
    """CPU geometry preview in the isolated environment; no renderer or CUDA."""
    import numpy as np
    import trimesh
    from PIL import Image, ImageDraw
    mesh = trimesh.load(str(source), force="mesh", process=False)
    vertices, faces = np.asarray(mesh.vertices), np.asarray(mesh.faces)
    if vertices.ndim != 2 or faces.ndim != 2 or not len(faces) or not np.isfinite(vertices).all():
        raise ValueError("Mesh has no finite triangle geometry to preview")
    bounds = [vertices.min(axis=0), vertices.max(axis=0)]
    centered = vertices - (bounds[0] + bounds[1]) * 0.5
    yaw, pitch = np.radians(35), np.radians(-20)
    rotate_y = np.array([[np.cos(yaw), 0, np.sin(yaw)], [0, 1, 0], [-np.sin(yaw), 0, np.cos(yaw)]])
    rotate_x = np.array([[1, 0, 0], [0, np.cos(pitch), -np.sin(pitch)], [0, np.sin(pitch), np.cos(pitch)]])
    view = centered @ (rotate_x @ rotate_y).T
    scale = 640 / max(float(np.ptp(view[:, :2], axis=0).max()), 1e-8)
    points = np.column_stack((view[:, 0] * scale + 400, -view[:, 1] * scale + 380))
    triangles = view[faces]
    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    normals /= np.maximum(np.linalg.norm(normals, axis=1)[:, None], 1e-10)
    light = np.array([-0.25, 0.55, 0.8]); light /= np.linalg.norm(light)
    shade = 0.3 + 0.7 * np.abs(normals @ light)
    image = Image.new("RGB", (800, 800), (21, 27, 37))
    draw = ImageDraw.Draw(image)
    for index in np.argsort(triangles[:, :, 2].mean(axis=1)):
        color = tuple(int(channel * shade[index]) for channel in (128, 196, 226))
        draw.polygon([tuple(point) for point in points[faces[index]]], fill=color)
    draw.text((24, 24), "GEOMETRY PREVIEW / material colors omitted", fill=(223, 232, 243))
    draw.text((24, 758), f"{len(vertices):,} vertices   {len(faces):,} triangles", fill=(223, 232, 243))
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    image.save(output)
    return {"image": str(output), "vertices": len(vertices), "triangles": len(faces),
            "bounds": [value.tolist() for value in bounds], "materials_rendered": False}


def ensure_motion_tools(work_root, log_dir, *, environment=None, emit=print):
    """Explicit optional Motion setup; portable Blender is publisher-hash checked."""
    environment = dict(os.environ if environment is None else environment)
    for key in ("OPENAI_API_KEY", "HF_TOKEN", "PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"):
        environment.pop(key, None)
    log_dir, root = Path(log_dir), Path(work_root)
    tools = root / "tools"
    tools.mkdir(parents=True, exist_ok=True)
    portable = tools / "blender-4.3.2-linux-x64"
    candidates = [portable / "blender"]
    found = shutil.which("blender", path=environment.get("PATH"))
    if found:
        candidates.insert(0, Path(found))
    blender = None
    version = ""
    for candidate in candidates:
        if candidate.is_file():
            try:
                result = subprocess.run([str(candidate), "--version"], env=environment,
                                        capture_output=True, text=True, timeout=20, check=True)
                match = re.search(r"Blender (\d+)\.(\d+)", result.stdout)
                if match and tuple(map(int, match.groups())) >= (4, 3):
                    blender, version = candidate, result.stdout.splitlines()[0]
                    break
            except (OSError, subprocess.SubprocessError):
                continue
    if blender is None:
        if shutil.disk_usage(root).free < 4 * GIB:
            raise RuntimeError("Allow at least 4 GiB free disk for optional Blender setup")
        archive_name = "blender-4.3.2-linux-x64.tar.xz"
        archive = tools / archive_name
        sums = tools / "blender-4.3.2.sha256"
        base = "https://download.blender.org/release/Blender4.3/"
        for filename, destination in (("blender-4.3.2.sha256", sums), (archive_name, archive)):
            run_command(["curl", "--fail", "--location", "--output", destination, base + filename],
                        log=log_dir / (destination.name + ".download.log"), environment=environment, emit=emit,
                        timeout=600, capture_stdout=False)
        expected = next((line.split()[0] for line in sums.read_text().splitlines()
                         if len(line.split()) == 2 and line.split()[1].lstrip("*") == archive_name), None)
        if expected is None or not re.fullmatch(r"[0-9a-fA-F]{64}", expected) or digest(archive) != expected.lower():
            raise RuntimeError("Portable Blender archive failed its published SHA-256 check")
        with tarfile.open(archive) as source:
            for member in source.getmembers():
                parts = PurePosixPath(member.name).parts
                if not parts or parts[0] != portable.name or ".." in parts or member.name.startswith("/"):
                    raise RuntimeError("Unexpected portable Blender archive path")
            if not hasattr(tarfile, "data_filter"):
                raise RuntimeError("Update the notebook Python runtime before extracting Blender (safe tar filtering is required)")
            source.extractall(tools, filter="data")
        blender, version = portable / "blender", "Blender 4.3.2 (publisher archive SHA-256 verified)"
        archive.unlink()
    environment["PATH"] = str(blender.parent) + os.pathsep + environment.get("PATH", "")
    if not all(shutil.which(name, path=environment["PATH"]) for name in ("ffmpeg", "ffprobe")):
        run_command(["apt-get", "update", "-qq"], log=log_dir / "apt-update.log", environment=environment,
                    emit=emit, timeout=600, capture_stdout=False)
        run_command(["apt-get", "install", "-y", "ffmpeg"], log=log_dir / "apt-ffmpeg.log", environment=environment,
                    emit=emit, timeout=600, capture_stdout=False)
    ffmpeg, ffprobe = (shutil.which(name, path=environment["PATH"]) for name in ("ffmpeg", "ffprobe"))
    if not blender.is_file() or not ffmpeg or not ffprobe:
        raise RuntimeError("Optional Motion tools were not installed successfully")
    return {"environment": environment, "blender": str(blender), "blender_version": version,
            "ffmpeg": ffmpeg, "ffprobe": ffprobe}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    preview = sub.add_parser("preview")
    preview.add_argument("--input", required=True, type=Path)
    preview.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(mesh_preview(args.input, args.output), indent=2))
