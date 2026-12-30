"""Bounded kinematic foot-contact repair; no dynamics or learned contact model.

Geometry and contact inference use the standard library. ``repair_action``
imports Blender only when called. The evaluation contact set is inferred once
from the original action and remains unchanged when measuring the result.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import math
import statistics


@dataclass(frozen=True)
class RepairSettings:
    reference_height_m: float = .08
    height_tolerance_m: float = .065
    max_horizontal_speed_m_s: float = .45
    max_vertical_speed_m_s: float = .40
    min_stance_frames: int = 3
    ramp_frames: int = 2
    max_foot_correction_m: float = .30
    max_pelvis_correction_m: float = .12
    max_pelvis_step_m: float = .025
    max_joint_correction_degrees: float = 45.0
    residual_tolerance_m: float = .005

    def validate(self):
        for name, value in asdict(self).items():
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"Contact setting {name} must be finite")
        if not -.5 <= self.reference_height_m <= 1:
            raise ValueError("Contact reference height is outside the supported range")
        for name in ("height_tolerance_m", "max_horizontal_speed_m_s", "max_vertical_speed_m_s",
                     "max_foot_correction_m", "max_pelvis_correction_m", "max_pelvis_step_m"):
            if not 0 <= getattr(self, name) <= 1:
                raise ValueError(f"Contact setting {name} must be between zero and one")
        if type(self.min_stance_frames) is not int or not 2 <= self.min_stance_frames <= 30:
            raise ValueError("Minimum stance length must be 2–30 frames")
        if type(self.ramp_frames) is not int or not 0 <= self.ramp_frames <= 10:
            raise ValueError("Contact ramp must be 0–10 frames")
        if not 0 <= self.max_joint_correction_degrees <= 90 or not 0 < self.residual_tolerance_m <= .1:
            raise ValueError("Joint or residual tolerance is outside the supported range")
        return self


def add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def mul(a, amount):
    return tuple(x * amount for x in a)


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def length(a):
    return math.sqrt(dot(a, a))


def clamp_length(a, maximum):
    norm = length(a)
    return mul(a, maximum / norm) if norm > maximum and norm else tuple(a)


def _point(value):
    result = tuple(float(x) for x in value)
    if len(result) != 3 or any(not math.isfinite(x) or abs(x) > 1e5 for x in result):
        raise ValueError("Contact points must contain three bounded finite coordinates")
    return result


def infer_contacts(foot_tracks, fps, settings=None):
    """Infer conservative stance intervals from unrepaired world-space toes.

    ``foot_tracks`` maps L/R to one point per frame, starting at frame 1.
    This is a height/speed heuristic, not a probability or ground truth label.
    Every omitted frame has an explicit reason, including short uncertain runs.
    """
    settings = (settings or RepairSettings()).validate()
    if not isinstance(fps, (int, float)) or not math.isfinite(fps) or not 1 <= fps <= 120:
        raise ValueError("Contact inference needs a finite frame rate from 1 to 120")
    if set(foot_tracks) != {"L", "R"}:
        raise ValueError("Contact inference needs L and R foot tracks")
    tracks = {side: [_point(point) for point in foot_tracks[side]] for side in ("L", "R")}
    count = len(tracks["L"])
    if not 2 <= count <= 600 or len(tracks["R"]) != count:
        raise ValueError("Contact tracks must have equal lengths of 2–600 frames")
    result = {"method": "fixed_unrepaired_toe_height_and_world_speed",
              "reference_height_m": settings.reference_height_m, "fps": fps,
              "frames": count, "feet": {}}
    for side, points in tracks.items():
        reasons, speeds = [], []
        for index, point in enumerate(points):
            first, last = max(0, index - 1), min(count - 1, index + 1)
            velocity = mul(sub(points[last], points[first]), fps / (last - first))
            horizontal = math.hypot(velocity[0], velocity[1])
            vertical = abs(velocity[2])
            speeds.append((horizontal, vertical))
            if abs(point[2] - settings.reference_height_m) > settings.height_tolerance_m:
                reasons.append("outside_contact_height_band")
            elif horizontal > settings.max_horizontal_speed_m_s:
                reasons.append("horizontal_motion_too_fast")
            elif vertical > settings.max_vertical_speed_m_s:
                reasons.append("vertical_motion_too_fast")
            else:
                reasons.append(None)
        intervals, selected = [], {}
        start = 0
        while start < count:
            if reasons[start] is not None:
                start += 1
                continue
            end = start
            while end + 1 < count and reasons[end + 1] is None:
                end += 1
            if end - start + 1 < settings.min_stance_frames:
                for index in range(start, end + 1):
                    reasons[index] = "short_run_uncertain"
            else:
                anchor = [statistics.median(points[i][axis] for i in range(start, end + 1)) for axis in (0, 1)]
                anchor.append(settings.reference_height_m)
                identifier = f"{side}:{start + 1}-{end + 1}"
                intervals.append({"id": identifier, "start_frame": start + 1, "end_frame": end + 1,
                                  "anchor_world_m": anchor})
                for index in range(start, end + 1):
                    selected[index + 1] = {"interval": identifier, "anchor": anchor, "weight": 1.0}
            start = end + 1
        omitted = [{"frame": index + 1, "reason": reason} for index, reason in enumerate(reasons) if reason is not None]
        transitions = {}
        for interval in intervals:
            for distance in range(1, settings.ramp_frames + 1):
                weight = 1 - distance / (settings.ramp_frames + 1)
                for frame, phase in ((interval["start_frame"] - distance, "enter"),
                                     (interval["end_frame"] + distance, "exit")):
                    if not 1 <= frame <= count or frame in selected:
                        continue
                    if frame not in transitions or transitions[frame]["weight"] < weight:
                        transitions[frame] = {"interval": interval["id"], "anchor": interval["anchor_world_m"],
                                              "weight": weight, "phase": phase}
        result["feet"][side] = {"intervals": intervals, "selected_frames": selected,
                                "transition_frames": transitions,
                                "omitted_frames": omitted,
                                "selected_frame_count": len(selected),
                                "omitted_frame_count": len(omitted)}
    return result


def reach_violation(hip, ankle, upper, lower):
    distance = length(sub(ankle, hip))
    return max(0.0, distance - (upper + lower), abs(upper - lower) - distance)


def solve_two_bone(hip, ankle_target, upper, lower, knee_hint, bend_hint=(0, -1, 0)):
    """Exact two-link geometry with an explicit residual for unreachable goals."""
    hip, target, knee_hint = map(_point, (hip, ankle_target, knee_hint))
    if any(not math.isfinite(value) or not .001 <= value <= 5 for value in (upper, lower)):
        raise ValueError("Leg segment lengths must be finite and between .001 and 5 metres")
    direction = sub(target, hip)
    distance = length(direction)
    unit = mul(direction, 1 / distance) if distance > 1e-10 else (0., 0., -1.)
    minimum, maximum = abs(upper - lower) + 1e-7, upper + lower - 1e-7
    used = max(minimum, min(maximum, distance))
    along = (used * used + upper * upper - lower * lower) / (2 * used)
    height = math.sqrt(max(0., upper * upper - along * along))
    pole = sub(sub(knee_hint, hip), mul(unit, dot(sub(knee_hint, hip), unit)))
    fallback = length(pole) < 1e-7
    if fallback:
        pole = sub(bend_hint, mul(unit, dot(bend_hint, unit)))
        if length(pole) < 1e-7:
            axis = (1., 0., 0.) if abs(unit[0]) < .9 else (0., 1., 0.)
            pole = sub(axis, mul(unit, dot(axis, unit)))
    pole = mul(pole, 1 / length(pole))
    knee = add(add(hip, mul(unit, along)), mul(pole, height))
    ankle = add(hip, mul(unit, used))
    return {"knee": knee, "ankle": ankle, "requested_ankle": target,
            "reach_residual_m": reach_violation(hip, target, upper, lower),
            "target_residual_m": length(sub(ankle, target)), "bend_plane_fallback": fallback}


def bounded_pelvis_offset(constraints, maximum):
    """Project a common pelvis shift toward leg reach annuli, with a hard cap."""
    offset = (0., 0., 0.)
    for _ in range(12):
        for item in constraints:
            hip = add(item["hip"], offset)
            toward = sub(item["ankle"], hip)
            distance = length(toward)
            lower = abs(item["upper"] - item["lower"]) + 1e-5
            upper = item["upper"] + item["lower"] - 1e-5
            if distance > upper:
                offset = add(offset, mul(toward, (distance - upper) / distance))
            elif 1e-9 < distance < lower:
                offset = add(offset, mul(toward, (distance - lower) / distance))
            offset = clamp_length(offset, maximum)
    return offset


def contact_metrics(foot_tracks, leg_samples, plan):
    """Evaluate the SAME preselected anchors before or after repair."""
    horizontal, height, reach, ankle_errors, slide_speeds = [], [], [], [], []
    for side in ("L", "R"):
        selected = plan["feet"][side]["selected_frames"]
        for frame, entry in selected.items():
            index = int(frame) - 1
            point, anchor = foot_tracks[side][index], entry["anchor"]
            horizontal.append(math.hypot(point[0] - anchor[0], point[1] - anchor[1]))
            height.append(abs(point[2] - anchor[2]))
            leg = leg_samples[side][index]
            # The intended ankle goal uses the original foot orientation for
            # both evaluations, even if a joint cap later prevents preserving it.
            target = sub(anchor, leg["reference_toe_offset"])
            reach.append(reach_violation(leg["hip"], target, leg["upper"], leg["lower"]))
            ankle_errors.append(length(sub(leg["ankle"], target)))
            following = selected.get(int(frame) + 1) or selected.get(str(int(frame) + 1))
            if following and following["interval"] == entry["interval"]:
                displacement = sub(foot_tracks[side][index + 1], point)
                slide_speeds.append(math.hypot(displacement[0], displacement[1]) * plan["fps"])

    def summary(values):
        return {"mean": sum(values) / len(values) if values else None,
                "max": max(values) if values else None,
                "rms": math.sqrt(sum(value * value for value in values) / len(values)) if values else None}

    return {"contact_frame_count": len(horizontal), "sliding_pair_count": len(slide_speeds),
            "horizontal_anchor_error_m": summary(horizontal), "contact_height_error_m": summary(height),
            "horizontal_slide_speed_m_s": summary(slide_speeds),
            "required_ankle_reach_violation_m": summary(reach), "ankle_anchor_error_m": summary(ankle_errors)}


def repair_action(rig, frames, fps, settings=None):
    """Repair a Blender armature's current action and return honest diagnostics.

    Requires hips + thigh/shin/foot.L/R, connected leg head positions, positive
    uniform armature scale, and quaternion bone channels. The original action
    is retained as a separate data block. Bone lengths and source files stay
    unchanged. The result is kinematic, with no dynamic balance guarantee.
    """
    import bpy
    from mathutils import Matrix, Vector

    settings = (settings or RepairSettings()).validate()
    needed = ["hips"] + [name + "." + side for side in ("L", "R") for name in ("thigh", "shin", "foot")]
    if rig.type != "ARMATURE" or any(name not in rig.pose.bones for name in needed):
        raise ValueError("Contact repair requires canonical hips and thigh/shin/foot bones on both sides")
    if not rig.animation_data or not rig.animation_data.action:
        raise ValueError("Contact repair requires an existing animated action")
    if rig.pose.bones["hips"].parent is not None:
        raise ValueError("Contact repair requires hips to be the root bone")
    if any(rig.pose.bones[name].rotation_mode != "QUATERNION" for name in needed):
        raise ValueError("Bake leg and hips rotations to quaternion channels before contact repair")
    if any(not constraint.mute and constraint.influence > 0
           for name in needed for constraint in rig.pose.bones[name].constraints):
        raise ValueError("Bake active leg/hips constraints before contact repair")
    if rig.animation_data.drivers:
        raise ValueError("Bake armature animation drivers before contact repair")
    scale = rig.matrix_world.to_scale()
    if min(scale) <= 0 or max(scale) - min(scale) > 1e-5:
        raise ValueError("Apply nonuniform or negative armature scale before contact repair")
    if type(frames) is not int or not 2 <= frames <= 600:
        raise ValueError("Contact repair supports 2–600 sampled frames")
    scene = bpy.context.scene
    world = rig.matrix_world.copy()
    inverse = world.inverted()
    raw, feet, legs = [], {"L": [], "R": []}, {"L": [], "R": []}

    def snapshot():
        return {name: {"rotation": rig.pose.bones[name].rotation_quaternion.copy(),
                       "location": rig.pose.bones[name].location.copy(),
                       "scale": rig.pose.bones[name].scale.copy(),
                       "matrix": (world @ rig.pose.bones[name].matrix).copy()}
                for name in needed}

    def geometry(side, reference=None):
        thigh, shin, foot = [rig.pose.bones[name + "." + side] for name in ("thigh", "shin", "foot")]
        hip, knee, ankle, toe = [world @ value for value in (thigh.head, shin.head, foot.head, foot.tail)]
        if (world @ thigh.tail - knee).length > .001 or (world @ shin.tail - ankle).length > .001:
            raise ValueError("Contact repair requires thigh→shin→foot heads to meet segment tails")
        return tuple(toe), {"hip": tuple(hip), "knee": tuple(knee), "ankle": tuple(ankle),
                            "upper": (knee - hip).length, "lower": (ankle - knee).length,
                            "reference_toe_offset": reference or tuple(toe - ankle)}

    for frame in range(1, frames + 1):
        scene.frame_set(frame)
        bpy.context.view_layer.update()
        raw.append(snapshot())
        for side in ("L", "R"):
            toe, leg = geometry(side)
            feet[side].append(toe)
            legs[side].append(leg)
    plan = infer_contacts(feet, fps, settings)
    before = contact_metrics(feet, legs, plan)
    original = rig.animation_data.action
    if not before["contact_frame_count"]:
        return {"status": "no_confident_contacts", "method": "bounded_kinematic_two_link_ik",
                "settings": asdict(settings), "original_action": original.name, "repaired_action": original.name,
                "evaluation_contact_set": "fixed_from_unrepaired_motion; never re-inferred after repair",
                "contact_plan": plan, "before": before, "after": before,
                "limit_events": [], "limit_event_counts": {}, "unsatisfied_contact_frames": [],
                "unsatisfied_contact_frame_count": 0, "pelvis_corrections": [], "max_pelvis_correction_m": 0,
                "trajectories": {"before": feet, "after": feet},
                "limitations": ["No confident stance interval was found; the original action was retained"]}
    original.use_fake_user = True
    repaired = original.copy()
    repaired.name = original.name + "_CONTACT_REPAIRED"
    rig.animation_data.action = repaired
    events, pelvis_path, previous = [], [], (0., 0., 0.)
    max_angle = math.radians(settings.max_joint_correction_degrees)

    def quaternion_angle(first, second):
        difference = first.rotation_difference(second)
        # atan2 remains stable near zero, where acos(w) magnifies float error.
        return 2 * math.atan2(math.sqrt(difference.x**2 + difference.y**2 + difference.z**2), abs(difference.w))

    def assign_world_rotation(bone, desired, base, frame, side, events):
        current = world @ bone.matrix
        matrix = Matrix.LocRotScale(current.translation, desired, current.to_scale())
        bone.matrix = inverse @ matrix
        wanted = bone.rotation_quaternion.copy()
        angle = quaternion_angle(base["rotation"], wanted)
        limited = angle > max_angle + 1e-7
        bone.rotation_quaternion = base["rotation"].slerp(wanted, max_angle / angle) if limited else wanted
        bone.location, bone.scale = base["location"], base["scale"]
        if limited:
            events.append({"frame": frame, "side": side, "type": "joint_correction_capped",
                           "bone": bone.name, "requested_degrees": math.degrees(angle)})
        bpy.context.view_layer.update()

    for index in range(frames):
        frame = index + 1
        scene.frame_set(frame)
        for name, base in raw[index].items():
            bone = rig.pose.bones[name]
            bone.rotation_mode = "QUATERNION"
            bone.rotation_quaternion, bone.location, bone.scale = base["rotation"], base["location"], base["scale"]
        bpy.context.view_layer.update()
        goals, constraints = {}, []
        for side in ("L", "R"):
            entry = (plan["feet"][side]["selected_frames"].get(frame) or
                     plan["feet"][side]["transition_frames"].get(frame))
            leg = legs[side][index]
            target = feet[side][index]
            if entry:
                requested = mul(sub(entry["anchor"], target), entry["weight"])
                correction = clamp_length(requested, settings.max_foot_correction_m)
                target = add(target, correction)
                if length(requested) > settings.max_foot_correction_m + 1e-8:
                    events.append({"frame": frame, "side": side, "type": "foot_correction_capped",
                                   "requested_m": length(requested)})
            ankle = sub(target, leg["reference_toe_offset"])
            goals[side] = ankle
            if entry:
                constraints.append({"hip": leg["hip"], "ankle": ankle, "upper": leg["upper"], "lower": leg["lower"]})
        desired = bounded_pelvis_offset(constraints, settings.max_pelvis_correction_m)
        if constraints and length(desired) >= max(0., settings.max_pelvis_correction_m - 1e-8):
            remaining = max(reach_violation(add(item["hip"], desired), item["ankle"], item["upper"], item["lower"])
                            for item in constraints)
            if remaining > settings.residual_tolerance_m:
                events.append({"frame": frame, "side": "both", "type": "pelvis_correction_cap_active",
                               "remaining_reach_residual_m": remaining})
        step_request = sub(desired, previous)
        if length(step_request) > settings.max_pelvis_step_m + 1e-8:
            events.append({"frame": frame, "side": "both", "type": "pelvis_step_capped",
                           "requested_m": length(step_request)})
        offset = add(previous, clamp_length(step_request, settings.max_pelvis_step_m))
        offset = clamp_length(offset, settings.max_pelvis_correction_m)
        previous = offset
        pelvis_path.append({"frame": frame, "world_offset_m": list(offset)})
        hips = rig.pose.bones["hips"]
        # Hips is required to be the root, making this rest-basis conversion
        # independent of animated parents and consistent with BVH retargeting.
        hips.location = raw[index]["hips"]["location"] + hips.bone.matrix_local.to_3x3().inverted() @ (inverse.to_3x3() @ Vector(offset))
        hips.keyframe_insert(data_path="location", frame=frame, group="hips")
        bpy.context.view_layer.update()
        for side in ("L", "R"):
            thigh, shin, foot = [rig.pose.bones[name + "." + side] for name in ("thigh", "shin", "foot")]
            hip, knee = world @ thigh.head, world @ shin.head
            leg = legs[side][index]
            solution = solve_two_bone(tuple(hip), goals[side], leg["upper"], leg["lower"], tuple(knee))
            if solution["reach_residual_m"] > settings.residual_tolerance_m:
                events.append({"frame": frame, "side": side, "type": "unreachable_after_bounded_pelvis",
                               "residual_m": solution["reach_residual_m"]})
            if solution["bend_plane_fallback"]:
                events.append({"frame": frame, "side": side, "type": "straight_leg_bend_plane_fallback"})
            for bone, endpoint in ((thigh, solution["knee"]), (shin, solution["ankle"])):
                current = world @ bone.matrix
                direction = world @ bone.tail - world @ bone.head
                target_direction = Vector(endpoint) - world @ bone.head
                desired_rotation = direction.rotation_difference(target_direction) @ current.to_quaternion()
                assign_world_rotation(bone, desired_rotation, raw[index][bone.name], frame, side, events)
            assign_world_rotation(foot, raw[index][foot.name]["matrix"].to_quaternion(), raw[index][foot.name], frame, side, events)
            for bone in (thigh, shin, foot):
                bone.keyframe_insert(data_path="rotation_quaternion", frame=frame, group=bone.name)
        bpy.context.view_layer.update()
    for curve in repaired.fcurves:
        for key in curve.keyframe_points:
            key.interpolation = "LINEAR"
    after_feet, after_legs = {"L": [], "R": []}, {"L": [], "R": []}
    unsatisfied = []
    max_applied_angle, max_length_change = 0., 0.
    endpoint_rotations = []
    for index in range(frames):
        scene.frame_set(index + 1)
        bpy.context.view_layer.update()
        if index in (0, frames - 1):
            endpoint_rotations.append({name: rig.pose.bones[name].rotation_quaternion.copy() for name in needed})
        for name in needed:
            difference = quaternion_angle(raw[index][name]["rotation"], rig.pose.bones[name].rotation_quaternion)
            max_applied_angle = max(max_applied_angle, difference)
        for side in ("L", "R"):
            toe, leg = geometry(side, legs[side][index]["reference_toe_offset"])
            after_feet[side].append(toe)
            after_legs[side].append(leg)
            max_length_change = max(max_length_change, abs(leg["upper"] - legs[side][index]["upper"]),
                                    abs(leg["lower"] - legs[side][index]["lower"]))
            entry = plan["feet"][side]["selected_frames"].get(index + 1)
            if entry and length(sub(toe, entry["anchor"])) > settings.residual_tolerance_m:
                unsatisfied.append({"frame": index + 1, "side": side,
                                    "anchor_error_m": length(sub(toe, entry["anchor"])),
                                    "blend_weight": entry["weight"]})
    after = contact_metrics(after_feet, after_legs, plan)
    all_frame_motion = {}
    for label, tracks in (("before", feet), ("after", after_feet)):
        speeds = [length(sub(points[index + 1], points[index])) * fps
                  for points in tracks.values() for index in range(frames - 1)]
        all_frame_motion[label] = {"max_toe_speed_m_s": max(speeds),
                                   "rms_toe_speed_m_s": math.sqrt(sum(value * value for value in speeds) / len(speeds))}
    noncontact_changes = [length(sub(after_feet[side][index], feet[side][index]))
                          for side in ("L", "R") for index in range(frames)
                          if index + 1 not in plan["feet"][side]["selected_frames"]]
    scene.frame_set(1)
    event_counts = {name: sum(event["type"] == name for event in events) for name in sorted({event["type"] for event in events})}
    return {"status": "partially_repaired" if unsatisfied else "repaired",
            "method": "bounded_kinematic_two_link_ik", "settings": asdict(settings),
            "original_action": original.name, "repaired_action": repaired.name,
            "evaluation_contact_set": "fixed_from_unrepaired_motion; never re-inferred after repair",
            "contact_plan": plan, "before": before, "after": after,
            "limit_events": events, "limit_event_counts": event_counts,
            "unsatisfied_contact_frames": unsatisfied, "unsatisfied_contact_frame_count": len(unsatisfied),
            "pelvis_corrections": pelvis_path,
            "max_pelvis_correction_m": max(length(item["world_offset_m"]) for item in pelvis_path),
            "max_applied_joint_correction_degrees": math.degrees(max_applied_angle),
            "max_measured_leg_length_change_m": max_length_change,
            "max_measured_toe_displacement_m": max(length(sub(after_feet[side][index], feet[side][index]))
                                                   for side in ("L", "R") for index in range(frames)),
            "all_frame_motion": all_frame_motion,
            "noncontact_toe_displacement_m": {"mean": sum(noncontact_changes) / len(noncontact_changes) if noncontact_changes else 0,
                                               "max": max(noncontact_changes, default=0)},
            "endpoint_pose": {"before_max_joint_rotation_difference_degrees": math.degrees(max(quaternion_angle(raw[0][name]["rotation"], raw[-1][name]["rotation"]) for name in needed)),
                              "after_max_joint_rotation_difference_degrees": math.degrees(max(quaternion_angle(endpoint_rotations[0][name], endpoint_rotations[-1][name]) for name in needed)),
                              "scope": "Diagnostic only; contact repair does not enforce a cyclic loop seam"},
            "trajectories": {"before": feet, "after": after_feet},
            "limitations": ["Heuristic stance detection can omit or misclassify contacts",
                            "Toe bone endpoints are contact proxies, not measured mesh soles",
                            "Named transition frames outside stance blend toward anchors and remain explicitly listed as omitted from stance scoring",
                            "Hard pelvis, foot and joint caps can leave reported residuals",
                            "Loop endpoint continuity is not enforced; inspect endpoint_pose before repeating a clip",
                            "Kinematic adjustment only; no dynamic balance, force, friction or collision solve"]}
