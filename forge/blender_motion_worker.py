"""Blender-only worker for Motion Studio. Invoke through motion_studio.py."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import random
import sys
import time

import bpy
from mathutils import Euler, Matrix, Quaternion, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from motion_studio import BONE_NAMES, MAX_VERTICES, REST_BONES, bone_mapping, parse_bvh, validate_settings


def select(objects):
    bpy.ops.object.select_all(action="DESELECT")
    for obj in objects:
        obj.hide_set(False)
        obj.select_set(True)
    if objects:
        bpy.context.view_layer.objects.active = objects[0]


def material(name, color, metallic=0.0, roughness=.45, emission=0.0):
    result = bpy.data.materials.new(name)
    result.diffuse_color = (*color, 1)
    result.use_nodes = True
    shader = result.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Metallic"].default_value = metallic
    shader.inputs["Roughness"].default_value = roughness
    if emission:
        shader.inputs["Emission Color"].default_value = (*color, 1)
        shader.inputs["Emission Strength"].default_value = emission
    return result


def apply_material(obj, mat):
    obj.data.materials.append(mat)
    return obj


def box(name, center, dimensions, mat, bevel=.025):
    bpy.ops.mesh.primitive_cube_add(size=1, location=center)
    obj = bpy.context.object
    obj.name = name
    obj.scale = dimensions
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    apply_material(obj, mat)
    if bevel:
        modifier = obj.modifiers.new("Machined corners", "BEVEL")
        modifier.width = bevel
        modifier.segments = 3
        bpy.ops.object.modifier_apply(modifier=modifier.name)
        normals = obj.modifiers.new("Panel normals", "WEIGHTED_NORMAL")
        bpy.ops.object.modifier_apply(modifier=normals.name)
    return obj


def sphere(name, center, radius, mat):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8, radius=radius, location=center)
    obj = bpy.context.object
    obj.name = name
    apply_material(obj, mat)
    for polygon in obj.data.polygons:
        polygon.use_smooth = True
    return obj


def cylinder(name, head, tail, radius, mat):
    head, tail = Vector(head), Vector(tail)
    bpy.ops.mesh.primitive_cylinder_add(vertices=16, radius=radius, depth=(tail - head).length,
                                       location=(head + tail) / 2)
    obj = bpy.context.object
    obj.name = name
    obj.rotation_mode = "QUATERNION"
    obj.rotation_quaternion = (tail - head).to_track_quat("Z", "Y")
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    apply_material(obj, mat)
    for polygon in obj.data.polygons:
        polygon.use_smooth = True
    return obj


def component_weights(obj, weights):
    vertices = list(range(len(obj.data.vertices)))
    for name, weight in weights.items():
        group = obj.vertex_groups.get(name) or obj.vertex_groups.new(name=name)
        group.add(vertices, weight, "REPLACE")
    return obj


def make_armature():
    data = bpy.data.armatures.new("MotionLab_Skeleton")
    rig = bpy.data.objects.new("MotionLab_Rig", data)
    bpy.context.collection.objects.link(rig)
    select([rig])
    bpy.ops.object.mode_set(mode="EDIT")
    for name, parent, head, tail in REST_BONES:
        bone = data.edit_bones.new(name)
        bone.head, bone.tail = head, tail
        bone.align_roll(Vector((0, -1, 0)))
        if parent:
            bone.parent = data.edit_bones[parent]
            bone.use_connect = (bone.head - bone.parent.tail).length < .0001
        bone.use_deform = True
    bpy.ops.object.mode_set(mode="OBJECT")
    rig.show_in_front = True
    data.display_type = "OCTAHEDRAL"
    for bone in rig.pose.bones:
        bone.rotation_mode = "QUATERNION"
    return rig


def attach_skin(obj, rig):
    modifier = obj.modifiers.new("Weighted skeletal deformation", "ARMATURE")
    modifier.object = rig
    modifier.use_deform_preserve_volume = True
    obj.parent = rig
    obj.matrix_parent_inverse = rig.matrix_world.inverted()


def procedural_robot(rig, palette):
    parts = []

    def part(obj, bone, blend=None):
        weights = {bone: 1.0} if blend is None else blend
        parts.append(component_weights(obj, weights))

    part(box("Pelvis armor", (0, 0, 1.02), (.36, .30, .17), palette["navy"], .035), "hips")
    part(box("Flexible torso", (0, 0, 1.26), (.32, .25, .25), palette["dark"], .05), "spine")
    part(box("Chest armor", (0, 0, 1.48), (.46, .30, .25), palette["shell"], .055), "chest")
    part(cylinder("Neck swivel", (0, 0, 1.59), (0, 0, 1.73), .065, palette["dark"]), "neck")
    part(box("Head shell", (0, 0, 1.84), (.40, .32, .32), palette["shell"], .065), "head")
    part(box("Face visor", (0, -.172, 1.86), (.33, .045, .16), palette["dark"], .035), "head")
    for x in (-.079, .079):
        part(box("Optical sensor", (x, -.199, 1.875), (.080, .014, .032), palette["cyan"], .010), "head")
    for x in (-.11, 0, .11):
        part(box("Chest status light", (x, -.158, 1.50), (.045, .018, .08), palette["cyan"], .01), "chest")
    part(box("Waist belt", (0, -.157, 1.04), (.31, .020, .055), palette["orange"], .012), "hips")
    for side, sign in (("L", 1), ("R", -1)):
        upper, fore, hand = (name + side for name in ("upper_arm.", "forearm.", "hand."))
        thigh, shin, foot = (name + side for name in ("thigh.", "shin.", "foot."))
        part(sphere("Shoulder " + side, (sign * .22, 0, 1.55), .105, palette["orange"]), upper)
        part(cylinder("Upper arm " + side, (sign * .28, 0, 1.55), (sign * .54, 0, 1.55), .075, palette["shell"]), upper)
        part(sphere("Elbow " + side, (sign * .58, 0, 1.55), .077, palette["dark"]), upper, {upper: .5, fore: .5})
        part(cylinder("Forearm " + side, (sign * .63, 0, 1.55), (sign * .88, 0, 1.55), .068, palette["navy"]), fore)
        part(box("Hand " + side, (sign * 1.00, 0, 1.55), (.18, .14, .14), palette["shell"], .030), hand)
        part(sphere("Hip joint " + side, (sign * .13, 0, .97), .09, palette["dark"]), thigh)
        part(cylinder("Thigh " + side, (sign * .13, 0, .91), (sign * .13, 0, .64), .093, palette["shell"]), thigh)
        part(sphere("Knee " + side, (sign * .13, 0, .58), .087, palette["orange"]), thigh, {thigh: .45, shin: .55})
        part(cylinder("Shin " + side, (sign * .13, 0, .51), (sign * .13, 0, .22), .075, palette["navy"]), shin)
        part(box("Foot " + side, (sign * .13, -.09, .09), (.18, .33, .17), palette["shell"], .035), foot)
    select(parts)
    bpy.ops.object.join()
    body = bpy.context.object
    body.name = "Original_Procedural_Robot_Skin"
    attach_skin(body, rig)
    return [body], {"method": "original_procedural_robot", "experimental": False,
                    "description": "Original mesh parts with explicit deform-bone vertex weights and blended joint connectors"}


def segment_distance(point, head, tail):
    direction = tail - head
    amount = max(0.0, min(1.0, (point - head).dot(direction) / direction.length_squared))
    return (point - head - amount * direction).length


def imported_character(path, rig, palette):
    before = set(bpy.data.objects)
    # The importer otherwise adds a viewport bone-shape mesh that is not part
    # of the GLB and must not be rebound as character geometry.
    bpy.ops.import_scene.gltf(filepath=str(path), import_pack_images=True, disable_bone_shape=True)
    imported = [obj for obj in bpy.data.objects if obj not in before]
    meshes = [obj for obj in imported if obj.type == "MESH"]
    if not meshes or sum(len(obj.data.vertices) for obj in meshes) > MAX_VERTICES:
        raise RuntimeError("Imported asset contains no mesh or exceeds the vertex limit")
    bpy.context.scene.frame_set(1)
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    bodies = []
    for index, original in enumerate(meshes):
        evaluated = original.evaluated_get(depsgraph)
        mesh = bpy.data.meshes.new_from_object(evaluated, preserve_all_data_layers=True, depsgraph=depsgraph)
        mesh.transform(original.matrix_world)
        obj = bpy.data.objects.new(f"Experimental_Skin_{index:02d}", mesh)
        bpy.context.collection.objects.link(obj)
        if not mesh.materials:
            apply_material(obj, palette["shell"])
        bodies.append(obj)
    for obj in imported:
        bpy.data.objects.remove(obj, do_unlink=True)
    points = [vertex.co.copy() for obj in bodies for vertex in obj.data.vertices]
    low = Vector(tuple(min(point[axis] for point in points) for axis in range(3)))
    high = Vector(tuple(max(point[axis] for point in points) for axis in range(3)))
    size = high - low
    if size.z < 1e-5 or size.y > size.z * 1.1 or size.x > size.z * 2:
        raise RuntimeError("Experimental humanoid rig expects an upright character in a T/A pose, Z-up after GLB import; this asset's bounds do not fit")
    scale = 1.98 / size.z
    origin = Vector(((low.x + high.x) / 2, (low.y + high.y) / 2, low.z))
    segments = {name: (Vector(head), Vector(tail)) for name, _, head, tail in REST_BONES}
    for obj in bodies:
        obj.vertex_groups.clear()
        groups = {name: obj.vertex_groups.new(name=name) for name in BONE_NAMES}
        for vertex in obj.data.vertices:
            vertex.co = (vertex.co - origin) * scale
            point = vertex.co
            side = "L" if point.x >= 0 else "R"
            if point.z < 1.02:
                candidates = ["hips", "thigh." + side, "shin." + side, "foot." + side]
            elif abs(point.x) > .28 and point.z < 1.78:
                candidates = ["chest", "upper_arm." + side, "forearm." + side, "hand." + side]
            else:
                candidates = ["hips", "spine", "chest", "neck", "head"]
            distances = sorted((segment_distance(point, *segments[name]), name) for name in candidates)[:2]
            strengths = [1 / max(distance, .025)**4 for distance, _ in distances]
            total = sum(strengths)
            for (_, name), strength in zip(distances, strengths):
                groups[name].add([vertex.index], strength / total, "REPLACE")
        obj.data.update()
        attach_skin(obj, rig)
    return bodies, {"method": "experimental_upright_humanoid_distance_weights", "experimental": True,
                    "source_bounds": {"minimum": list(low), "maximum": list(high)},
                    "normalization_scale": scale, "normalized_height_m": 1.98,
                    "limitations": ["Assumes an upright humanoid in a roughly T/A pose, facing -Y after import",
                                    "No semantic landmark detection or learned auto-rigging",
                                    "Original file is preserved; imported poses/rigs are snapshotted before rebinding",
                                    "Inspect shoulders, hands and hips; adjust bones and weights in scene.blend"]}


def world_delta(bone, rotation):
    basis = bone.bone.matrix_local.to_quaternion()
    bone.rotation_quaternion = basis.inverted() @ rotation @ basis


def linear_keys(rig):
    if rig.animation_data and rig.animation_data.action:
        for curve in rig.animation_data.action.fcurves:
            for point in curve.keyframe_points:
                point.interpolation = "LINEAR"


def synthetic_motion(rig, motion, frames, fps):
    identity = Quaternion((1, 0, 0, 0))
    for frame in range(1, frames + 1):
        time_s = (frame - 1) / fps
        progress = (frame - 1) / max(1, frames - 1)
        frequency = {"idle": .30, "walk": 1.0, "run": 1.65, "jump": .25}[motion]
        phase = 2 * math.pi * frequency * time_s
        root_lift = .015 * (1 - math.cos(phase * 2)) if motion == "walk" else 0
        if motion == "run":
            root_lift = .04 + .055 * abs(math.sin(phase))
        flight = max(0, math.sin(math.pi * max(0, min(1, (progress - .23) / .53)))) if motion == "jump" else 0
        crouch = .08 * math.exp(-((progress - .15) / .07)**2) + .07 * math.exp(-((progress - .84) / .06)**2)
        if motion == "jump":
            root_lift = .55 * flight - crouch
        for bone in rig.pose.bones:
            bone.rotation_quaternion = identity
            bone.location = (0, 0, 0)
        world_delta(rig.pose.bones["spine"], Quaternion((0, 0, 1), .025 * math.sin(phase)))
        world_delta(rig.pose.bones["chest"], Quaternion((1, 0, 0), .14 if motion == "run" else .015))
        world_delta(rig.pose.bones["head"], Quaternion((0, 0, 1), .055 * math.sin(phase * .5)))
        hips = rig.pose.bones["hips"]
        hips.location = hips.bone.matrix_local.to_3x3().inverted() @ Vector((0, 0, root_lift))
        for side, sign in (("L", 1), ("R", -1)):
            swing = math.sin(phase + (0 if sign == 1 else math.pi))
            stride = .78 if motion == "run" else .42 if motion == "walk" else .025
            thigh = stride * swing
            knee = max(0, -swing) * (1.05 if motion == "run" else .62) if motion in ("walk", "run") else .02
            arm_down = math.radians(72)
            arm_pitch = -swing * (.55 if motion == "run" else .28 if motion == "walk" else .025)
            if motion == "jump":
                thigh = -.30 * flight - crouch * 2
                knee = .60 * flight + crouch * 4
                arm_down -= .85 * flight
                arm_pitch = -.20 * flight
            world_delta(rig.pose.bones["thigh." + side], Quaternion((1, 0, 0), thigh))
            world_delta(rig.pose.bones["shin." + side], Quaternion((1, 0, 0), knee))
            world_delta(rig.pose.bones["foot." + side], Quaternion((1, 0, 0), -.3 * (thigh + knee)))
            world_delta(rig.pose.bones["upper_arm." + side],
                        Quaternion((1, 0, 0), arm_pitch) @ Quaternion((0, 1, 0), sign * arm_down))
            world_delta(rig.pose.bones["forearm." + side], Quaternion((0, 0, 1), -sign * (.45 if motion == "run" else .15)))
        for bone in rig.pose.bones:
            bone.keyframe_insert(data_path="rotation_quaternion", frame=frame, group=bone.name)
        hips.keyframe_insert(data_path="location", frame=frame, group="hips")
    rig.animation_data.action.name = "SYNTHETIC_" + motion.upper()
    linear_keys(rig)
    return {"kind": "synthetic_keyframed_motion", "clip": motion,
            "description": "Procedural joint trajectories; no captured performer or neural motion model",
            "limitations": ["The built-in gait is an animation demonstration, without foot-contact IK or character dynamics"]}


def bounded_bvh_armature(parsed, frames, fps):
    """Fallback using numerical BVH data; matches Blender's reversed Euler order."""
    conversion = Matrix.Rotation(math.pi / 2, 4, "X")
    rotation = conversion.to_quaternion()
    heads, nodes = {}, {node["name"]: node for node in parsed["nodes"]}
    data = bpy.data.armatures.new("BVH_Source_Data")
    source = bpy.data.objects.new("BVH_Source", data)
    bpy.context.collection.objects.link(source)
    select([source])
    bpy.ops.object.mode_set(mode="EDIT")
    for node in parsed["nodes"]:
        head = Vector(node["offset"])
        if node["parent"]:
            head += heads[node["parent"]]
        heads[node["name"]] = head
    for node in parsed["nodes"]:
        name = node["name"]
        children = [heads[item["name"]] for item in parsed["nodes"] if item["parent"] == name]
        if node["end_offset"] is not None:
            tail = heads[name] + Vector(node["end_offset"])
        elif children:
            tail = sum(children, Vector()) / len(children)
        else:
            tail = heads[name] + Vector((0, .1, 0))
        if (tail - heads[name]).length < .001:
            tail = heads[name] + Vector((0, .1, 0))
        bone = data.edit_bones.new(name)
        bone.head, bone.tail = conversion @ heads[name], conversion @ tail
        if node["parent"]:
            bone.parent = data.edit_bones[node["parent"]]
    bpy.ops.object.mode_set(mode="OBJECT")
    for frame in range(1, frames + 1):
        position = min((frame - 1) / fps / parsed["frame_time"], parsed["frame_count"] - 1)
        first, second = int(position), min(int(position) + 1, parsed["frame_count"] - 1)
        fraction = position - first
        for name, node in nodes.items():
            bone = source.pose.bones[name]
            bone.rotation_mode = "QUATERNION"
            samples = []
            for index in (first, second):
                values = dict(zip(node["channels"], parsed["frames"][index][node["channel_start"]:]))
                angles = [math.radians(values.get(axis + "rotation", 0)) for axis in "XYZ"]
                order = "".join(channel[0] for channel in node["channels"] if channel.endswith("rotation"))
                samples.append(Euler(angles, order[::-1] if order else "XYZ").to_quaternion())
            delta = rotation @ samples[0].slerp(samples[1], fraction) @ rotation.inverted()
            world_delta(bone, delta)
            bone.keyframe_insert(data_path="rotation_quaternion", frame=frame, group=name)
            if any(channel.endswith("position") for channel in node["channels"]):
                positions = []
                for index in (first, second):
                    values = dict(zip(node["channels"], parsed["frames"][index][node["channel_start"]:]))
                    positions.append(Vector([values.get(axis + "position", 0) for axis in "XYZ"]))
                translated = positions[0].lerp(positions[1], fraction) - Vector(node["offset"])
                bone.location = bone.bone.matrix_local.to_3x3().inverted() @ (conversion.to_3x3() @ translated)
                bone.keyframe_insert(data_path="location", frame=frame, group=name)
    linear_keys(source)
    return source


