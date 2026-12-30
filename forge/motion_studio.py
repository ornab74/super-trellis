"""Bounded Blender rigging, BVH retargeting, Bullet simulation and silent video.

This launcher uses only the Python standard library. Blender runs separately with
automatic script execution disabled. Every job gets a new directory; input assets
are copied and hashed, never modified. Procedural clips are not motion capture.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time

MODES = ("demo", "rig", "retarget")
MOTIONS = ("idle", "walk", "run", "jump")
MAX_GLB_BYTES = 256 * 1024 * 1024
MAX_BVH_BYTES = 32 * 1024 * 1024
MAX_VERTICES = 300000

# name, parent, head, tail. Blender meters, Z up, character faces -Y.
REST_BONES = [
    ("hips", None, (0, 0, 1.00), (0, 0, 1.12)),
    ("spine", "hips", (0, 0, 1.12), (0, 0, 1.38)),
    ("chest", "spine", (0, 0, 1.38), (0, 0, 1.60)),
    ("neck", "chest", (0, 0, 1.60), (0, 0, 1.72)),
    ("head", "neck", (0, 0, 1.72), (0, 0, 1.96)),
]
for _side, _sign in (("L", 1), ("R", -1)):
    REST_BONES.extend([
        ("upper_arm." + _side, "chest", (_sign * .20, 0, 1.55), (_sign * .58, 0, 1.55)),
        ("forearm." + _side, "upper_arm." + _side, (_sign * .58, 0, 1.55), (_sign * .92, 0, 1.55)),
        ("hand." + _side, "forearm." + _side, (_sign * .92, 0, 1.55), (_sign * 1.09, 0, 1.55)),
        ("thigh." + _side, "hips", (_sign * .13, 0, 1.00), (_sign * .13, 0, .58)),
        ("shin." + _side, "thigh." + _side, (_sign * .13, 0, .58), (_sign * .13, 0, .16)),
        ("foot." + _side, "shin." + _side, (_sign * .13, 0, .16), (_sign * .13, -.22, .08)),
    ])
BONE_NAMES = tuple(row[0] for row in REST_BONES)


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _regular_file(path, suffix, limit):
    path = Path(path).expanduser()
    if path.is_symlink() or not path.is_file() or path.suffix.lower() != suffix:
        raise ValueError(f"Expected an ordinary {suffix} file: {path}")
    if not 1 <= path.stat().st_size <= limit:
        raise ValueError(f"{suffix} file is empty or exceeds {limit // (1024 * 1024)} MiB")
    return path.resolve()


def glb_document(path):
    """Read the bounded JSON chunk without decoding geometry or external URIs."""
    path = _regular_file(path, ".glb", MAX_GLB_BYTES)
    with path.open("rb") as stream:
        header = stream.read(12)
        if len(header) != 12:
            raise ValueError("Truncated GLB header")
        magic, version, length = struct.unpack("<4sII", header)
        if magic != b"glTF" or version != 2 or length != path.stat().st_size:
            raise ValueError("Expected a complete glTF 2.0 binary container")
        chunk = stream.read(8)
        if len(chunk) != 8:
            raise ValueError("GLB JSON chunk is absent")
        size, kind = struct.unpack("<II", chunk)
        if kind != 0x4E4F534A or size > 8 * 1024 * 1024 or size > length - 20:
            raise ValueError("Invalid or oversized GLB JSON chunk")
        document = json.loads(stream.read(size).decode("utf-8").rstrip("\x00 \t\r\n"))
    if not isinstance(document, dict) or document.get("asset", {}).get("version") != "2.0":
        raise ValueError("Invalid glTF asset metadata")
    for collection in ("buffers", "images"):
        for item in document.get(collection, []):
            if "uri" in item and not str(item["uri"]).startswith("data:"):
                raise ValueError("Embed all textures and buffers in the GLB before rigging; external paths are unsupported")
    return document


def inspect_glb(path, *, require_animation=False):
    document = glb_document(path)
    meshes = document.get("meshes", [])
    if not meshes or len(meshes) > 128:
        raise ValueError("The asset must contain between 1 and 128 meshes")
    accessors = document.get("accessors", [])
    vertices = 0
    skinned = 0
    for mesh in meshes:
        for primitive in mesh.get("primitives", []):
            attributes = primitive.get("attributes", {})
            index = attributes.get("POSITION")
            if type(index) is not int or not 0 <= index < len(accessors):
                raise ValueError("GLB primitive is missing a valid position accessor")
            count = accessors[index].get("count")
            if type(count) is not int or count <= 0:
                raise ValueError("Invalid GLB vertex count")
            vertices += count
            skinned += int("JOINTS_0" in attributes and "WEIGHTS_0" in attributes)
    if vertices == 0:
        raise ValueError("GLB meshes do not contain any vertex primitives")
    if vertices > MAX_VERTICES:
        raise ValueError(f"Rigging is bounded to {MAX_VERTICES:,} vertices; simplify the input first")
    skins = document.get("skins", [])
    animations = document.get("animations", [])
    for animation in animations:
        targets = [(channel.get("target", {}).get("node"), channel.get("target", {}).get("path"))
                   for channel in animation.get("channels", [])]
        if len(targets) != len(set(targets)):
            raise ValueError("GLB animation contains duplicate channels for the same node and transform")
    channels = sum(len(animation.get("channels", [])) for animation in animations)
    joints = max((len(skin.get("joints", [])) for skin in skins), default=0)
    if require_animation and not (skins and skinned and joints >= 3 and channels):
        raise RuntimeError("Export lacks a real skin, joint weights, or animation channels")
    return {"meshes": len(meshes), "vertices": vertices, "skins": len(skins),
            "skinned_primitives": skinned, "max_skin_joints": joints,
            "animations": len(animations), "animation_channels": channels,
            "animation_names": [a.get("name", "") for a in animations]}


def parse_bvh(path):
    """Parse BVH as bounded numerical data. No scripts or expressions execute."""
    path = _regular_file(path, ".bvh", MAX_BVH_BYTES)
    text = path.read_text(encoding="utf-8-sig")
    sections = re.split(r"(?im)^\s*MOTION\s*$", text)
    if len(sections) != 2:
        raise ValueError("BVH must contain one HIERARCHY and one MOTION section")
    tokens = re.findall(r"[{}]|[^\s{}]+", sections[0])
    cursor, channel_count, nodes = 0, 0, []
    names = set()

    def take(expected=None):
        nonlocal cursor
        if cursor >= len(tokens):
            raise ValueError("Truncated BVH hierarchy")
        value = tokens[cursor]
        cursor += 1
        if expected is not None and value != expected:
            raise ValueError(f"Expected BVH token {expected}, found {value}")
        return value

    def number():
        value = float(take())
        if not math.isfinite(value) or abs(value) > 100000:
            raise ValueError("BVH offset is nonfinite or outside the supported range")
        return value

    def joint(kind, parent, depth=0):
        nonlocal channel_count
        if depth > 32 or len(nodes) >= 128:
            raise ValueError("BVH exceeds 128 joints or 32 hierarchy levels")
        take(kind)
        name = take()
        if not re.fullmatch(r"[A-Za-z0-9_.:\-]{1,63}", name) or name in names:
            raise ValueError("BVH joint names must be unique, at most 63 ASCII letters/digits/_.:-")
        names.add(name)
        take("{")
        take("OFFSET")
        offset = [number(), number(), number()]
        take("CHANNELS")
        count = int(take())
        if not 0 <= count <= 6:
            raise ValueError("BVH joints support at most six channels")
        channels = [take() for _ in range(count)]
        allowed = {axis + suffix for axis in "XYZ" for suffix in ("position", "rotation")}
        if len(set(channels)) != count or not set(channels) <= allowed:
            raise ValueError("Invalid or duplicate BVH channels")
        rotations = [channel for channel in channels if channel.endswith("rotation")]
        if len(rotations) not in (0, 3):
            raise ValueError("BVH rotations must specify all three axes")
        node = {"name": name, "parent": parent, "offset": offset, "channels": channels,
                "channel_start": channel_count, "end_offset": None}
        nodes.append(node)
        channel_count += count
        while cursor < len(tokens) and tokens[cursor] != "}":
            if tokens[cursor] == "JOINT":
                joint("JOINT", name, depth + 1)
            elif tokens[cursor] == "End":
                take("End"); take("Site"); take("{"); take("OFFSET")
                node["end_offset"] = [number(), number(), number()]
                take("}")
            else:
                raise ValueError("Unsupported BVH hierarchy token: " + tokens[cursor])
        take("}")

    take("HIERARCHY")
    joint("ROOT", None)
    if cursor != len(tokens) or not channel_count:
        raise ValueError("Unexpected content after BVH hierarchy or no motion channels")
    lines = sections[1].strip().splitlines()
    if len(lines) < 3:
        raise ValueError("Truncated BVH motion header")
    frames_match = re.fullmatch(r"\s*Frames:\s*(\d+)\s*", lines[0], re.IGNORECASE)
    time_match = re.fullmatch(r"\s*Frame\s+Time:\s*([^\s]+)\s*", lines[1], re.IGNORECASE)
    if not frames_match or not time_match:
        raise ValueError("Invalid BVH frame count or frame time")
    count = int(frames_match[1])
    frame_time = float(time_match[1])
    if not 2 <= count <= 20000 or count * channel_count > 2000000:
        raise ValueError("BVH must contain 2–20,000 frames and at most two million channel values")
    if not math.isfinite(frame_time) or not .001 <= frame_time <= 1:
        raise ValueError("BVH frame time must be between 0.001 and 1 second")
    values = " ".join(lines[2:]).split()
    if len(values) != count * channel_count:
        raise ValueError("BVH frame/channel count does not match its motion data")
    frames = []
    for start in range(0, len(values), channel_count):
        row = [float(value) for value in values[start:start + channel_count]]
        if any(not math.isfinite(value) or abs(value) > 1e7 for value in row):
            raise ValueError("BVH motion contains nonfinite or excessive values")
        frames.append(row)
    return {"nodes": nodes, "frames": frames, "frame_time": frame_time,
            "frame_count": count, "channel_count": channel_count,
            "duration_seconds": (count - 1) * frame_time}


def bone_mapping(nodes, explicit=None):
    source_names = {node["name"] for node in nodes}
    if explicit is not None:
        if not isinstance(explicit, dict) or any(not isinstance(k, str) or not isinstance(v, str)
                                                for k, v in explicit.items()):
            raise ValueError("Bone map must be a JSON object mapping target bone names to BVH joint names")
        unknown_targets = set(explicit) - set(BONE_NAMES)
        unknown_sources = set(explicit.values()) - source_names
        if unknown_targets or unknown_sources:
            raise ValueError(f"Unsupported bone mapping: targets={sorted(unknown_targets)}, sources={sorted(unknown_sources)}")
        mapping = dict(explicit)
    else:
        def normalized(value):
            return re.sub(r"[^a-z0-9]", "", value.rsplit(":", 1)[-1].lower())
        candidates = {}
        for name in source_names:
            candidates.setdefault(normalized(name), []).append(name)
        aliases = {"hips": ["hips", "pelvis", "root"], "spine": ["spine", "lowerback"],
                   "chest": ["chest", "spine1", "spine2", "upperback"],
                   "neck": ["neck"], "head": ["head"]}
        for side, word in (("L", "left"), ("R", "right")):
            aliases.update({
                "upper_arm." + side: ["upper_arm." + side, word + "arm", word + "upperarm"],
                "forearm." + side: ["forearm." + side, word + "forearm", word + "lowerarm"],
                "hand." + side: ["hand." + side, word + "hand"],
                "thigh." + side: ["thigh." + side, word + "upleg", word + "thigh"],
                "shin." + side: ["shin." + side, word + "leg", word + "shin"],
                "foot." + side: ["foot." + side, word + "foot"],
            })
        mapping = {}
        for target, options in aliases.items():
            if target in source_names:
                mapping[target] = target
                continue
            for option in options:
                matches = candidates.get(normalized(option), [])
                if len(matches) == 1:
                    mapping[target] = matches[0]
                    break
    if "hips" not in mapping or len(mapping) < 3:
        raise ValueError("Retargeting needs a mapped hips/root and at least two other bones; provide --bone-map")
    roots = {node["name"] for node in nodes if node["parent"] is None}
    if mapping["hips"] not in roots:
        raise ValueError("The target hips must map to the BVH root joint")
    return mapping


def validate_settings(mode, motion, duration, fps, width, height, seed):
    if mode not in MODES or motion not in MOTIONS:
        raise ValueError("Unsupported motion mode or synthetic clip")
    if not isinstance(duration, (int, float)) or not math.isfinite(duration) or not 2 <= duration <= 10:
        raise ValueError("Duration must be between 2 and 10 seconds")
    if type(fps) is not int or not 8 <= fps <= 30:
        raise ValueError("Frame rate must be between 8 and 30 fps")
    if any(type(value) is not int or value % 2 for value in (width, height)):
        raise ValueError("Render dimensions must be even integers")
    if not 256 <= width <= 1280 or not 256 <= height <= 720 or width * height > 921600:
        raise ValueError("Render dimensions must be within 256–1280 by 256–720")
    if type(seed) is not int or not 0 <= seed < 2**31:
        raise ValueError("Seed must be a nonnegative 31-bit integer")
    return max(2, round(duration * fps))


def _binary(name, override=None):
    candidate = str(override) if override is not None else name
    found = shutil.which(candidate)
    if not found:
        raise RuntimeError(f"{name} is required; install it or pass its executable path")
    return str(Path(found).resolve())


def _run(command, log, timeout):
    with Path(log).open("w", encoding="utf-8") as stream:
        try:
            result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT,
                                    timeout=timeout, check=False)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"Process timed out after {timeout}s; inspect {log}") from None
    if result.returncode:
        raise RuntimeError(f"Process exited {result.returncode}; inspect {log}")


def inspect_video(path, ffprobe, width, height, fps, frames):
    result = subprocess.run([ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                            capture_output=True, text=True, timeout=30, check=True)
    metadata = json.loads(result.stdout)
    streams = metadata.get("streams", [])
    video = [stream for stream in streams if stream.get("codec_type") == "video"]
    if len(video) != 1 or any(stream.get("codec_type") == "audio" for stream in streams):
        raise RuntimeError("Preview must contain exactly one video stream and no audio")
    stream = video[0]
    if stream.get("codec_name") != "h264" or (stream.get("width"), stream.get("height")) != (width, height):
        raise RuntimeError("Preview codec or dimensions do not match the requested render")
    duration = float(metadata["format"]["duration"])
    if abs(duration - frames / fps) > .15:
        raise RuntimeError("Preview duration does not match the rendered frame sequence")
    if "nb_frames" in stream and int(stream["nb_frames"]) != frames:
        raise RuntimeError("Preview frame count does not match the render")
    return {"codec": "h264", "width": width, "height": height, "frames": frames,
            "fps": fps, "duration_seconds": duration, "audio_streams": 0}


def run_job(*, output_root, mode="demo", input_glb=None, bvh=None, bone_map=None,
            motion="walk", duration=4.0, fps=12, width=640, height=480, seed=42,
            render=True, physics=True, blender_bin=None, ffmpeg_bin=None, repair_contacts=False):
    frames = validate_settings(mode, motion, duration, fps, width, height, seed)
    if mode == "rig" and input_glb is None:
        raise ValueError("rig mode requires --input with an upright humanoid GLB")
    if mode == "demo" and input_glb is not None:
        raise ValueError("Use rig or retarget mode for a supplied GLB")
    if mode == "retarget" and bvh is None:
        raise ValueError("retarget mode requires --bvh")
    if mode != "retarget" and (bvh is not None or bone_map is not None):
        raise ValueError("BVH and bone mappings are only accepted by retarget mode")
    if any(type(value) is not bool for value in (render, physics, repair_contacts)):
        raise ValueError("render, physics and repair_contacts must be booleans")
    if repair_contacts and mode != "retarget":
        raise ValueError("Contact repair is currently supported only in retarget mode")
    sources, source_info, mapping = {}, {}, None
    if input_glb is not None:
        sources["input_glb"] = _regular_file(input_glb, ".glb", MAX_GLB_BYTES)
        source_info["asset"] = inspect_glb(sources["input_glb"])
    if bvh is not None:
        sources["bvh"] = _regular_file(bvh, ".bvh", MAX_BVH_BYTES)
        parsed = parse_bvh(sources["bvh"])
        explicit = None
        if bone_map is not None:
            sources["bone_map"] = _regular_file(bone_map, ".json", 65536)
            explicit = json.loads(sources["bone_map"].read_text(encoding="utf-8"))
        mapping = bone_mapping(parsed["nodes"], explicit)
        source_info["bvh"] = {key: parsed[key] for key in ("frame_count", "frame_time", "duration_seconds", "channel_count")}
        del parsed
    blender = _binary("blender", blender_bin)
    ffmpeg = _binary("ffmpeg", ffmpeg_bin) if render else None
    ffprobe = _binary("ffprobe") if render else None
    root = Path(output_root).expanduser()
    if root.is_symlink() or (root.exists() and not root.is_dir()):
        raise ValueError("Output root must be an ordinary directory")
    root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    job = Path(tempfile.mkdtemp(prefix=f"motion-{stamp}-", dir=root.resolve()))
    config = {"format": "trellis-motion-job-v1", "mode": mode, "motion": motion,
              "duration": duration, "fps": fps, "width": width, "height": height,
              "seed": seed, "frames": frames, "render": render, "physics": physics,
              "repair_contacts": repair_contacts, "mapping": mapping, "source_info": source_info}
    provenance = {}
    for key, source in sources.items():
        destination = job / {"input_glb": "source.glb", "bvh": "source.bvh", "bone_map": "source_bone_map.json"}[key]
        shutil.copyfile(source, destination)
        config[key] = destination.name
        provenance[key] = {"filename": source.name, "sha256": sha256(destination), "bytes": destination.stat().st_size}
    (job / "job.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    receipt = {"format": "trellis-motion-receipt-v1", "status": "running", "job_dir": str(job),
               "mode": mode, "sources": provenance, "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
               "requested": {key: config[key] for key in ("motion", "duration", "fps", "width", "height", "render", "physics", "seed", "repair_contacts")}}
    started = time.monotonic()
    try:
        worker = Path(__file__).with_name("blender_motion_worker.py").resolve()
        _run([blender, "--background", "--factory-startup", "--disable-autoexec", "--threads", "4",
              "--python-exit-code", "1", "--python", str(worker), "--", "--job", str(job / "job.json")],
             job / "blender.log", timeout=1800)
        worker_receipt = json.loads((job / "worker_receipt.json").read_text(encoding="utf-8"))
        if worker_receipt.get("status") != "completed":
            raise RuntimeError("Blender did not complete the motion pipeline")
        receipt["blender"] = worker_receipt
        receipt["glb_validation"] = inspect_glb(job / "character.glb", require_animation=True)
        if not (job / "scene.blend").is_file() or (job / "scene.blend").stat().st_size < 1024:
            raise RuntimeError("Blender project was not saved")
        if render:
            rendered = sorted((job / "frames").glob("frame_*.png"))
            if len(rendered) != frames or any(path.stat().st_size < 100 for path in rendered):
                raise RuntimeError("Blender did not render the complete frame sequence")
            _run([ffmpeg, "-hide_banner", "-loglevel", "warning", "-n", "-framerate", str(fps),
                  "-start_number", "1", "-i", str(job / "frames/frame_%04d.png"), "-frames:v", str(frames),
                  "-c:v", "libx264", "-preset", "fast", "-crf", "21", "-pix_fmt", "yuv420p", "-an",
                  "-movflags", "+faststart", str(job / "preview.mp4")], job / "ffmpeg.log", timeout=180)
            receipt["video_validation"] = inspect_video(job / "preview.mp4", ffprobe, width, height, fps, frames)
            shutil.copyfile(rendered[frames // 3], job / "poster.png")
        receipt["outputs"] = {}
        for name in ("character.glb", "scene.blend", "preview.mp4", "poster.png", "bone_map.example.json", "physics_samples.json", "contact_repair.json"):
            path = job / name
            if path.is_file():
                receipt["outputs"][name] = {"bytes": path.stat().st_size, "sha256": sha256(path)}
        receipt.update(status="completed", elapsed_seconds=round(time.monotonic() - started, 2))
    except Exception as error:
        receipt.update(status="failed", error=f"{type(error).__name__}: {error}",
                       elapsed_seconds=round(time.monotonic() - started, 2))
        (job / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        raise RuntimeError(f"Motion job failed; receipt and logs: {job}. {error}") from error
    (job / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


def create_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=MODES)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--input", dest="input_glb", type=Path)
    parser.add_argument("--bvh", type=Path)
    parser.add_argument("--bone-map", type=Path, help="JSON target-bone to BVH-joint mapping")
    parser.add_argument("--motion", choices=MOTIONS, default="walk")
    parser.add_argument("--duration", type=float, default=4.0)
    parser.add_argument("--fps", type=int, default=12)
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=480)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--no-render", action="store_false", dest="render")
    parser.add_argument("--no-physics", action="store_false", dest="physics")
    parser.add_argument("--repair-contacts", action="store_true",
                        help="Opt-in bounded kinematic stance repair after BVH retargeting; writes before/after metrics")
    parser.add_argument("--blender-bin")
    parser.add_argument("--ffmpeg-bin")
    return parser


def main(argv=None):
    try:
        receipt = run_job(**vars(create_parser().parse_args(argv)))
    except (ValueError, RuntimeError, OSError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps(receipt, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
