"""Contact inference/geometry tests plus an actual different-proportion rig."""
from dataclasses import replace
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "forge"))
import contact_repair as repair


class ContactRepairTests(unittest.TestCase):
    def test_two_link_solution_preserves_lengths_and_reaches_target(self):
        hip, goal = (0, 0, 1), (.1, -.2, .2)
        solved = repair.solve_two_bone(hip, goal, .52, .34, (0, -.3, .5))
        self.assertAlmostEqual(repair.length(repair.sub(solved["knee"], hip)), .52, places=7)
        self.assertAlmostEqual(repair.length(repair.sub(solved["ankle"], solved["knee"])), .34, places=7)
        self.assertLess(solved["target_residual_m"], 1e-7)

    def test_unreachable_goal_is_clamped_and_reported(self):
        solved = repair.solve_two_bone((0, 0, 1), (0, 0, -1), .5, .3, (0, -.2, .5))
        self.assertAlmostEqual(solved["reach_residual_m"], 1.2, places=6)
        self.assertGreater(solved["target_residual_m"], 1.19)
        self.assertAlmostEqual(repair.length(repair.sub(solved["ankle"], solved["knee"])), .3, places=6)

    def test_folded_inner_limit_and_straight_bend_fallback(self):
        solved = repair.solve_two_bone((0, 0, 1), (0, 0, 1), .6, .2, (0, 0, .4))
        self.assertAlmostEqual(solved["reach_residual_m"], .4, places=6)
        self.assertTrue(solved["bend_plane_fallback"])
        self.assertTrue(all(math.isfinite(x) for x in solved["knee"]))

    def test_pelvis_projection_is_bounded_and_does_not_hide_conflict(self):
        constraints = [{"hip": (0, 0, 1.1), "ankle": (0, 0, .1), "upper": .4, "lower": .4}]
        shift = repair.bounded_pelvis_offset(constraints, .05)
        self.assertLessEqual(repair.length(shift), .05000001)
        self.assertGreater(repair.reach_violation(repair.add(constraints[0]["hip"], shift), constraints[0]["ankle"], .4, .4), .14)

    def test_inference_records_selected_and_omitted_frames(self):
        track = [(0, .002 * i, .08) for i in range(8)] + [(0, .05 * i, .3) for i in range(8)]
        plan = repair.infer_contacts({"L": track, "R": track}, 24)
        for foot in plan["feet"].values():
            self.assertGreater(foot["selected_frame_count"], 2)
            self.assertEqual(foot["selected_frame_count"] + foot["omitted_frame_count"], 16)
            self.assertTrue(any(item["reason"] == "outside_contact_height_band" for item in foot["omitted_frames"]))
            self.assertTrue(foot["intervals"])

    def test_short_contact_candidate_is_explicitly_uncertain(self):
        settings = replace(repair.RepairSettings(), min_stance_frames=4, max_vertical_speed_m_s=1)
        track = [(0, 0, .08)] * 3
        plan = repair.infer_contacts({"L": track, "R": track}, 12, settings)
        self.assertEqual(plan["feet"]["L"]["selected_frame_count"], 0)
        self.assertEqual({x["reason"] for x in plan["feet"]["L"]["omitted_frames"]}, {"short_run_uncertain"})

    def test_evaluation_does_not_reinfer_contacts_from_improved_output(self):
        original = [(0, i * .002, .09) for i in range(8)]
        plan = repair.infer_contacts({"L": original, "R": original}, 24)
        legs = {side: [{"hip": (0, 0, .9), "ankle": (0, p[1], .17), "upper": .5, "lower": .3,
                        "reference_toe_offset": (0, 0, -.08)} for p in original] for side in ("L", "R")}
        before = repair.contact_metrics({"L": original, "R": original}, legs, plan)
        bad_after = [(10, 10, 10)] * 8
        after = repair.contact_metrics({"L": bad_after, "R": bad_after}, legs, plan)
        self.assertEqual(before["contact_frame_count"], after["contact_frame_count"])
        self.assertGreater(after["horizontal_anchor_error_m"]["mean"], 10)
        self.assertGreater(after["contact_height_error_m"]["mean"], 9)

    def test_invalid_settings_and_tracks_fail(self):
        for settings in (replace(repair.RepairSettings(), max_pelvis_correction_m=-1),
                         replace(repair.RepairSettings(), max_joint_correction_degrees=180),
                         replace(repair.RepairSettings(), ramp_frames=1.5)):
            with self.assertRaises(ValueError):
                settings.validate()
        with self.assertRaises(ValueError):
            repair.infer_contacts({"L": [(0, 0, .08)] * 3, "R": [(0, math.nan, .08)] * 3}, 24)

    def test_launcher_flag_is_opt_in_and_retarget_only(self):
        import motion_studio
        self.assertFalse(motion_studio.create_parser().parse_args(["demo", "--output-root", "example"]).repair_contacts)
        with self.assertRaisesRegex(ValueError, "retarget"):
            motion_studio.run_job(output_root="unused", repair_contacts=True, render=False)