def retarget_motion(rig, path, mapping, frames, fps):
    scene = bpy.context.scene
    parsed = parse_bvh(path)
    mapping = bone_mapping(parsed["nodes"], mapping)
    try:
        bpy.ops.import_anim.bvh.get_rna_type()
        native = True
    except (AttributeError, RuntimeError):
        native = False
    if native:
        before = set(bpy.data.objects)
        bpy.ops.import_anim.bvh(filepath=str(path), target="ARMATURE", global_scale=1.0,
                               frame_start=1, use_fps_scale=True, update_scene_fps=False,
                               update_scene_duration=False, rotate_mode="QUATERNION",
                               axis_forward="-Z", axis_up="Y")
        sources = [obj for obj in bpy.data.objects if obj not in before and obj.type == "ARMATURE"]
        if len(sources) != 1:
            raise RuntimeError("BVH importer did not create exactly one source armature")
        source = sources[0]
        importer = "Blender io_anim_bvh"
    else:
        source = bounded_bvh_armature(parsed, frames, fps)
        importer = "bounded numerical BVH fallback"
    source.name = "BVH_Source_Reference"
    source.hide_render = True
    if source.animation_data and source.animation_data.action:
        source.animation_data.action.name = "SOURCE_BVH"
    points = [source.matrix_world @ point for bone in source.data.bones for point in (bone.head_local, bone.tail_local)]
    height = max(point.z for point in points) - min(point.z for point in points)
    if height < 1e-5:
        raise RuntimeError("BVH source has no upright height; only Y-up humanoid BVH is supported")
    target_height = max(max(head[2], tail[2]) for _, _, head, tail in REST_BONES) - min(min(head[2], tail[2]) for _, _, head, tail in REST_BONES)
    scale = target_height / height
    scene.frame_set(1)
    bpy.context.view_layer.update()
    origin = source.matrix_world @ source.pose.bones[mapping["hips"]].head
    source_orientation = source.matrix_world.to_quaternion()
    initial_ground_offset = 0.0
    residuals, ankle_trajectories = [], []
    for frame in range(1, frames + 1):
        scene.frame_set(frame)
        bpy.context.view_layer.update()
        for target_name, source_name in mapping.items():
            target, source_bone = rig.pose.bones[target_name], source.pose.bones[source_name]
            source_basis = source_bone.bone.matrix_local.to_quaternion()
            delta = source_orientation @ source_basis @ source_bone.rotation_quaternion @ source_basis.inverted() @ source_orientation.inverted()
            world_delta(target, delta)
            target.keyframe_insert(data_path="rotation_quaternion", frame=frame, group=target_name)
        displacement = ((source.matrix_world @ source.pose.bones[mapping["hips"]].head) - origin) * scale
        hips = rig.pose.bones["hips"]
        hips.location = hips.bone.matrix_local.to_3x3().inverted() @ displacement
        if frame == 1:
            bpy.context.view_layer.update()
            # BVH root offsets vary between exporters. Anchor the lowest initial
            # toe endpoint to the target's 8 cm contact reference, then preserve
            # all subsequent vertical displacement rather than flattening jumps.
            toe_height = min((rig.matrix_world @ rig.pose.bones["foot." + side].tail).z for side in ("L", "R"))
            initial_ground_offset = .08 - toe_height
        hips.location += hips.bone.matrix_local.to_3x3().inverted() @ Vector((0, 0, initial_ground_offset))
        hips.keyframe_insert(data_path="location", frame=frame, group="hips")
        bpy.context.view_layer.update()
        trace = {"frame": frame}
        for name in ("hips", "foot.L", "foot.R"):
            if name not in mapping:
                continue
            target_point = rig.matrix_world @ rig.pose.bones[name].head
            source_point = source.matrix_world @ source.pose.bones[mapping[name]].head
            expected = (source_point - origin) * scale + Vector((0, 0, 1 + initial_ground_offset))
            residuals.append((target_point - expected).length)
            trace[name] = {"target": [round(value, 7) for value in target_point],
                           "aligned_source": [round(value, 7) for value in expected]}
        ankle_trajectories.append(trace)
    rig.animation_data.action.name = "BVH_RETARGETED"
    linear_keys(rig)
    source.hide_set(True)
    scene.frame_end = frames
    return {"kind": "bvh_retargeted", "importer": importer, "mapping": mapping,
            "source_frames": parsed["frame_count"], "source_fps": round(1 / parsed["frame_time"], 6),
            "source_duration_seconds": parsed["duration_seconds"], "translation_scale": scale,
            "initial_ground_offset_m": initial_ground_offset,
            "source_alignment_max_joint_error_m": max(residuals, default=0),
            "joint_trajectory_comparison": ankle_trajectories,
            "unmapped_target_bones": sorted(set(BONE_NAMES) - set(mapping)),
            "unused_source_joints": sorted({node["name"] for node in parsed["nodes"]} - set(mapping.values())),
            "ignored_nonroot_translations": [node["name"] for node in parsed["nodes"] if node["parent"] is not None and any(c.endswith("position") for c in node["channels"])],
            "source_provenance": "Supplied BVH data; captured versus synthetic origin is not inferred",
            "limitations": ["Transfers mapped local rotations and scaled root displacement; no finger/facial/IK solver",
                            "Unmapped target bones retain rest pose; unsupported mapping names fail explicitly",
                            "Lowest initial toe is grounded once; later root-height motion is preserved",
                            "Short source clips hold their last frame; proportions can cause foot sliding",
                            "Source/target joint residuals include differences in skeleton proportions"]}


