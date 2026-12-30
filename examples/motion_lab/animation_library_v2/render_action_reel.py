"""Render the saved action-library scene as an honest, silent in-place reel.

Run with Blender 4.3+: --background --factory-startup --disable-autoexec
--python render_action_reel.py -- --input actions.blend --output-dir /path/to/reel
Encode the numbered PNGs with the ffmpeg command in this folder's README.
The script renders existing actions; it does not generate or modify their keys.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "forge"))
from blender_motion_worker import setup_scene, add_light, box, material, camera_hud


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    source, output = args.input.resolve(), args.output_dir.resolve()
    if not source.is_file() or source.suffix != ".blend":
        raise ValueError("Provide the saved action-library .blend scene")
    output.mkdir(parents=True, exist_ok=False)
    frames = output / "frames"
    frames.mkdir()
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    started = time.monotonic()
    bpy.ops.wm.open_mainfile(filepath=str(source), use_scripts=False)
    rigs = [obj for obj in bpy.context.scene.objects if obj.type == "ARMATURE"]
    if len(rigs) != 1:
        raise ValueError("This evidence reel expects the single canonical character")
    rig = rigs[0]
    actions = {name: bpy.data.actions.get(name) for name in ("idle", "walk", "run", "jump")}
    if any(value is None for value in actions.values()):
        raise ValueError("The scene must contain all four named actions")
    source_fps = bpy.context.scene.render.fps / bpy.context.scene.render.fps_base
    fps, width, height = 12, 640, 480
    # 2s idle, 2s walk, 4/3s run, .75s jump plus .25s final-pose hold.
    sections = (("idle", 24), ("walk", 24), ("run", 16), ("jump", 12))
    frame_count = sum(count for _, count in sections)
    scene = setup_scene({"width": width, "height": height, "fps": fps, "frames": frame_count})
    scene.render.threads_mode, scene.render.threads = "FIXED", 4
    text = material("Reel white", (.80, .91, 1), emission=1.4)
    muted = material("Reel slate", (.40, .57, .68), emission=1.0)
    accent = material("Reel turquoise", (.04, .77, .88), emission=1.2)
    floor = material("Reel floor", (.018, .034, .053), .1, .65)
    box("Studio ground", (0, 0, -.095), (12, 12, .17), floor, .01)
    for i in range(-3, 4):
        box("Metric floor line", (i*.5, .0, -.007), (.012, 5, .007), muted, .001)
    add_light("Soft cool key", (-3, -4, 6), 850, 5, (.72, .88, 1))
    add_light("Warm fill", (4, -1, 4), 650, 4, (1, .75, .50))
    add_light("Turquoise rim", (0, 4, 5), 1000, 3, (.30, .85, 1))
    camera_data = bpy.data.cameras.new("Reel camera")
    camera = bpy.data.objects.new("Reel camera", camera_data)
    scene.collection.objects.link(camera)
    target = Vector((0, 0, 1.05))
    camera.location = target + Vector((3.1, -6.5, 1.7))
    camera.rotation_euler = (target-camera.location).to_track_quat("-Z", "Y").to_euler()
    camera_data.type, camera_data.ortho_scale = "ORTHO", 4.7
    scene.camera = camera
    camera_hud(camera, "CREATION / ACTIONS", -2.13, 1.47, .17, text)
    label = camera_hud(camera, "", -2.13, 1.23, .12, accent)
    camera_hud(camera, "ORIGINAL PROCEDURAL CHARACTER / SYNTHETIC CLIPS", -2.13, -1.44, .072, text)
    camera_hud(camera, "IN-PLACE PREVIEW / CPU BLENDER / SILENT VIDEO", -2.13, -1.59, .066, muted)
    footnote = camera_hud(camera, "", -2.13, 1.05, .065, muted)
    rows, index = [], 0
    for name, count in sections:
        action = actions[name]
        rig.animation_data.action = action
        start, end = map(float, action.frame_range)
        span = end-start
        label.data.body = name.upper() + (" / ONE-SHOT POSE" if name == "jump" else " / LOOP")
        footnote.data.body = ("GAME COLLIDER OWNS JUMP HEIGHT; THIS REEL SHOWS POSES" if name == "jump"
                             else "MEASURED FORWARD ROOT SPEED: 0 M/S")
        for local in range(count):
            source_frame = min(end, start+local*source_fps/fps) if name == "jump" else start+(local*source_fps/fps) % span
            integer = int(source_frame)
            scene.frame_set(integer, subframe=source_frame-integer)
            scene.render.filepath = str(frames / f"frame_{index:05d}.png")
            bpy.ops.render.render(write_still=True)
            rows.append({"output_frame": index, "action": name, "source_frame": source_frame})
            index += 1
    if hashlib.sha256(source.read_bytes()).hexdigest() != source_hash:
        raise RuntimeError("Source scene unexpectedly changed")
    report = {"status": "completed", "source_scene_sha256": source_hash,
              "blender_version": bpy.app.version_string, "render_device": "CPU",
              "width": width, "height": height, "fps": fps, "frame_count": frame_count,
              "duration_s": frame_count/fps, "elapsed_s": time.monotonic()-started,
              "source_fps": source_fps, "samples": rows,
              "scope": "existing authored actions, rendered in-place; not Godot capture, mocap, balance or contact validation"}
    (output / "render_receipt.json").write_text(json.dumps(report, indent=2)+"\n")
    print("ACTION_REEL_COMPLETE " + json.dumps({key: value for key, value in report.items() if key != "samples"}))


if __name__ == "__main__":
    main()