def blender_fixture(destination):
    """Real validation fixture; callable through Blender's --python entry point."""
    import bpy
    from mathutils import Vector
    from blender_motion_worker import (make_armature, procedural_robot, material, select,
                                       retarget_motion, export_character, setup_scene, camera_and_stage)
    from motion_studio import sha256, inspect_glb

    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    source = REPO / "examples/motion_lab/validated_loop/source.bvh"
    source_hash = sha256(source)
    frames, fps = 109, 24
    bpy.ops.wm.read_factory_settings(use_empty=True)
    config = dict(mode="retarget", motion="walk", frames=frames, fps=fps, width=640, height=480, seed=42, physics=False)
    scene = setup_scene(config)
    palette = {"shell": material("Shell", (.7, .8, .9)), "navy": material("Navy", (.03, .09, .15)),
               "dark": material("Joints", (.015, .025, .035)), "cyan": material("Indicators", (.02, .7, .9), emission=1),
               "orange": material("Knees", (.95, .22, .04)), "floor": material("Floor", (.025, .04, .065)),
               "lane": material("Lane", (.04, .07, .10)), "text": material("Text", (.8, .9, 1), emission=1),
               "muted_text": material("Text2", (.3, .5, .7), emission=1),
               "orange_text": material("Text3", (1, .3, .1), emission=1)}
    rig = make_armature()
    bodies, _ = procedural_robot(rig, palette)
    original_rest = {bone.name: (bone.matrix_local.copy(), bone.length) for bone in rig.data.bones}
    select([rig])
    bpy.ops.object.mode_set(mode="EDIT")
    for side in ("L", "R"):
        thigh, shin, foot = [rig.data.edit_bones[name + "." + side] for name in ("thigh", "shin", "foot")]
        thigh.tail.z = .50
        shin.head.z, shin.tail.z = .50, .18
        foot.head.z, foot.tail.y, foot.tail.z = .18, -.26, .08
    bpy.ops.object.mode_set(mode="OBJECT")
    # Move the original weighted mesh into the deliberately altered rest shape.
    # This preserves real skin weights while changing thigh/shin/foot proportions.
    for body in bodies:
        for vertex in body.data.vertices:
            point = body.matrix_world @ vertex.co
            adjusted = Vector((0, 0, 0))
            for group in vertex.groups:
                name = body.vertex_groups[group.group].name
                old_matrix, old_length = original_rest[name]
                local = old_matrix.inverted() @ point
                local.y *= rig.data.bones[name].length / old_length
                adjusted += (rig.data.bones[name].matrix_local @ local) * group.weight
            vertex.co = body.matrix_world.inverted() @ adjusted
        body.data.update()
    mapping_report = retarget_motion(rig, source, None, frames, fps)
    original = rig.animation_data.action
    before_dir = destination / "before"
    before_dir.mkdir()
    export_character(before_dir, rig, bodies, frames)
    report = repair.repair_action(rig, frames, fps)
    repaired = rig.animation_data.action
    after_dir = destination / "after"
    after_dir.mkdir()
    export_character(after_dir, rig, bodies, frames)
    rig.animation_data.action = original
    limited = repair.repair_action(rig, frames, fps, replace(repair.RepairSettings(),
                                   max_pelvis_correction_m=0, max_foot_correction_m=.005,
                                   max_joint_correction_degrees=.5))
    rig.animation_data.action = original
    unreachable = repair.repair_action(rig, frames, fps, replace(repair.RepairSettings(),
                                       reference_height_m=-.10, height_tolerance_m=.30,
                                       max_pelvis_correction_m=0))
    rig.animation_data.action = original
    pelvis_case = repair.repair_action(rig, frames, fps, replace(repair.RepairSettings(),
                                       reference_height_m=-.03, height_tolerance_m=.25))
    rig.animation_data.action = original
    no_contact = repair.repair_action(rig, frames, fps, replace(repair.RepairSettings(), reference_height_m=.9))
    assert rig.animation_data.action == original and no_contact["status"] == "no_confident_contacts"
    rig.animation_data.action = repaired
    camera_and_stage(scene, rig, config, palette)
    scene.frame_set(1)
    bpy.ops.wm.save_as_mainfile(filepath=str(destination / "contact_repair_fixture.blend"), check_existing=False)
    fixture = {"source_bvh_sha256": source_hash, "source_unchanged": sha256(source) == source_hash,
               "frames": frames, "fps": fps,
               "original_lengths_m": {name: original_rest[name][1] for name in ("thigh.L", "shin.L", "foot.L")},
               "altered_lengths_m": {name: rig.data.bones[name].length for name in ("thigh.L", "shin.L", "foot.L")},
               "retarget": {key: value for key, value in mapping_report.items() if key != "joint_trajectory_comparison"},
               "repair": report, "strict_caps_case": limited, "unreachable_lower_plane_case": unreachable,
               "bounded_pelvis_case": pelvis_case,
               "no_confident_contacts_case": {key: value for key, value in no_contact.items() if key != "trajectories"},
               "glb_before": inspect_glb(before_dir / "character.glb", require_animation=True),
               "glb_after": inspect_glb(after_dir / "character.glb", require_animation=True)}
    (destination / "validation.json").write_text(json.dumps(fixture, indent=2) + "\n")
    print("CONTACT_REPAIR_VALIDATION", json.dumps({"before": report["before"], "after": report["after"],
          "limits": report["limit_event_counts"], "strict_limits": limited["limit_event_counts"]}))
    assert fixture["source_unchanged"]
    assert report["before"]["contact_frame_count"] >= 12, report["before"]
    assert report["after"]["horizontal_anchor_error_m"]["mean"] < report["before"]["horizontal_anchor_error_m"]["mean"] * .6, report
    assert report["after"]["contact_height_error_m"]["mean"] < report["before"]["contact_height_error_m"]["mean"] * .6, report
    assert report["after"]["horizontal_slide_speed_m_s"]["rms"] < report["before"]["horizontal_slide_speed_m_s"]["rms"] * .6, report
    assert limited["unsatisfied_contact_frame_count"] > 0, limited
    assert limited["limit_events"], limited
    assert limited["status"] == "partially_repaired", limited
    assert limited["max_applied_joint_correction_degrees"] < .502, limited
    assert report["max_measured_leg_length_change_m"] < .00001, report
    assert unreachable["limit_event_counts"].get("unreachable_after_bounded_pelvis", 0) > 0, unreachable
    assert unreachable["limit_event_counts"].get("pelvis_correction_cap_active", 0) > 0, unreachable
    assert unreachable["after"]["required_ankle_reach_violation_m"]["max"] > .01, unreachable
    assert .01 < pelvis_case["max_pelvis_correction_m"] <= .120001, pelvis_case
    assert pelvis_case["limit_event_counts"].get("pelvis_step_capped", 0) > 0, pelvis_case


