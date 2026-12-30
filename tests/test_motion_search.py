"""Numerical contact/IK checks and data-format tests; no GPU or network."""
import importlib.util
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "forge"))
import motion_search as motion


class MotionSearchTests(unittest.TestCase):
    def test_ik_matches_reachable_targets_and_keeps_foot_upright(self):
        for target in ((0., -.73, .22), (.055, -.76, -.15), (-.04, -.65, .30)):
            solution = motion.leg_ik(*target)
            hip = motion.rotation_zxy(*solution["hip"])
            shin = motion.mm(hip, motion.rotation_zxy(*solution["knee"]))
            a = motion.mv(hip, (0., -.42, 0.))
            b = motion.mv(shin, (0., -.42, 0.))
            for axis in range(3):
                self.assertAlmostEqual(a[axis]+b[axis], target[axis], places=10)
            foot = motion.mm(shin, motion.rotation_zxy(*solution["ankle"]))
            for row in range(3):
                for col in range(3):
                    self.assertAlmostEqual(foot[row][col], float(row == col), places=10)

    def test_unreachable_target_is_reported_and_projected(self):
        solution = motion.leg_ik(0., -1., .2)
        self.assertGreater(solution["reach_error"], .17)
        ankle, _ = motion.leg_fk(solution)
        self.assertAlmostEqual(math.sqrt(sum(value*value for value in ankle)), .84, places=6)

    def test_stance_foot_is_fixed_in_world_space(self):
        gait = motion.Gait(pelvis_drop=.11, bounce=.005, sway=.04)
        points = [motion.pose_at(phase/gait.cycle_hz, gait)["feet"][0]
                  for phase in (.12, .22, .32, .42)]
        self.assertTrue(all(point["stance"] for point in points))
        for point in points:
            self.assertLess(point["reach_error"], 1.e-9)
            for axis in range(3):
                self.assertAlmostEqual(point["toe"][axis], points[0]["toe"][axis], places=9)

    def test_swing_joins_have_matching_velocity(self):
        gait = motion.Gait()
        for boundary in (gait.duty, 1.):
            h = 1.e-6
            before = motion.foot_target(boundary-h, gait)
            center = motion.foot_target(boundary, gait)
            after = motion.foot_target(boundary+h, gait)
            for axis in (0, 1):
                left = (center[axis]-before[axis])/h
                right = (after[axis]-center[axis])/h
                self.assertAlmostEqual(left, right, places=4)

    def test_export_has_canonical_hierarchy_and_finite_consistent_channels(self):
        raw = motion.bvh_text(motion.Gait(), duration=2., fps=24)
        hierarchy, data = raw.split("MOTION\n")
        self.assertEqual(hierarchy.count("JOINT ")+hierarchy.count("ROOT "), 17)
        self.assertEqual(hierarchy.count("{"), hierarchy.count("}"))
        channels = sum(int(line.split()[1]) for line in hierarchy.splitlines() if "CHANNELS " in line)
        lines = data.splitlines()
        self.assertEqual(lines[0], "Frames: 48")
        self.assertEqual(len(lines[2:]), 48)
        self.assertEqual(channels, 54)
        for line in lines[2:]:
            values = [float(token) for token in line.split()]
            self.assertEqual(len(values), channels)
            self.assertTrue(all(math.isfinite(value) for value in values))
        # Zero root offset plus absolute root channels works with Blender's
        # importer and ordinary BVH FK without a one-metre interpretation gap.
        first = [float(token) for token in lines[2].split()]
        self.assertIn("  OFFSET 0.00000000 0.00000000 0.00000000", hierarchy)
        self.assertAlmostEqual(first[1], 1.-motion.Gait().pelvis_drop+motion.Gait().bounce, places=8)

    def test_loop_export_closes_pose_and_retains_deliberate_root_travel(self):
        gait = motion.Gait(cycle_hz=.8896097981)
        finite_raw = motion.bvh_text(gait, duration=4., fps=24).split("MOTION\n")[1].splitlines()[2:]
        finite_frames = [[float(value) for value in line.split()] for line in finite_raw]
        self.assertGreater(max(abs(a-b) for a, b in zip(finite_frames[0][3:], finite_frames[-1][3:])), 5.)
        raw = motion.bvh_text(gait, duration=4., fps=24, loop=True)
        frames = [[float(value) for value in line.split()] for line in raw.split("MOTION\n")[1].splitlines()[2:]]
        self.assertEqual(len(frames), motion.loop_variant(gait, duration=4., fps=24)["frame_count"])
        for first, last in zip(frames[0][3:], frames[-1][3:]):
            self.assertAlmostEqual(first, last, places=7)
        self.assertAlmostEqual(frames[0][1], frames[-1][1], places=8)
        self.assertGreater(frames[-1][2]-frames[0][2], 2.)

    def test_search_is_reproducible_and_improves_disclosed_score(self):
        with tempfile.TemporaryDirectory() as directory:
            results = [motion.run_search(output_root=directory, candidates=64, seed=42, samples=24)
                       for _ in range(2)]
            reports = [json.loads(Path(result["report"]).read_text()) for result in results]
            self.assertNotEqual(results[0]["job_dir"], results[1]["job_dir"])
            self.assertEqual(reports[0]["best"], reports[1]["best"])
            self.assertEqual(reports[0]["candidates_evaluated"], 64)
            self.assertEqual(len(Path(results[0]["candidates_csv"]).read_text().splitlines()), 65)
            self.assertLess(reports[0]["best"]["score"], reports[0]["baseline"]["score"])
            self.assertLessEqual(reports[0]["best"]["metrics"]["reach_error_rms_m"], 1.e-9)
            self.assertFalse(reports[0]["finite_clip"]["loopable"])
            self.assertLess(reports[0]["loop_clip"]["pose_closure_max_rad"], 1.e-8)
            self.assertEqual(Path(results[0]["best_bvh"]).read_bytes(), Path(results[1]["best_bvh"]).read_bytes())
            for artifact in reports[0]["artifacts"].values():
                path = Path(results[0]["job_dir"]) / artifact["file"]
                self.assertEqual(motion.sha256(path), artifact["sha256"])

    def test_limits_reject_invalid_values_before_creating_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            for arguments in ({"candidates": 1}, {"candidates": True}, {"seed": -1},
                              {"samples": 241}, {"duration": float("nan")},
                              {"target_speed": float("inf")}, {"fps": 120}):
                with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                    motion.run_search(output_root=directory, **arguments)
            self.assertEqual(list(Path(directory).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