def setup_scene(config):
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    import _cycles
    denoising = bool(getattr(_cycles, "with_openimagedenoise", False))
    scene.cycles.samples = 16 if denoising else 24
    scene.cycles.use_denoising = denoising
    if denoising:
        scene.cycles.denoiser = "OPENIMAGEDENOISE"
        if hasattr(scene.cycles, "denoising_use_gpu"):
            scene.cycles.denoising_use_gpu = False
    scene.cycles.max_bounces = 4
    scene.cycles.diffuse_bounces = 2
    scene.cycles.glossy_bounces = 2
    scene.render.resolution_x, scene.render.resolution_y = config["width"], config["height"]
    scene.render.resolution_percentage = 100
    scene.render.fps = config["fps"]
    scene.frame_start, scene.frame_end = 1, config["frames"]
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.compression = 15
    scene.render.film_transparent = False
    scene.unit_settings.system = "METRIC"
    scene.world = bpy.data.worlds.new("Studio world")
    scene.world.use_nodes = True
    scene.world.node_tree.nodes["Background"].inputs["Color"].default_value = (.10, .14, .23, 1)
    scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value = .35
    return scene


def add_light(name, location, energy, size, color):
    data = bpy.data.lights.new(name, "AREA")
    data.energy, data.shape, data.size, data.color = energy, "DISK", size, color
    light = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(light)
    light.location = location
    light.rotation_euler = (Vector((.5, 0, 1)) - light.location).to_track_quat("-Z", "Y").to_euler()