@unittest.skipUnless(os.environ.get("CONTACT_REPAIR_RUN_BLENDER_TESTS") == "1" and shutil.which("blender"),
                     "Set CONTACT_REPAIR_RUN_BLENDER_TESTS=1 for actual altered-proportion Blender validation")
class ContactRepairBlenderTests(unittest.TestCase):
    def test_actual_different_proportion_retarget_and_bounded_repair(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "fixture"
            result = subprocess.run([shutil.which("blender"), "--background", "--factory-startup", "--disable-autoexec",
                                     "--threads", "2", "--python-exit-code", "1", "--python", str(Path(__file__).resolve()),
                                     "--", "--blender-fixture", str(output)], capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stdout[-12000:] + result.stderr[-3000:])
            report = json.loads((output / "validation.json").read_text())
            self.assertNotAlmostEqual(report["original_lengths_m"]["thigh.L"], report["altered_lengths_m"]["thigh.L"], places=3)
            self.assertEqual(report["repair"]["before"]["contact_frame_count"], report["repair"]["after"]["contact_frame_count"])
            self.assertGreater(report["glb_after"]["animation_channels"], 0)


if __name__ == "__main__":
    if "--blender-fixture" in sys.argv:
        blender_fixture(sys.argv[sys.argv.index("--blender-fixture") + 1])
    else:
        unittest.main()
