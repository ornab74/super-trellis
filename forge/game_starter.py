#!/usr/bin/env python3
"""Package a Motion Studio animated GLB as a small, playable Godot 4 project.

Creating the project needs only Python. An optional existing Godot executable
can perform a real headless import and movement/jump/collision smoke test.
The exporter does not download an engine, neural models, or external assets.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import shutil
import struct
import subprocess
import time
import uuid
import zipfile


TEMPLATES = Path(__file__).resolve().parent / "game_templates"
MAX_GLB = 256 * 1024**2


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024**2), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_glb(path: str | Path) -> dict:
    """Read the glTF metadata, requiring a portable animated, skinned asset."""
    path = Path(path).expanduser().resolve()
    if not path.is_file() or path.suffix.lower() != ".glb":
        raise ValueError("input must be an existing .glb from Motion Studio")
    size = path.stat().st_size
    if not 20 <= size <= MAX_GLB:
        raise ValueError("GLB must be between 20 bytes and 256 MiB")
    with path.open("rb") as handle:
        magic, version, length = struct.unpack("<4sII", handle.read(12))
        if magic != b"glTF" or version != 2 or length != size:
            raise ValueError("invalid glTF 2 GLB header or length")
        chunk_length, chunk_type = struct.unpack("<II", handle.read(8))
        if chunk_type != 0x4E4F534A or not 2 <= chunk_length <= min(size-20, 16*1024**2):
            raise ValueError("invalid or excessive GLB JSON chunk")
        try:
            doc = json.loads(handle.read(chunk_length).decode("utf-8"))
        except (ValueError, UnicodeError) as exc:
            raise ValueError("GLB metadata is not valid UTF-8 JSON") from exc
    if not isinstance(doc, dict) or doc.get("asset", {}).get("version") != "2.0":
        raise ValueError("expected glTF 2.0 metadata")
    for kind in ("buffers", "images"):
        for item in doc.get(kind, []):
            if not isinstance(item, dict) or ("uri" in item and not str(item["uri"]).startswith("data:")):
                raise ValueError("use a self-contained GLB; external resources are not copied or fetched")
    skins, animations, meshes = doc.get("skins", []), doc.get("animations", []), doc.get("meshes", [])
    if not skins or not animations or not meshes:
        raise ValueError("a skinned animated character is required; run Motion Studio first")
    names = [str(animation.get("name", f"animation_{index}")) for index, animation in enumerate(animations)]
    named = {name.lower().split("/")[-1].split("|")[-1].removeprefix("synthetic_"): name for name in names}
    extras = doc.get("asset", {}).get("extras", {})
    library = extras.get("trellis_action_library", {}) if isinstance(extras, dict) else {}
    library = library if isinstance(library, dict) else {}
    clip_metadata = library.get("clips", {})
    clip_metadata = clip_metadata if isinstance(clip_metadata, dict) else {}
    hints = {}
    for action, default in (("walk", 1.4), ("run", 2.8)):
        action_metadata = clip_metadata.get(action, {})
        action_metadata = action_metadata if isinstance(action_metadata, dict) else {}
        value = action_metadata.get("authored_speed_hint_m_s", default)
        if type(value) not in (int, float) or not math.isfinite(value) or not .2 <= value <= 8:
            raise ValueError("Invalid authored movement-speed hint")
        hints[action] = float(value)
    return {"bytes": size, "sha256": sha256(path), "mesh_count": len(meshes), "skin_count": len(skins),
            "joint_count": len({joint for skin in skins for joint in skin.get("joints", [])}),
            "animations": names, "named_action_library": all(action in named for action in ("idle", "walk", "run", "jump")),
            "action_clips": {action: named[action] for action in ("idle", "walk", "run", "jump") if action in named},
            "authored_speed_hints_m_s": hints}


def validate_project(project: Path, godot_bin: str) -> dict:
    binary = shutil.which(str(godot_bin))
    if not binary:
        candidate = Path(godot_bin).expanduser().resolve()
        if not candidate.is_file():
            raise ValueError("Godot executable was not found")
        binary = str(candidate)
    commands = [
        [binary, "--headless", "--path", str(project), "--editor", "--import"],
        [binary, "--headless", "--path", str(project), "--fixed-fps", "60", "--", "--smoke-test"],
    ]
    started = time.monotonic()
    for index, command in enumerate(commands):
        with (project.parent / f"godot-{index+1}.log").open("w", encoding="utf-8") as log:
            try:
                result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=180, check=False)
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError(f"Godot validation timed out; see godot-{index+1}.log") from exc
        if result.returncode:
            raise RuntimeError(f"Godot validation failed with code {result.returncode}; see godot-{index+1}.log")
    report_path = project / "smoke_report.json"
    if not report_path.is_file():
        raise RuntimeError("Godot exited without its expected movement/animation smoke report")
    report = json.loads(report_path.read_text())
    if not report.get("passed"):
        raise RuntimeError("Godot smoke checks failed; inspect smoke_report.json")
    return {"status": "passed", "elapsed_s": time.monotonic()-started, **report}


def create_project(*, input_glb: str | Path, output_root: str | Path,
                   title: str = "Trellis Motion Playground", clip: str = "",
                   godot_bin: str | None = None) -> dict:
    input_glb = Path(input_glb).expanduser().resolve()
    metadata = inspect_glb(input_glb)
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 100 or any(ord(c) < 32 for c in title):
        raise ValueError("title must contain 1–100 printable characters")
    if not isinstance(clip, str) or len(clip) > 200:
        raise ValueError("clip must be a string of at most 200 characters")
    if clip and clip not in metadata["animations"]:
        raise ValueError("Requested clip is absent from the source GLB: " + clip)
    root = Path(output_root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    job = root / ("game-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8])
    project = job / "godot"
    (project / "assets").mkdir(parents=True)
    for name in ("main.gd", "character.gd", "Main.tscn", "project.godot"):
        shutil.copyfile(TEMPLATES / name, project / name)
    shutil.copyfile(input_glb, project / "assets/character.glb")
    full_library = metadata["named_action_library"] and not clip
    config = {"title": title.strip(), "clip": clip, "source_sha256": metadata["sha256"],
              "expected_action_library": full_library,
              "walk_speed_hint_m_s": metadata["authored_speed_hints_m_s"]["walk"],
              "run_speed_hint_m_s": metadata["authored_speed_hints_m_s"]["run"],
              "source": "user supplied animated GLB; procedural if produced by Motion Studio demo",
              "planar_root_motion": "linear travel removed from copied runtime animations; periodic sway retained; collider owns locomotion"}
    (project / "character_config.json").write_text(json.dumps(config, indent=2)+"\n", encoding="utf-8")
    (project / "README.md").write_text(
        "# "+title.strip()+"\n\nOpen `project.godot` in Godot 4.3 or newer and press F6/F5.\n\n"
        "Controls: WASD/arrows move, Shift runs, Space jumps, R resets. The camera follows automatically.\n\n"
        "This is a small character-controller test arena. The GLB is preserved byte for byte; "
        "linear horizontal root travel is removed from a runtime copy of its animation, preserving "
        "periodic sway. When root speed is measurable, controller speed and animation cadence are "
        "matched to it. A complete named idle/walk/run/jump library enables a movement-driven state "
        "machine with 0.12–0.16 second crossfades. Idle keeps breathing, walk/run follow speed, jump "
        "plays once, and landing briefly blends toward idle before grounded locomotion resumes. "
        "Landing is a state using the idle clip, not a fabricated fifth animation. The collider owns "
        "ballistic jump translation. Authored in-place clips use separately labelled speed hints. "
        "With only one selected source clip, the compatibility path plays it while moving and pauses "
        "on idle. Only compatible pose endpoints loop; finite clips play once per movement press. "
        "Use --clip to deliberately select that single-clip path. Missing clips are never invented, "
        "and no in-engine foot IK or ragdoll is supplied.\n\n"
        "The arena and collision shapes are procedural. They are not neural world generation. "
        "The character's source/provenance is recorded in `manifest.json`.\n\n"
        "Headless check: `godot --headless --path . --editor --import`, then "
        "`godot --headless --path . --fixed-fps 60 -- --smoke-test`.\n", encoding="utf-8")
    validation = validate_project(project, godot_bin) if godot_bin else {
        "status": "not_run", "reason": "no Godot executable supplied; project creation alone is not runtime validation"}
    manifest = {"schema": "super-trellis-game-starter-v1", "input": metadata, "validation": validation,
                "controls": {"move": "WASD / arrows", "run": "Shift", "jump": "Space", "reset": "R"},
                "animation_mode": "named_action_state_machine" if full_library else "single_clip_compatibility",
                "limitations": ["Requires real named idle/walk/run/jump clips for the action state machine; otherwise uses one clip.",
                                "Landing blends to the idle source animation; there is no separate landing clip.",
                                "Endpoint loop check does not prove velocity continuity for arbitrary imported clips.",
                                "Speed matching reduces sliding but final in-engine foot contact is not validated.",
                                "Capsule collision proxy; no dynamic ragdoll or per-limb contact solver.",
                                "Canonical upright humanoids are the intended input; inspect other proportions."],
                "files": {path.relative_to(project).as_posix(): {"sha256": sha256(path), "bytes": path.stat().st_size}
                          for path in sorted(project.rglob("*")) if path.is_file() and ".godot" not in path.parts
                          and not path.name.endswith((".import", ".uid"))}}
    (project / "manifest.json").write_text(json.dumps(manifest, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    archive = job / "playable_character.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as output:
        for path in sorted(project.rglob("*")):
            if path.is_file() and ".godot" not in path.parts and not path.name.endswith((".import", ".uid")):
                output.write(path, "godot/"+path.relative_to(project).as_posix())
    return {"job_dir": str(job), "project": str(project/"project.godot"), "archive": str(archive),
            "archive_sha256": sha256(archive), "manifest": str(project/"manifest.json"), "validation": validation}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, dest="input_glb")
    parser.add_argument("--output-root", required=True)
    parser.add_argument("--title", default="Trellis Motion Playground")
    parser.add_argument("--clip", default="")
    parser.add_argument("--godot-bin", help="optional existing executable for real import/physics validation")
    args = parser.parse_args(argv)
    try:
        result = create_project(**vars(args))
    except (ValueError, RuntimeError, OSError) as exc:
        parser.exit(2, f"game-starter: {exc}\n")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