def rigid_body(obj, kind, shape, mass=1.0):
    select([obj])
    bpy.ops.rigidbody.object_add(type=kind)
    body = obj.rigid_body
    body.collision_shape = shape
    body.mass = mass
    body.friction = .65
    body.restitution = .18
    body.use_margin = True
    body.collision_margin = .003


def simulate_physics(scene, floor, palette, frames, seed, job):
    rigid_body(floor, "PASSIVE", "BOX")
    actors, settings = [], []
    rng = random.Random(seed)
    for level in range(3):
        for column in range(2):
            center = (1.48 + column * .30, .02 + rng.uniform(-.015, .015), .15 + level * .285)
            obj = box(f"Bullet_Block_{level}_{column}", center, (.28, .28, .28), palette["cyan_solid"] if level % 2 else palette["navy"], .015)
            rigid_body(obj, "ACTIVE", "BOX", .25)
            actors.append(obj)
    ball = sphere("Bullet_Impact_Sphere", (1.70, -.025, 2.30), .17, palette["orange"])
    rigid_body(ball, "ACTIVE", "SPHERE", 2.0)
    actors.append(ball)
    world = scene.rigidbody_world
    world.substeps_per_frame = 10
    world.solver_iterations = 30
    world.point_cache.frame_start, world.point_cache.frame_end = 1, frames
    scene.gravity = (0, 0, -9.81)
    for obj in actors:
        settings.append({"name": obj.name, "mass_kg": obj.rigid_body.mass,
                         "collision_shape": obj.rigid_body.collision_shape, "initial_position": list(obj.location)})
    trajectories = {obj.name: [] for obj in actors}
    matrices = {obj.name: [] for obj in actors}
    for frame in range(1, frames + 1):
        scene.frame_set(frame)
        bpy.context.view_layer.update()
        depsgraph = bpy.context.evaluated_depsgraph_get()
        for obj in actors:
            matrix = obj.evaluated_get(depsgraph).matrix_world.copy()
            matrices[obj.name].append(matrix)
            position, rotation, _ = matrix.decompose()
            trajectories[obj.name].append({"frame": frame, "position": [round(v, 6) for v in position],
                                           "rotation_wxyz": [round(v, 6) for v in rotation]})
    drop = trajectories[ball.name][0]["position"][2] - trajectories[ball.name][-1]["position"][2]
    if drop < .3:
        raise RuntimeError("Bullet validation failed: the dynamic sphere did not fall")
    # Preserve simulation actors/settings for inspection; render portable baked
    # copies of actual evaluated transforms so the .blend does not need a cache.
    source_collection = bpy.data.collections.new("Physics_Simulation_Source")
    scene.collection.children.link(source_collection)
    for obj in actors:
        baked = bpy.data.objects.new(obj.name + "_Baked", obj.data)
        bpy.context.collection.objects.link(baked)
        baked.rotation_mode = "QUATERNION"
        for index, matrix in enumerate(matrices[obj.name], 1):
            baked.location, baked.rotation_quaternion, baked.scale = matrix.decompose()
            baked.keyframe_insert(data_path="location", frame=index)
            baked.keyframe_insert(data_path="rotation_quaternion", frame=index)
        linear_keys(baked)
        for collection in list(obj.users_collection):
            if collection != world.collection:
                collection.objects.unlink(obj)
        source_collection.objects.link(obj)
        obj.hide_render = True
        obj.hide_set(True)
    world.enabled = False
    report = {"backend": "Blender rigid-body world / Bullet", "status": "simulated_and_baked",
              "gravity_m_s2": [0, 0, -9.81], "substeps_per_frame": 10, "solver_iterations": 30,
              "dynamic_actors": len(actors), "frames": frames, "sphere_drop_m": round(drop, 6),
              "actors": settings, "trajectories": trajectories,
              "scope": "Actual prop collisions against other bodies and the passive floor; the character is kinematically animated"}
    (job / "physics_samples.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return {key: value for key, value in report.items() if key not in ("actors", "trajectories")}


def camera_hud(camera, text, x, y, size, mat):
    data = bpy.data.curves.new("HUD " + text[:20], "FONT")
    data.body, data.size = text, size
    data.align_x = "LEFT"
    obj = bpy.data.objects.new(data.name, data)
    bpy.context.collection.objects.link(obj)
    obj.parent = camera
    obj.location = (x, y, -4)
    obj.data.materials.append(mat)
    return obj


def camera_and_stage(scene, rig, config, palette):
    floor = box("Passive floor", (0, -1, -.09), (14, 14, .16), palette["floor"], .015)
    # Thin colored rails make the two demonstrations legible without pretending
    # that the character's skin is part of the Bullet collision simulation.
    box("Character lane", (0, -1, -.003), (.85, 5.5, .008), palette["lane"], .003)
    box("Physics lane", (1.65, .02, .001), (1.25, 1.05, .01), palette["lane"], .005)
    for index in range(11):
        box("Floor marking", (-.50, -3.5 + index * .5, .003), (.025, .16, .009), palette["cyan"], .002)
    add_light("Large soft key", (-3, -4, 6), 850, 5, (.72, .88, 1))
    add_light("Warm fill", (4, -1, 4), 650, 4, (1, .75, .50))
    add_light("Cyan rim", (0, 4, 5), 1000, 3, (.30, .85, 1))
    camera_data = bpy.data.cameras.new("MotionLab_Camera")
    camera = bpy.data.objects.new("MotionLab_Camera", camera_data)
    scene.collection.objects.link(camera)
    camera_data.type, camera_data.ortho_scale = "ORTHO", 4.6
    base_target = Vector((.65, 0, 1.12))
    base_location = base_target + Vector((3.6, -6.8, 2.35))
    camera.rotation_euler = (base_target - base_location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = camera
    scene.frame_set(1)
    bpy.context.view_layer.update()
    first = rig.matrix_world @ rig.pose.bones["hips"].head
    root_path = []
    for frame in range(1, config["frames"] + 1):
        scene.frame_set(frame)
        bpy.context.view_layer.update()
        root = rig.matrix_world @ rig.pose.bones["hips"].head
        shift = root - first
        camera.location = base_location + Vector((shift.x, shift.y, 0))
        camera.keyframe_insert(data_path="location", frame=frame)
        root_path.append([round(v, 6) for v in root])
    linear_keys(camera)
    half_height = camera_data.ortho_scale * config["height"] / config["width"] / 2
    x, top = -2.14, half_height - .27
    camera_hud(camera, "MOTION / LAB", x, top, .18, palette["text"])
    label = "BVH RETARGET / IMPORTED MOTION" if config["mode"] == "retarget" else "SYNTHETIC " + config["motion"].upper() + " / ORIGINAL PROCEDURAL RIG" if config["mode"] == "demo" else "EXPERIMENTAL HUMANOID RIG / SYNTHETIC " + config["motion"].upper()
    camera_hud(camera, label, x, top - .18, .069, palette["muted_text"])
    camera_hud(camera, "17 DEFORM BONES  /  WEIGHTED SKIN", x, -half_height + .26, .075, palette["text"])
    camera_hud(camera, "BULLET PROP COLLISIONS" if config["physics"] else "PHYSICS DISABLED", .32, -half_height + .26, .075, palette["orange_text"])
    camera_hud(camera, "BLENDER CPU RENDER  /  SILENT VIDEO", x, -half_height + .12, .063, palette["muted_text"])
    return floor, root_path


def export_character(job, rig, bodies, frames):
    select([rig, *bodies])
    bpy.context.scene.frame_start, bpy.context.scene.frame_end = 1, frames
    bpy.ops.export_scene.gltf(filepath=str(job / "character.glb"), export_format="GLB", use_selection=True,
                             export_skins=True, export_animations=True, export_animation_mode="SCENE",
                             export_anim_scene_split_object=False, export_anim_slide_to_zero=True,
                             export_nla_strips_merged_animation_name=rig.animation_data.action.name,
                             export_frame_range=True, export_force_sampling=True, export_apply=False,
                             export_cameras=False, export_lights=False, export_yup=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", type=Path, required=True)
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    path = parser.parse_args(argv).job.resolve()
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
        raise ValueError("Expected a bounded motion job JSON file")
    job = path.parent
    config = json.loads(path.read_text(encoding="utf-8"))
    expected_frames = validate_settings(config["mode"], config["motion"], config["duration"], config["fps"],
                                       config["width"], config["height"], config["seed"])
    if config.get("format") != "trellis-motion-job-v1" or config.get("frames") != expected_frames:
        raise ValueError("Unsupported motion job format or frame count")
    if type(config.get("repair_contacts", False)) is not bool:
        raise ValueError("repair_contacts must be a boolean")
    if config.get("repair_contacts", False) and config["mode"] != "retarget":
        raise ValueError("Contact repair is only supported after BVH retargeting")
    for key in ("input_glb", "bvh"):
        if key in config:
            asset = job / config[key]
            if asset.parent.resolve() != job or asset.is_symlink() or not asset.is_file():
                raise ValueError("Motion sources must be ordinary files copied into the job directory")
    if any((job / name).exists() for name in ("scene.blend", "character.glb", "worker_receipt.json")):
        raise RuntimeError("Worker refuses to overwrite existing job outputs")
    if bpy.app.version < (4, 3, 0):
        raise RuntimeError("Motion Studio requires Blender 4.3 or newer; validated with Blender 4.3.2")
    started = time.monotonic()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = setup_scene(config)
    palette = {
        "shell": material("Warm porcelain shell", (.70, .79, .85), .35, .30),
        "navy": material("Deep blue armor", (.035, .09, .15), .55, .28),
        "dark": material("Graphite joints", (.012, .022, .036), .6, .30),
        "cyan": material("Cyan indicators", (.025, .70, .88), .25, .25, 2.0),
        "cyan_solid": material("Teal collision blocks", (.025, .40, .49), .25, .35),
        "orange": material("Orange mechanisms", (.95, .24, .055), .35, .28),
        "floor": material("Midnight studio", (.025, .039, .065), .15, .50),
        "lane": material("Inset lanes", (.045, .075, .11), .25, .45),
        "text": material("HUD white", (.78, .89, 1), 0, 1, 1.5),
        "muted_text": material("HUD secondary", (.30, .52, .66), 0, 1, 1.5),
        "orange_text": material("HUD orange", (1, .35, .10), 0, 1, 1.5),
    }
    rig = make_armature()
    if "input_glb" in config:
        bodies, rig_report = imported_character(job / config["input_glb"], rig, palette)
    else:
        bodies, rig_report = procedural_robot(rig, palette)
    if config["mode"] == "retarget":
        motion_report = retarget_motion(rig, job / config["bvh"], config["mapping"], config["frames"], config["fps"])
    else:
        motion_report = synthetic_motion(rig, config["motion"], config["frames"], config["fps"])
    contact_report = {"enabled": False}
    if config.get("repair_contacts", False):
        from contact_repair import repair_action
        contact_report = {"enabled": True, **repair_action(rig, config["frames"], config["fps"])}
        motion_report["alignment_metric_stage"] = "before_contact_repair"
        (job / "contact_repair.json").write_text(json.dumps(contact_report, indent=2) + "\n", encoding="utf-8")
    floor, root_path = camera_and_stage(scene, rig, config, palette)
    physics_report = simulate_physics(scene, floor, palette, config["frames"], config["seed"], job) if config["physics"] else {"status": "disabled"}
    weights = [sum(group.weight for group in vertex.groups) for obj in bodies for vertex in obj.data.vertices]
    if not weights or min(weights) < .99 or max(weights) > 1.01:
        raise RuntimeError("Skin validation failed: every vertex must have normalized bone weights")
    (job / "bone_map.example.json").write_text(json.dumps(config.get("mapping") or {name: name for name in BONE_NAMES}, indent=2) + "\n", encoding="utf-8")
    scene.frame_set(1)
    export_character(job, rig, bodies, config["frames"])
    scene.render.filepath = "//frames/frame_"
    bpy.ops.file.pack_all()
    select([rig])
    scene.frame_set(1)
    bpy.ops.wm.save_as_mainfile(filepath=str(job / "scene.blend"), check_existing=False)
    if config["render"]:
        (job / "frames").mkdir()
        bpy.ops.render.render(animation=True)
    report = {"status": "completed", "blender_version": bpy.app.version_string,
              "renderer": "Cycles CPU", "samples_per_pixel": scene.cycles.samples,
              "denoising": scene.cycles.use_denoising, "rendered_frames": config["frames"] if config["render"] else 0,
              "rig": {**rig_report, "bone_names": list(BONE_NAMES), "deform_bones": len(rig.data.bones),
                      "weighted_vertices": len(weights), "weight_sum_range": [min(weights), max(weights)]},
              "motion": motion_report, "root_trajectory": root_path, "physics": physics_report,
              "contact_repair": contact_report,
              "camera": "Orthographic camera follows horizontal root displacement",
              "animation_keyframes": sum(len(curve.keyframe_points) for curve in rig.animation_data.action.fcurves),
              "elapsed_seconds": round(time.monotonic() - started, 2)}
    (job / "worker_receipt.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("MOTION_STUDIO_COMPLETE", json.dumps({"directory": str(job), "rig_bones": len(rig.data.bones), "frames": config["frames"]}))


if __name__ == "__main__":
    main()
