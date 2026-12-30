"""Blender-only CPU deformation worker; invoke through rig_audit.py."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import math
from pathlib import Path
import re
import sys
import time

import bpy
from mathutils import Matrix, Quaternion, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rig_audit import (MAX_BONES, MAX_DETAILS, MAX_TARGETS, MAX_TRIANGLES, MAX_VERTICES,
                       Thresholds, deformation_metrics, rest_geometry, sha256,
                       validate_thresholds, weight_statistics, write_json)


ROLE_ALIASES = {
    "spine": ("spine",), "chest": ("chest", "spine1", "spine2", "upperchest"),
    "forearm.L": ("forearml", "leftforearm", "leftlowerarm", "lowerarml"),
    "forearm.R": ("forearmr", "rightforearm", "rightlowerarm", "lowerarmr"),
    "shin.L": ("shinl", "leftleg", "leftlowerleg", "lowerlegl", "calfl"),
    "shin.R": ("shinr", "rightleg", "rightlowerleg", "lowerlegr", "calfr"),
    "upper_arm.L": ("upperarml", "leftarm", "leftupperarm"),
    "upper_arm.R": ("upperarmr", "rightarm", "rightupperarm"),
    "thigh.L": ("thighl", "leftupleg", "leftupperleg", "upperlegl"),
    "thigh.R": ("thighr", "rightupleg", "rightupperleg", "upperlegr"),
}


def canonical(name):
    value = name.lower().split(":")[-1].split("|")[-1]
    if value.startswith("mixamorig"):
        value = value[len("mixamorig"):]
    return re.sub(r"[^a-z0-9]", "", value)


def reset_pose(rigs):
    for rig in rigs:
        for bone in rig.pose.bones:
            bone.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()


def extract(obj):
    graph = bpy.context.evaluated_depsgraph_get()
    evaluated = obj.evaluated_get(graph)
    mesh = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=graph)
    try:
        mesh.calc_loop_triangles()
        if len(mesh.vertices) > MAX_VERTICES or len(mesh.loop_triangles) > MAX_TRIANGLES:
            raise ValueError("Evaluated geometry exceeds the audit bounds")
        matrix = evaluated.matrix_world
        positions = [tuple(matrix @ vertex.co) for vertex in mesh.vertices]
        triangles = [tuple(int(index) for index in triangle.vertices) for triangle in mesh.loop_triangles]
        return positions, triangles
    finally:
        evaluated.to_mesh_clear()


def imported_weights(obj, rig, thresholds):
    names = [bone.name for bone in rig.data.bones]
    by_name = {name: index for index, name in enumerate(names)}
    groups = {group.index: by_name[group.name] for group in obj.vertex_groups if group.name in by_name}
    joints, weights, regions = [], [], []
    for vertex in obj.data.vertices:
        valid = [(groups[group.group], group.weight) for group in vertex.groups if group.group in groups]
        joints.append([joint for joint, _ in valid])
        weights.append([weight for _, weight in valid])
        positive = [(weight, joint) for joint, weight in valid if weight > 0.]
        regions.append(names[max(positive)[1]] if positive else "unweighted")
    return weight_statistics(joints, weights, len(names), thresholds, labels=names), regions


def select_targets(rigs, objects, config):
    weighted = {rig.name: set() for rig in rigs}
    for obj, rig in objects:
        groups = {group.index: group.name for group in obj.vertex_groups if group.name in rig.data.bones}
        for vertex in obj.data.vertices:
            weighted[rig.name].update(groups[group.group] for group in vertex.groups
                                      if group.group in groups and group.weight > 0.)
    targets, missing, ambiguous = [], [], []
    recognized, generic = [], []
    for rig in rigs:
        matched = set()
        for role, aliases in ROLE_ALIASES.items():
            matches = [bone.name for bone in rig.data.bones if canonical(bone.name) in aliases]
            if len(matches) == 1:
                name = matches[0]
                recognized.append({"rig": rig.name, "bone": name, "role": role, "selection": "name_alias"})
                matched.add(name)
            elif len(matches) > 1:
                ambiguous.append({"rig": rig.name, "role": role, "matches": matches})
            else:
                missing.append({"rig": rig.name, "role": role})
        generic.extend({"rig": rig.name, "bone": bone.name, "role": None, "selection": "generic_weighted_bone"}
                       for bone in sorted(rig.data.bones, key=lambda value: value.name)
                       if bone.name in weighted[rig.name] and bone.name not in matched)
    if config["bones"]:
        for name in config["bones"]:
            matches = [(rig.name, bone.name) for rig in rigs for bone in rig.data.bones if bone.name == name]
            if len(matches) != 1:
                raise ValueError("Explicit bone must match exactly one imported bone: " + name)
            targets.append({"rig": matches[0][0], "bone": name, "role": None, "selection": "explicit"})
    else:
        targets = (recognized + generic)[:config["max_targets"]]
    if not targets:
        raise ValueError("No weighted bone is available for the pose battery")
    selected = {(target["rig"], target["bone"]) for target in targets}
    required = {(target["rig"], target["bone"]) for target in recognized}
    complete = (not config["bones"] and not missing and not ambiguous
                and len(required) == len(ROLE_ALIASES) * len(rigs) and required.issubset(selected))
    unsampled = [{"rig": rig.name, "bone": bone.name} for rig in rigs for bone in rig.data.bones
                 if bone.name in weighted[rig.name] and (rig.name, bone.name) not in selected]
    return targets, {"status": "named_major_humanoid" if complete else "limited",
                     "reason": "All named major trunk/limb roles sampled" if complete else
                               "Missing/ambiguous names, custom/generic targets, or target cap limits anatomical coverage",
                     "targets": targets, "missing_roles": missing, "ambiguous_roles": ambiguous,
                     "unsampled_weighted_bones": unsampled,
                     "anatomical_limits_verified": False,
                     "scope": "Six local-axis numerical poses per selected bone; not every bone, combination or animation"}


def pose_plan(targets, config):
    result = [{"frame": 1, "name": "rest", "rig": None, "bone": None, "axis": None, "degrees": 0.}]
    for target in targets:
        for axis, magnitude, kind in (("X", config["bend_degrees"], "bend"),
                                      ("Z", config["bend_degrees"], "bend"),
                                      ("Y", config["twist_degrees"], "twist")):
            for sign in (-1., 1.):
                result.append({"frame": len(result) + 1,
                               "name": f"{target['bone']} {kind} {axis} {sign * magnitude:+g}deg",
                               **target, "axis": axis, "degrees": sign * magnitude})
    return result


def emission_material(name, color):
    value = bpy.data.materials.new(name)
    value.use_nodes = True
    nodes = value.node_tree.nodes
    nodes.clear()
    output, emission = nodes.new("ShaderNodeOutputMaterial"), nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value = (*color, 1.)
    emission.inputs["Strength"].default_value = 1.
    value.node_tree.links.new(emission.outputs[0], output.inputs["Surface"])
    return value


def overlay_material():
    value = bpy.data.materials.new("Measured deformation colors")
    value.use_nodes = True
    nodes = value.node_tree.nodes
    shader = nodes.get("Principled BSDF")
    shader.inputs["Roughness"].default_value = .65
    attribute = nodes.new("ShaderNodeVertexColor")
    attribute.layer_name = "AuditColors"
    value.node_tree.links.new(attribute.outputs["Color"], shader.inputs["Base Color"])
    value.node_tree.links.new(attribute.outputs["Color"], shader.inputs["Emission Color"])
    shader.inputs["Emission Strength"].default_value = .12
    return value


def text_object(body, position, size, material):
    data = bpy.data.curves.new("Audit label", "FONT")
    data.body, data.size = body, size
    obj = bpy.data.objects.new("Audit label", data)
    bpy.context.collection.objects.link(obj)
    obj.location = position
    obj.rotation_euler = (math.pi / 2, 0., 0.)
    obj.data.materials.append(material)
    return obj


def render_sheet(job, panels, rest, config):
    """Render actual evaluated mesh snapshots, not a fabricated heat-map image."""
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 16
    scene.cycles.use_denoising = False
    scene.render.threads_mode = "FIXED"
    scene.render.threads = config["threads"]
    scene.render.resolution_x, scene.render.resolution_y = 1440, 1080
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.film_transparent = False
    scene.world.use_nodes = True
    scene.world.node_tree.nodes["Background"].inputs["Color"].default_value = (.045, .055, .080, 1.)
    scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value = .6
    scene.view_settings.view_transform = "Standard"
    material = overlay_material()
    white = emission_material("Labels white", (.83, .89, .96))
    muted = emission_material("Labels muted", (.53, .64, .77))
    blue = (.12, .44, .66, 1.)
    amber, red, pink = (1., .38, .035, 1.), (.95, .025, .055, 1.), (.85, .06, .72, 1.)
    # The fixed view transform is rigid and affects only the visualization.
    view = Matrix.Rotation(math.radians(-16), 3, "Z") @ Matrix.Rotation(math.radians(8), 3, "X")
    all_points = [view @ Vector(point) for panel in panels for data in panel["objects"].values() for point in data["positions"]]
    minimum = Vector(tuple(min(point[axis] for point in all_points) for axis in range(3)))
    maximum = Vector(tuple(max(point[axis] for point in all_points) for axis in range(3)))
    center = (minimum + maximum) / 2
    extent = max(maximum.x - minimum.x, maximum.z - minimum.z, .001)
    scale = 2.1 / extent
    for index, panel in enumerate(panels):
        column, row = index % 2, index // 2
        anchor = Vector((-1.7 + 3.4 * column, 0., .95 - 2.65 * row))
        for name, data in panel["objects"].items():
            mesh = bpy.data.meshes.new("Evaluated audit snapshot")
            coordinates = [view @ Vector(point) for point in data["positions"]]
            coordinates = [tuple((point - center) * scale + anchor) for point in coordinates]
            mesh.from_pydata(coordinates, [], rest[name]["triangles"])
            mesh.update()
            obj = bpy.data.objects.new(f"frame_{panel['frame']}_{name}", mesh)
            bpy.context.collection.objects.link(obj)
            obj.data.materials.append(material)
            colors = mesh.color_attributes.new(name="AuditColors", type="FLOAT_COLOR", domain="POINT")
            for vertex, flag in enumerate(data["flags"]):
                colors.data[vertex].color = pink if flag & 4 else red if flag & 2 else amber if flag & 1 else blue
        label = f"FRAME {panel['frame']} | {panel['name']}"
        text_object(label[:60], (anchor.x - 1.45, -1.6, anchor.z + 1.28), .105, white)
        text_object(f"edge outliers {panel['edge_outliers']} | collapsed triangles {panel['collapsed_triangles']}",
                    (anchor.x - 1.45, -1.6, anchor.z - 1.21), .09, muted)
    text_object("RIG DEFORMATION AUDIT  /  ACTUAL CPU BLENDER GEOMETRY", (-3.15, -1.7, 2.62), .125, white)
    text_object("Blue: within thresholds   Amber: edge ratio   Red: area collapse   Magenta: imported weight defect",
                (-3.15, -1.7, -3.15), .085, white)
    text_object("Local-axis stress samples; no anatomical, self-intersection or volume-inversion certification",
                (-3.15, -1.7, -3.34), .085, muted)
    light_data = bpy.data.lights.new("Audit area", "AREA")
    light_data.energy, light_data.shape, light_data.size = 900., "DISK", 7.
    light = bpy.data.objects.new("Audit area", light_data)
    bpy.context.collection.objects.link(light)
    light.location = (-2., -4.5, 6.)
    light.rotation_euler = (-light.location).to_track_quat("-Z", "Y").to_euler()
    camera_data = bpy.data.cameras.new("Audit camera")
    camera = bpy.data.objects.new("Audit camera", camera_data)
    bpy.context.collection.objects.link(camera)
    camera.location = (0., -12., -.3)
    target = Vector((0., 0., -.3))
    camera.rotation_euler = (target - camera.location).to_track_quat("-Z", "Y").to_euler()
    camera_data.type, camera_data.ortho_scale = "ORTHO", 8.6
    scene.camera = camera
    scene.render.filepath = str(job / "contact_sheet.png")
    bpy.ops.wm.save_as_mainfile(filepath=str(job / "audit_scene.blend"))
    bpy.ops.render.render(write_still=True)
    return {"status": "completed", "engine": "CYCLES", "device": "CPU", "samples": 16,
            "width": 1440, "height": 1080, "file": "contact_sheet.png",
            "panels": [{key: panel[key] for key in ("frame", "name", "edge_outliers", "collapsed_triangles")} for panel in panels],
            "colors": {"blue": "within thresholds", "amber": "edge ratio exceeded", "red": "area ratio below threshold",
                       "magenta": "imported weight defect; raw source defects are separately reported"}}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", required=True, type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    config_path = args.job.resolve()
    if not config_path.is_file() or config_path.stat().st_size > 65536:
        raise ValueError("Expected a bounded audit job JSON")
    config = json.loads(config_path.read_text())
    if config.get("schema") != "super-trellis-rig-audit-job-v1" or not 1 <= config.get("max_targets", 0) <= MAX_TARGETS:
        raise ValueError("Unsupported audit job configuration")
    if bpy.app.version < (4, 3, 0):
        raise RuntimeError("This audit requires Blender 4.3 or newer")
    job, started = config_path.parent, time.monotonic()
    if sha256(job / "source.glb") != config["source_sha256"]:
        raise ValueError("Input copy does not match its recorded hash")
    thresholds = validate_thresholds(config["thresholds"])
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    bpy.ops.import_scene.gltf(filepath=str(job / "audit_input.glb"), disable_bone_shape=True,
                              guess_original_bind_pose=True, bone_heuristic="BLENDER")
    rigs = sorted([obj for obj in bpy.context.scene.objects if obj.type == "ARMATURE"], key=lambda obj: obj.name)
    if not rigs or len(rigs) > 8 or sum(len(rig.data.bones) for rig in rigs) > MAX_BONES * 8:
        raise ValueError("Missing or excessive imported armatures")
    objects, excluded = [], []
    for obj in sorted(bpy.context.scene.objects, key=lambda value: value.name):
        obj.animation_data_clear()
        if obj.type == "MESH":
            if obj.data.shape_keys:
                obj.data.shape_keys.animation_data_clear()
                for key in obj.data.shape_keys.key_blocks[1:]:
                    key.value = 0.
            modifiers = [modifier for modifier in obj.modifiers if modifier.type == "ARMATURE" and modifier.object in rigs]
            if len(modifiers) == 1:
                objects.append((obj, modifiers[0].object))
            elif modifiers:
                raise ValueError("Multiple armature modifiers on one mesh are unsupported")
            else:
                excluded.append({"object": obj.name, "reason": "No imported armature modifier"})
    if not objects or sum(len(obj.data.vertices) for obj, _ in objects) > MAX_VERTICES:
        raise ValueError("Missing skinned geometry or too many imported vertices")
    for rig in rigs:
        rig.data.pose_position = "POSE"
    reset_pose(rigs)
    rest, region_map, imported, invalid_flags, triangle_count = {}, {}, [], {}, 0
    for obj, rig in objects:
        positions, triangles = extract(obj)
        triangle_count += len(triangles)
        if triangle_count > MAX_TRIANGLES:
            raise ValueError("Total evaluated triangle count exceeds the audit bound")
        rest[obj.name] = rest_geometry(positions, triangles)
        weight_report, region_map[obj.name] = imported_weights(obj, rig, thresholds)
        if len(region_map[obj.name]) != len(positions):
            raise ValueError("Imported modifier changed vertex count; exact index correspondence is unavailable")
        imported.append({"object": obj.name, "rig": rig.name, **weight_report})
        # Every bad imported weight vertex is colored, not only the bounded detail list.
        names = {group.index for group in obj.vertex_groups if group.name in rig.data.bones}
        flags = []
        for vertex in obj.data.vertices:
            values = [group.weight for group in vertex.groups if group.group in names]
            positive = [weight for weight in values if weight > 0.]
            flags.append(4 if not positive or any(not math.isfinite(weight) or weight < 0. for weight in values)
                         or abs(sum(values) - 1.) > thresholds.weight_sum_tolerance
                         or len(positive) > thresholds.max_influences else 0)
        invalid_flags[obj.name] = flags
    targets, coverage = select_targets(rigs, objects, config)
    plans = pose_plan(targets, config)
    reports, ranked, rest_panel = [], [], None
    worst_by_region = {}
    for plan in plans:
        bpy.context.scene.frame_set(plan["frame"])
        reset_pose(rigs)
        actual = None
        if plan["bone"] is not None:
            rig = bpy.data.objects[plan["rig"]]
            bone = rig.pose.bones[plan["bone"]]
            bone.rotation_mode = "QUATERNION"
            bone.rotation_quaternion = Quaternion({"X": (1., 0., 0.), "Y": (0., 1., 0.), "Z": (0., 0., 1.)}[plan["axis"]],
                                                  math.radians(plan["degrees"]))
            bpy.context.view_layer.update()
            actual = {"rotation_quaternion_wxyz": list(bone.rotation_quaternion),
                      "head_world_m": list(rig.matrix_world @ bone.head),
                      "tail_world_m": list(rig.matrix_world @ bone.tail)}
        measured, snapshots = [], {}
        edge_bad, collapsed, review, severity = 0, 0, False, 0.
        for obj, rig in objects:
            positions, triangles = extract(obj)
            if triangles != rest[obj.name]["triangles"]:
                raise ValueError("Pose changes triangle connectivity; ratio comparison is not valid")
            values, flags = deformation_metrics(rest[obj.name], positions, thresholds, region_map[obj.name])
            edge_bad += values["overstretched_edges"] + values["compressed_edges"]
            collapsed += values["collapsed_triangles"]
            review |= values["review_required"]
            severity = max(severity, values["edge_outlier_fraction"], values["area_collapse_fraction"])
            measured.append({"object": obj.name, "rig": rig.name, **values})
            snapshots[obj.name] = {"positions": positions,
                                   "flags": [flag | invalid_flags[obj.name][i] for i, flag in enumerate(flags)]}
            for region in values["offending_regions"]:
                key = (obj.name, region["region"])
                total = region["edge_outliers"] + region["collapsed_triangles"]
                if key not in worst_by_region or total > worst_by_region[key]["element_outliers"]:
                    worst_by_region[key] = {"object": obj.name, "region": region["region"],
                                            "frame": plan["frame"], "pose": plan["name"],
                                            "element_outliers": total, **region}
        reports.append({**plan, "actual_bone_pose": actual, "meshes": measured, "review_required": review})
        panel = {"frame": plan["frame"], "name": plan["name"], "objects": snapshots,
                 "edge_outliers": edge_bad, "collapsed_triangles": collapsed}
        if plan["frame"] == 1:
            rest_panel = panel
        else:
            ranked.append((severity, edge_bad + collapsed, -plan["frame"], panel))
            ranked.sort(key=lambda value: value[:3], reverse=True)
            del ranked[3:]
        print(f"AUDIT_POSE {plan['frame']}/{len(plans)} {plan['name']} edges={edge_bad} areas={collapsed}", flush=True)
    inactive = [target for target in targets if not any(
        frame.get("rig") == target["rig"] and frame.get("bone") == target["bone"] and
        any(mesh["moved_vertices"] for mesh in frame["meshes"]) for frame in reports)]
    coverage["targets_without_measured_vertex_motion"] = inactive
    if inactive:
        coverage["status"] = "limited"
        coverage["reason"] += "; some target rotations did not measurably affect bound geometry"
    write_json(job / "pose_samples.json", {"source_sha256": config["source_sha256"],
                                          "scope": "Actual independently sampled audit frames, not frames from source animation",
                                          "thresholds": asdict(thresholds), "frames": reports})
    geometry_issues = [{"object": name,
                        "degenerate_edges": sum(length <= data["length_epsilon_m"] for length in data["lengths"]),
                        "degenerate_triangles": sum(area <= epsilon for area, epsilon in zip(data["areas"], data["area_tolerances"])),
                        "length_epsilon_m": data["length_epsilon_m"],
                        "rule": "Degenerate or numerically unreliable: edge <= epsilon, or area <= max(epsilon^2,epsilon*longest_edge/2); epsilon=max(1e-12,bbox_diagonal*1e-7)"}
                       for name, data in rest.items()]
    categories = {"imported_weight_thresholds": any(any(value["counts"].values()) for value in imported),
                  "degenerate_rest_geometry": any(item["degenerate_edges"] or item["degenerate_triangles"] for item in geometry_issues),
                  "posed_surface_thresholds": any(mesh["edge_outlier_fraction"] > thresholds.max_outlier_fraction
                                                   or mesh["area_collapse_fraction"] > thresholds.max_outlier_fraction
                                                   for report in reports for mesh in report["meshes"])}
    review = any(categories.values())
    render = {"status": "not_run", "reason": "--no-render selected"}
    if config["render"]:
        render = render_sheet(job, [rest_panel, *[item[3] for item in ranked]], rest, config)
    output = {"status": "completed", "source_sha256": config["source_sha256"],
              "blender_version": bpy.app.version_string, "elapsed_seconds": round(time.monotonic() - started, 3),
              "coverage": coverage, "review_required": review,
              "finding_categories": categories,
              "vertex_index_scope": "Imported Blender mesh vertex indices; source accessor indices are separately reported",
              "importer_policy": {"guess_original_bind_pose": True, "bone_heuristic": "BLENDER", "disable_bone_shape": True},
              "baseline": "Imported armature rest pose, identity pose deltas, zero morph weights; no source animation",
              "sampling": {"poses": len(plans), "frame_indices": [plan["frame"] for plan in plans],
                           "bend_degrees": config["bend_degrees"], "twist_degrees": config["twist_degrees"],
                           "axis_convention": "Bone-local X/Z bends and Y twist; signs are sampled independently",
                           "pose_data": "pose_samples.json"},
              "imported_weights": imported, "excluded_objects": excluded,
              "rest_geometry": geometry_issues,
              "offending_regions": sorted(worst_by_region.values(), key=lambda item: (-item["element_outliers"], item["object"], item["region"]))[:MAX_DETAILS],
              "render": render}
    write_json(job / "pose_report.json", output)
    print("RIG_AUDIT_COMPLETE " + json.dumps({"poses": len(plans), "review_required": review}), flush=True)


if __name__ == "__main__":
    main()
