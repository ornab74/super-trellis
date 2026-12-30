"""Blender-only canonical action authoring. Invoke animation_library.py."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Quaternion, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from animation_library import CLIPS, clip_specs
from blender_motion_worker import make_armature, material, procedural_robot, select, world_delta, linear_keys
from motion_studio import BONE_NAMES, REST_BONES


def palette():
    return {"shell": material("Action porcelain", (.70, .79, .85), .35, .30),
            "navy": material("Action blue", (.035, .09, .15), .55, .28),
            "dark": material("Action graphite", (.012, .022, .036), .6, .30),
            "cyan": material("Action cyan", (.025, .70, .88), .25, .25, 1.5),
            "orange": material("Action orange", (.95, .24, .055), .35, .28)}


def canonical_input(path):
    bpy.ops.import_scene.gltf(filepath=str(path), import_pack_images=True, disable_bone_shape=True)
    rigs = [obj for obj in bpy.context.scene.objects if obj.type == "ARMATURE"]
    if len(rigs) != 1 or set(rigs[0].pose.bones.keys()) != set(BONE_NAMES):
        raise ValueError("Expected one exact Motion Studio canonical armature")
    rig = rigs[0]
    if rig.matrix_world.to_3x3().determinant() <= 0 or max(abs(value - 1) for value in rig.matrix_world.to_scale()) > 1e-4:
        raise ValueError("Canonical armature transforms must have positive unit scale")
    reference = make_armature()
    errors = {"max_rest_head_error_m": 0.0, "max_rest_axis_error_rad": 0.0}
    try:
        for name, parent, _head, _tail in REST_BONES:
            actual, expected = rig.data.bones[name], reference.data.bones[name]
            if (actual.parent.name if actual.parent else None) != parent:
                raise ValueError("Canonical bone parent differs: " + name)
            distance = (rig.matrix_world @ actual.head_local - reference.matrix_world @ expected.head_local).length
            actual_basis = rig.matrix_world.to_quaternion() @ actual.matrix_local.to_quaternion()
            expected_basis = reference.matrix_world.to_quaternion() @ expected.matrix_local.to_quaternion()
            angle = actual_basis.rotation_difference(expected_basis).angle
            angle = min(angle, abs(2 * math.pi - angle))
            errors["max_rest_head_error_m"] = max(errors["max_rest_head_error_m"], distance)
            errors["max_rest_axis_error_rad"] = max(errors["max_rest_axis_error_rad"], angle)
        if errors["max_rest_head_error_m"] > .005 or errors["max_rest_axis_error_rad"] > .01:
            raise ValueError("Rest proportions/axes differ from the canonical skeleton; re-rigging is not performed")
    finally:
        data = reference.data
        bpy.data.objects.remove(reference, do_unlink=True)
        bpy.data.armatures.remove(data)
    bodies = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"
              and any(mod.type == "ARMATURE" and mod.object == rig for mod in obj.modifiers)]
    if not bodies:
        raise ValueError("Canonical input has no skinned mesh")
    for obj in bodies:
        for vertex in obj.data.vertices:
            total = sum(group.weight for group in vertex.groups if obj.vertex_groups[group.group].name in BONE_NAMES)
            if not .99 <= total <= 1.01:
                raise ValueError("Input skin weights must be normalized for every vertex")
    for obj in bpy.context.scene.objects:
        obj.animation_data_clear()
    for action in list(bpy.data.actions):
        bpy.data.actions.remove(action)
    for bone in rig.pose.bones:
        bone.rotation_mode = "QUATERNION"
        bone.rotation_quaternion = (1, 0, 0, 0)
        bone.location = (0, 0, 0)
        bone.scale = (1, 1, 1)
    return rig, bodies, {"method": "preserved_canonical_skin_and_materials", **errors,
                         "note": "glTF does not preserve leaf bone display lengths; rest heads, axes and parents are checked"}


def pose(rig, name, phase, progress, seed):
    for bone in rig.pose.bones:
        bone.rotation_quaternion = (1, 0, 0, 0)
        bone.location = (0, 0, 0)
        bone.scale = (1, 1, 1)
    world_delta(rig.pose.bones["spine"], Quaternion((0, 0, 1), .022 * math.sin(phase)))
    world_delta(rig.pose.bones["chest"], Quaternion((1, 0, 0), .11 if name == "run" else .015))
    head_phase = (seed % 360) * math.pi / 180
    world_delta(rig.pose.bones["head"], Quaternion((0, 0, 1), .045 * math.sin(phase + head_phase)))
    lift = .008 * math.sin(phase) if name == "idle" else .016 * math.sin(phase * 2)
    if name == "run":
        lift = .028 * math.sin(phase * 2)
    crouch, flight_pose = 0.0, 0.0
    if name == "jump":
        # Pose only: no authored ballistic lift that would double the collider's jump.
        flight_pose = math.sin(math.pi * progress) ** 2
        crouch = .045 * math.sin(2 * math.pi * progress) ** 2
        lift = -crouch
    hips = rig.pose.bones["hips"]
    hips.location = hips.bone.matrix_local.to_3x3().inverted() @ Vector((0, 0, lift))
    for side, sign in (("L", 1), ("R", -1)):
        swing = math.sin(phase + (0 if sign == 1 else math.pi))
        stride = .65 if name == "run" else .36 if name == "walk" else .012
        thigh = stride * swing
        knee = (.48 if name == "run" else .24) * (1 - swing) if name in ("walk", "run") else .025
        arm_down = math.radians(76)
        arm_pitch = -swing * (.52 if name == "run" else .25 if name == "walk" else .025)
        elbow = (.40 if name == "run" else .16) + .06 * math.sin(phase + sign * .4)
        if name == "jump":
            thigh = -.28 * flight_pose - crouch * 1.5
            knee = .65 * flight_pose + crouch * 3
            arm_down -= .75 * flight_pose
            arm_pitch = -.20 * flight_pose
            elbow = .16 + .22 * flight_pose
        world_delta(rig.pose.bones["thigh." + side], Quaternion((1, 0, 0), thigh))
        world_delta(rig.pose.bones["shin." + side], Quaternion((1, 0, 0), knee))
        world_delta(rig.pose.bones["foot." + side], Quaternion((1, 0, 0), -.45 * thigh - .50 * knee))
        world_delta(rig.pose.bones["upper_arm." + side],
                    Quaternion((1, 0, 0), arm_pitch) @ Quaternion((0, 1, 0), sign * arm_down))
        world_delta(rig.pose.bones["forearm." + side], Quaternion((0, 0, 1), -sign * elbow))
    return {bone.name: {"rotation": bone.rotation_quaternion.copy(), "location": bone.location.copy()}
            for bone in rig.pose.bones}


def author_action(rig, name, spec, seed):
    intervals = spec["frame_end"] - 1
    samples = [pose(rig, name, 2 * math.pi * index / intervals, index / intervals, seed)
               for index in range(intervals + 1)]
    if spec["loop"]:
        # Match endpoint poses and the adjacent LINEAR key intervals. This is a
        # sampled velocity seam adjustment, not a continuous-acceleration claim.
        for bone in BONE_NAMES:
            first, next_value = samples[0][bone], samples[1][bone]
            samples[-1][bone] = {key: value.copy() for key, value in first.items()}
            samples[-2][bone]["rotation"] = (first["rotation"] @ next_value["rotation"].inverted()
                                             @ first["rotation"]).normalized()
            samples[-2][bone]["location"] = 2 * first["location"] - next_value["location"]
    action = bpy.data.actions.new(name)
    action.use_fake_user = True
    rig.animation_data_create()
    rig.animation_data.action = action
    for frame, sample in enumerate(samples, 1):
        for bone in rig.pose.bones:
            bone.rotation_quaternion = sample[bone.name]["rotation"]
            bone.location = sample[bone.name]["location"]
            bone.keyframe_insert(data_path="rotation_quaternion", frame=frame, group=bone.name)
        rig.pose.bones["hips"].keyframe_insert(data_path="location", frame=frame, group="hips")
    action.use_frame_range = True
    action.frame_start, action.frame_end = 1, spec["frame_end"]
    action["trellis_loop"] = spec["loop"]
    action["trellis_provenance"] = "authored_procedural_in_place"
    linear_keys(rig)
    return action


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    path = args.job.resolve()
    if not path.is_file() or path.stat().st_size > 65536:
        raise ValueError("Expected a bounded action job JSON file")
    config = json.loads(path.read_text())
    specs = clip_specs(config["fps"])
    if config.get("format") != "trellis-action-job-v1" or config.get("clips") != specs:
        raise ValueError("Action job specification does not match its frame ranges")
    if bpy.app.version < (4, 3, 0):
        raise RuntimeError("Action libraries require Blender 4.3 or newer")
    job = path.parent
    if any((job / name).exists() for name in ("character.glb", "actions.blend", "worker_receipt.json")):
        raise ValueError("Action worker refuses to overwrite existing output")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps, scene.render.fps_base = config["fps"], 1.0
    if "input_glb" in config:
        source = job / config["input_glb"]
        if source.parent != job or source.is_symlink() or not source.is_file():
            raise ValueError("Expected a copied source GLB in this job")
        rig, bodies, rig_report = canonical_input(source)
    else:
        rig = make_armature()
        bodies, rig_report = procedural_robot(rig, palette())
    actions = [author_action(rig, name, specs[name], config["seed"]) for name in CLIPS]
    rig.animation_data.action = actions[0]
    scene.frame_start, scene.frame_end = 1, max(spec["frame_end"] for spec in specs.values())
    scene.frame_set(1)
    select([rig, *bodies])
    bpy.ops.export_scene.gltf(filepath=str(job / "character.glb"), export_format="GLB", use_selection=True,
                             export_skins=True, export_animations=True, export_animation_mode="ACTIONS",
                             export_anim_single_armature=True, export_anim_slide_to_zero=True,
                             export_frame_range=False, export_force_sampling=True,
                             export_optimize_animation_size=False, export_apply=False,
                             export_cameras=False, export_lights=False, export_yup=True, export_extras=True)
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=str(job / "actions.blend"), check_existing=False)
    receipt = {"status": "completed", "blender_version": bpy.app.version_string, "rig": rig_report,
               "bone_names": list(BONE_NAMES), "mesh_objects": len(bodies),
               "vertices": sum(len(obj.data.vertices) for obj in bodies),
               "actions": {action.name: {"frame_range": list(action.frame_range),
                           "keyframes": sum(len(curve.keyframe_points) for curve in action.fcurves)} for action in actions},
               "source_preserved": True, "ballistic_translation_authored": False}
    (job / "worker_receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print("ACTION_LIBRARY_COMPLETE " + json.dumps(receipt))


if __name__ == "__main__":
    main()
