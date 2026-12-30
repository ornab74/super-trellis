#!/usr/bin/env python3
"""Build four real canonical animation clips with an existing CPU Blender.

This is authored procedural animation, not motion capture or a learned motion
model. Only the Motion Studio canonical rest skeleton is supported. Source GLBs
are copied byte-for-byte and are never modified.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import shutil
import struct
import subprocess
import time
import uuid

from motion_studio import BONE_NAMES, glb_document, inspect_glb, sha256

CLIPS = ("idle", "walk", "run", "jump")
LOOP_CLIPS = ("idle", "walk", "run")
SPEED_HINTS = {"idle": 0.0, "walk": 1.4, "run": 2.8, "jump": 0.0}


def clip_specs(fps=24):
    if type(fps) is not int or not 12 <= fps <= 60:
        raise ValueError("fps must be an integer between 12 and 60")
    intervals = {"idle": fps * 2, "walk": fps, "run": max(8, round(fps * 2 / 3)),
                 "jump": max(8, round(fps * .70))}
    return {name: {"frame_start": 1, "frame_end": count + 1, "key_samples": count + 1,
                   "duration_s": count / fps, "loop": name in LOOP_CLIPS,
                   "root_motion": "in_place", "authored_speed_hint_m_s": SPEED_HINTS[name]}
            for name, count in intervals.items()}


def _load_container(path):
    path = Path(path)
    document = glb_document(path)
    raw = path.read_bytes()
    chunks, offset = [], 12
    while offset < len(raw):
        if offset + 8 > len(raw):
            raise ValueError("Truncated GLB chunk")
        size, kind = struct.unpack_from("<II", raw, offset)
        offset += 8
        if size % 4 or offset + size > len(raw):
            raise ValueError("Invalid GLB chunk size")
        chunks.append((kind, raw[offset:offset + size]))
        offset += size
    binary = next((data for kind, data in chunks if kind == 0x004E4942), b"")
    return document, binary, chunks


def _accessor(document, binary, index):
    accessors = document.get("accessors", [])
    if type(index) is not int or not 0 <= index < len(accessors):
        raise ValueError("Invalid animation accessor")
    item = accessors[index]
    widths = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}
    if item.get("componentType") != 5126 or item.get("type") not in widths or "sparse" in item:
        raise ValueError("Action validation expects ordinary float animation accessors")
    width, count = widths[item["type"]], item.get("count")
    if type(count) is not int or not 1 <= count <= 10000:
        raise ValueError("Animation sample count is outside supported bounds")
    view = document["bufferViews"][item["bufferView"]]
    if view.get("buffer", 0) != 0:
        raise ValueError("Animation data must be embedded in the GLB")
    start = int(view.get("byteOffset", 0)) + int(item.get("byteOffset", 0))
    stride = int(view.get("byteStride", width * 4))
    end = start + (count - 1) * stride + width * 4
    if stride < width * 4 or start < 0 or end > min(len(binary), int(view.get("byteOffset", 0)) + view["byteLength"]):
        raise ValueError("Animation accessor exceeds its buffer")
    rows = [struct.unpack_from("<" + "f" * width, binary, start + index * stride) for index in range(count)]
    if not all(math.isfinite(number) for row in rows for number in row):
        raise ValueError("Nonfinite animation samples")
    return rows


def _length(values):
    return math.sqrt(sum(value * value for value in values))


def _qnormal(q):
    scale = _length(q)
    if not .99 <= scale <= 1.01:
        raise ValueError("Animation quaternion is not normalized")
    return tuple(value / scale for value in q)


def _qmul(a, b):
    x, y, z, w = a
    X, Y, Z, W = b
    return (w * X + x * W + y * Z - z * Y,
            w * Y - x * Z + y * W + z * X,
            w * Z + x * Y - y * X + z * W,
            w * W - x * X - y * Y - z * Z)


def _rotation_step(a, b):
    a, b = _qnormal(a), _qnormal(b)
    delta = _qmul(b, (-a[0], -a[1], -a[2], a[3]))
    if delta[3] < 0:
        delta = tuple(-value for value in delta)
    size = _length(delta[:3])
    angle = 2 * math.atan2(size, max(0.0, delta[3]))
    return tuple(value * angle / size for value in delta[:3]) if size > 1e-12 else (0.0, 0.0, 0.0)


def validate_library(path, specs=None):
    """Measure actual exported glTF samples, including loop pose/velocity seams."""
    document, binary, _ = _load_container(path)
    basic = inspect_glb(path, require_animation=True)
    names = basic["animation_names"]
    if len(names) != 4 or set(names) != set(CLIPS):
        raise ValueError("The exported GLB must contain exactly idle, walk, run and jump animations")
    result = {}
    for animation in document["animations"]:
        name = animation["name"]
        report = {"channels": len(animation["channels"]), "rotation_endpoint_error_rad": 0.0,
                  "translation_endpoint_error_m": 0.0, "angular_velocity_seam_error_rad_s": 0.0,
                  "linear_velocity_seam_error_m_s": 0.0, "animated_rotation_channels": 0,
                  "maximum_rotation_excursion_rad": 0.0, "root_displacement_m": 0.0,
                  "measured_root_speed_m_s": 0.0, "time_start_s": 0.0, "time_end_s": 0.0,
                  "loop": name in LOOP_CLIPS, "seam_method": "first/last sampled interval finite differences"}
        seen = set()
        for channel in animation["channels"]:
            target = channel["target"]
            identity = (target.get("node"), target.get("path"))
            if identity in seen:
                raise ValueError("Duplicate node/path animation channel")
            seen.add(identity)
            sampler = animation["samplers"][channel["sampler"]]
            if sampler.get("interpolation", "LINEAR") != "LINEAR":
                raise ValueError("The action library must export its sampled linear channels")
            times = [row[0] for row in _accessor(document, binary, sampler["input"])]
            values = _accessor(document, binary, sampler["output"])
            if len(times) != len(values) or len(times) < 3 or any(b <= a for a, b in zip(times, times[1:])):
                raise ValueError("Animation samples must have increasing times and at least three values")
            duration = times[-1] - times[0]
            report["time_start_s"] = min(report["time_start_s"], times[0])
            report["time_end_s"] = max(report["time_end_s"], times[-1])
            first_dt, last_dt = times[1] - times[0], times[-1] - times[-2]
            if target["path"] == "rotation":
                endpoint = _length(_rotation_step(values[0], values[-1]))
                variation = max(_length(_rotation_step(values[0], row)) for row in values)
                outgoing = tuple(value / first_dt for value in _rotation_step(values[0], values[1]))
                incoming = tuple(value / last_dt for value in _rotation_step(values[-2], values[-1]))
                report["rotation_endpoint_error_rad"] = max(report["rotation_endpoint_error_rad"], endpoint)
                report["angular_velocity_seam_error_rad_s"] = max(report["angular_velocity_seam_error_rad_s"],
                    _length([a - b for a, b in zip(outgoing, incoming)]))
                report["maximum_rotation_excursion_rad"] = max(report["maximum_rotation_excursion_rad"], variation)
                report["animated_rotation_channels"] += int(variation > .005)
            elif target["path"] == "translation":
                endpoint = _length([a - b for a, b in zip(values[0], values[-1])])
                outgoing = [(b - a) / first_dt for a, b in zip(values[0], values[1])]
                incoming = [(b - a) / last_dt for a, b in zip(values[-2], values[-1])]
                report["translation_endpoint_error_m"] = max(report["translation_endpoint_error_m"], endpoint)
                report["linear_velocity_seam_error_m_s"] = max(report["linear_velocity_seam_error_m_s"],
                    _length([a - b for a, b in zip(outgoing, incoming)]))
                if document["nodes"][target["node"]].get("name") == "hips":
                    # glTF is Y-up. Vertical breathing/crouch is pose, not root travel.
                    travel = _length([values[-1][index] - values[0][index] for index in (0, 2)])
                    report["root_displacement_m"] = travel
                    report["measured_root_speed_m_s"] = travel / duration
        report["duration_s"] = report["time_end_s"] - report["time_start_s"]
        if report["animated_rotation_channels"] < 3 or report["maximum_rotation_excursion_rad"] < .01:
            raise ValueError(name + " lacks substantive animated bone poses")
        if specs is not None and abs(report["duration_s"] - specs[name]["duration_s"]) > 1e-4:
            raise ValueError(name + " lost its expected complete frame range")
        if name in LOOP_CLIPS:
            if max(report["rotation_endpoint_error_rad"], report["translation_endpoint_error_m"]) > 1e-4:
                raise ValueError(name + " does not close its loop pose")
            if max(report["angular_velocity_seam_error_rad_s"], report["linear_velocity_seam_error_m_s"]) > .005:
                raise ValueError(name + " does not close its sampled velocity seam")
        result[name] = report
    return {"status": "passed", "skin": basic, "clips": result,
            "scope": "actual exported linear glTF samples; not foot-contact, balance or arbitrary-rig validation"}


def _embed_metadata(path, specs):
    document, _, chunks = _load_container(path)
    document["asset"].setdefault("extras", {})["trellis_action_library"] = {
        "format": "trellis-canonical-actions-v1", "clips": specs,
        "provenance": "authored procedural motion; no captured performer or learned motion model",
        "root_motion": "in_place; game collider owns horizontal and ballistic movement"}
    raw = json.dumps(document, separators=(",", ":"), allow_nan=False).encode()
    raw += b" " * ((-len(raw)) % 4)
    new_chunks = [(0x4E4F534A, raw)] + [(kind, data) for kind, data in chunks if kind != 0x4E4F534A]
    length = 12 + sum(8 + len(data) for _, data in new_chunks)
    temporary = Path(path).with_suffix(".pending.glb")
    with temporary.open("wb") as stream:
        stream.write(struct.pack("<4sII", b"glTF", 2, length))
        for kind, data in new_chunks:
            stream.write(struct.pack("<II", len(data), kind))
            stream.write(data)
    temporary.replace(path)


def run_library(*, output_root, input_glb=None, fps=24, seed=42, blender_bin=None):
    specs = clip_specs(fps)
    if type(seed) is not int or not 0 <= seed <= 2**31 - 1:
        raise ValueError("seed must be an integer from 0 through 2147483647")
    source, source_info = None, {"kind": "original_procedural_demo"}
    if input_glb is not None:
        source = Path(input_glb).expanduser()
        document = glb_document(source)
        source_info = {"kind": "copied_canonical_glb", "sha256": sha256(source),
                       "bytes": source.stat().st_size, **inspect_glb(source, require_animation=True)}
        joints = {index for skin in document.get("skins", []) for index in skin.get("joints", [])}
        names = {document["nodes"][index].get("name") for index in joints}
        if names != set(BONE_NAMES) or len(document.get("skins", [])) != 1:
            raise ValueError("Input must have the exact Motion Studio canonical skeleton; arbitrary rigs are unsupported")
        source = source.resolve()
    binary = shutil.which(str(blender_bin or "blender"))
    if binary is None and blender_bin and Path(blender_bin).is_file():
        binary = str(Path(blender_bin).resolve())
    if binary is None:
        raise RuntimeError("Blender 4.3+ is required; supply --blender-bin or prepare optional Motion tools")
    root = Path(output_root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    job = root / ("actions-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8])
    job.mkdir()
    config = {"format": "trellis-action-job-v1", "fps": fps, "seed": seed, "clips": specs}
    if source:
        shutil.copy2(source, job / "source.glb")
        config["input_glb"] = "source.glb"
        source_info["copied_sha256"] = sha256(job / "source.glb")
    (job / "job.json").write_text(json.dumps(config, indent=2) + "\n")
    receipt = {"format": "trellis-action-library-v1", "status": "running", "job_dir": str(job),
               "character": str(job / "character.glb"), "scene": str(job / "actions.blend"),
               "manifest": str(job / "manifest.json"), "source": source_info, "clips": specs,
               "fps": fps, "seed": seed, "provenance": "authored procedural action curves; not motion capture",
               "implementation_sha256": {name: sha256(Path(__file__).with_name(name))
                                         for name in ("animation_library.py", "blender_action_worker.py")},
               "limitations": ["Only the Motion Studio canonical rest skeleton is supported.",
                               "No foot-contact IK, balance controller or ragdoll is implied.",
                               "The jump clip supplies poses; the game collider supplies ballistic translation.",
                               "Loop velocity checks measure adjacent exported samples, not continuous acceleration."]}
    (job / "manifest.json").write_text(json.dumps(receipt, indent=2, allow_nan=False) + "\n")
    started = time.monotonic()
    try:
        command = [binary, "--background", "--factory-startup", "--disable-autoexec", "--threads", "4",
                   "--python-exit-code", "1", "--python",
                   str(Path(__file__).with_name("blender_action_worker.py")), "--", "--job", str(job / "job.json")]
        with (job / "blender.log").open("w") as log:
            result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=600, check=False)
        if result.returncode:
            raise RuntimeError("Blender action export failed; inspect " + str(job / "blender.log"))
        worker = json.loads((job / "worker_receipt.json").read_text())
        if worker.get("status") != "completed":
            raise RuntimeError("Blender did not complete its canonical action export")
        _embed_metadata(job / "character.glb", specs)
        receipt["validation"] = validate_library(job / "character.glb", specs)
        receipt["worker"] = worker
        if source and (sha256(source) != source_info["sha256"] or sha256(job / "source.glb") != source_info["sha256"]):
            raise RuntimeError("Source preservation hash check failed")
        receipt["outputs"] = {name: {"bytes": (job / name).stat().st_size, "sha256": sha256(job / name)}
                              for name in ("character.glb", "actions.blend", "worker_receipt.json", "job.json")}
        receipt.update(status="completed", elapsed_seconds=round(time.monotonic() - started, 3))
    except Exception as exc:
        receipt.update(status="failed", error=str(exc), elapsed_seconds=round(time.monotonic() - started, 3))
        (job / "manifest.json").write_text(json.dumps(receipt, indent=2, allow_nan=False) + "\n")
        raise RuntimeError("Action library failed; evidence: " + str(job) + ". " + str(exc)) from exc
    (job / "manifest.json").write_text(json.dumps(receipt, indent=2, allow_nan=False) + "\n")
    return receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--input", dest="input_glb", type=Path)
    parser.add_argument("--fps", type=int, default=24)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--blender-bin")
    args = parser.parse_args(argv)
    try:
        receipt = run_library(**vars(args))
    except (ValueError, RuntimeError, OSError) as exc:
        parser.exit(2, "animation-library: " + str(exc) + "\n")
    print(json.dumps(receipt, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
