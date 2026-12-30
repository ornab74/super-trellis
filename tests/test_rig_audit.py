"""Known numerical geometries and optional genuine CPU Blender skin fixtures."""
from dataclasses import replace
import json
import math
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "forge"))
import rig_audit as audit


def fixture_glb(path, *, wrong_joint=False, broken_weights=False, integer_weights=False):
    """An analytically rigid cube bound to one joint of a two-joint chain.

    Correct skinning is a single rigid transform at every vertex. The bad
    deformation version binds one corner to the other joint, making the same
    connected cube tear/stretch under a child bend despite normalized weights.
    No Blender exporter can normalize away the separate raw-weight fixture.
    """
    points = [(-.08, 1.42, -.08), (.08, 1.42, -.08), (.08, 1.58, -.08), (-.08, 1.58, -.08),
              (-.08, 1.42, .08), (.08, 1.42, .08), (.08, 1.58, .08), (-.08, 1.58, .08)]
    triangles = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7),
                 (0, 1, 5), (0, 5, 4), (3, 7, 6), (3, 6, 2),
                 (0, 4, 7), (0, 7, 3), (1, 2, 6), (1, 6, 5)]
    joints = [[1, 0, 0, 0] for _ in points]
    weights = [[1., 0., 0., 0.] for _ in points]
    if wrong_joint:
        joints[0][0] = 0
    if broken_weights:
        weights[1][0] = .5
        weights[2][0] = 0.
    if integer_weights:
        weights = [[128, 127, 0, 0] for _ in points]
    inverse_bind = [1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1.]
    child_bind = list(inverse_bind)
    child_bind[13] = -1.
    binary, views, accessors = bytearray(), [], []
    def accessor(rows, code, component, shape, extra=None):
        while len(binary) % 4:
            binary.append(0)
        start = len(binary)
        for row in rows:
            binary.extend(struct.pack("<" + code * len(row), *row))
        views.append({"buffer": 0, "byteOffset": start, "byteLength": len(binary) - start})
        accessors.append({"bufferView": len(views) - 1, "componentType": component,
                          "count": len(rows), "type": shape, **(extra or {})})
        return len(accessors) - 1
    position = accessor(points, "f", 5126, "VEC3", {"min": [-.08, 1.42, -.08], "max": [.08, 1.58, .08]})
    joint = accessor(joints, "B", 5121, "VEC4")
    weight = accessor(weights, "B" if integer_weights else "f", 5121 if integer_weights else 5126,
                      "VEC4", {"normalized": True} if integer_weights else None)
    indices = accessor([[vertex] for face in triangles for vertex in face], "H", 5123, "SCALAR")
    binds = accessor([inverse_bind, child_bind], "f", 5126, "MAT4")
    document = {"asset": {"version": "2.0", "generator": "rig-audit analytical fixture"},
                "scene": 0, "scenes": [{"nodes": [0, 2]}],
                "nodes": [{"name": "upper_arm.L", "children": [1]},
                          {"name": "forearm.L", "translation": [0, 1, 0]},
                          {"name": "known_rigid_cube", "mesh": 0, "skin": 0}],
                "skins": [{"name": "two_joint_fixture", "joints": [0, 1], "inverseBindMatrices": binds}],
                "meshes": [{"name": "known_rigid_cube", "primitives": [{"attributes": {
                    "POSITION": position, "JOINTS_0": joint, "WEIGHTS_0": weight}, "indices": indices}]}],
                "accessors": accessors, "bufferViews": views, "buffers": [{"byteLength": len(binary)}]}
    write_glb(path, document, binary)
    return path


def write_glb(path, document, binary):
    payload = json.dumps(document).encode("utf-8")
    payload += b" " * (-len(payload) % 4)
    binary = bytes(binary) + b"\0" * (-len(binary) % 4)
    body = struct.pack("<II", len(payload), 0x4E4F534A) + payload + struct.pack("<II", len(binary), 0x004E4942) + binary
    Path(path).write_bytes(struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body)


class RigAuditNumericalTests(unittest.TestCase):
    def test_rigid_rotation_that_reverses_normal_has_no_deformation(self):
        points = [(0., 0., 0.), (1., 0., 0.), (0., 1., 0.)]
        # Rotation by pi about X reverses this triangle's normal; it is rigid.
        posed = [(x + 7., -y - 3., -z + 2.) for x, y, z in points]
        report, flags = audit.deformation_metrics(audit.rest_geometry(points, [(0, 1, 2)]), posed)
        self.assertAlmostEqual(report["edge_ratio_min"], 1.)
        self.assertAlmostEqual(report["edge_ratio_max"], 1.)
        self.assertAlmostEqual(report["area_ratio_min"], 1.)
        self.assertFalse(report["review_required"])
        self.assertEqual(flags, [0, 0, 0])

    def test_known_scale_and_collapse_are_distinct_measurements(self):
        points = [(0., 0., 0.), (1., 0., 0.), (0., 1., 0.)]
        rest = audit.rest_geometry(points, [(0, 1, 2)])
        stretched, _ = audit.deformation_metrics(rest, [(x * 3, y * 3, z * 3) for x, y, z in points],
                                                 regions=["shoulder", "elbow", "elbow"])
        self.assertAlmostEqual(stretched["edge_ratio_min"], 3.)
        self.assertAlmostEqual(stretched["area_ratio_min"], 9.)
        self.assertEqual(stretched["overstretched_edges"], 3)
        self.assertEqual(stretched["collapsed_triangles"], 0)
        collapsed, flags = audit.deformation_metrics(rest, [(0., 0., 0.), (1., 0., 0.), (.5, .01, 0.)])
        self.assertAlmostEqual(collapsed["area_ratio_min"], .01)
        self.assertEqual(collapsed["collapsed_triangles"], 1)
        self.assertEqual(flags, [2, 2, 2])

    def test_rest_degeneracy_is_counted_and_excluded_not_divided_by_zero(self):
        rest = audit.rest_geometry([(0., 0., 0.), (1., 0., 0.), (2., 0., 0.)], [(0, 1, 2)])
        result, _ = audit.deformation_metrics(rest, rest["points"])
        self.assertEqual(result["rest_degenerate_triangles"], 1)
        self.assertIsNone(result["area_ratio_min"])
        self.assertTrue(result["review_required"])

    def test_near_collinear_rest_triangle_is_not_reported_as_a_new_collapse(self):
        # A tiny baseline edge/altitude can round to zero during Blender's
        # float32 rotation. This is unreliable rest geometry, not a new fold.
        points = [(0., 0., 0.), (1.e-10, 0., 0.), (.0045, .0012, 0.)]
        rest = audit.rest_geometry(points, [(0, 1, 2)])
        result, flags = audit.deformation_metrics(rest, [(0., 0., 0.), (0., 0., 0.), (.0045, .0012, 0.)])
        self.assertEqual(result["rest_degenerate_triangles"], 1)
        self.assertEqual(result["collapsed_triangles"], 0)
        self.assertIsNone(result["area_ratio_min"])
        self.assertFalse(any(flag & 2 for flag in flags))

    def test_threshold_and_topology_failures_are_explicit(self):
        for limits in (replace(audit.Thresholds(), max_edge_ratio=float("nan")),
                       replace(audit.Thresholds(), max_influences=True),
                       replace(audit.Thresholds(), min_area_ratio=0)):
            with self.subTest(limits=limits), self.assertRaises(ValueError):
                audit.validate_thresholds(limits)
        rest = audit.rest_geometry([(0., 0., 0.), (1., 0., 0.), (0., 1., 0.)], [(0, 1, 2)])
        with self.assertRaisesRegex(ValueError, "topology"):
            audit.deformation_metrics(rest, [(0., 0., 0.)])


class RigAuditSkinTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def test_original_bad_weights_are_reported_without_normalizing(self):
        path = fixture_glb(self.root / "bad.glb", broken_weights=True)
        original = path.read_bytes()
        report, _ = audit.inspect_skin(path)
        self.assertEqual(report["counts"]["unweighted"], 1)
        self.assertEqual(report["counts"]["weight_sum"], 2)
        self.assertEqual(report["primitives"][0]["weight_sum_min"], 0.)
        self.assertEqual(path.read_bytes(), original)
        self.assertTrue(report["review_required"])

    def test_valid_integer_weights_are_decoded_before_sum_and_influence_checks(self):
        path = fixture_glb(self.root / "integer.glb", integer_weights=True)
        report, _ = audit.inspect_skin(path)
        self.assertFalse(report["review_required"])
        self.assertAlmostEqual(report["primitives"][0]["weight_sum_min"], 1.)
        self.assertEqual(report["primitives"][0]["max_influences"], 2)

    def test_duplicate_positive_joints_and_influence_budget_are_separate(self):
        report = audit.weight_statistics([[0, 0, 1], list(range(6))], [[.25, .25, .5], [1/6]*6], 6,
                                         replace(audit.Thresholds(), max_influences=4))
        self.assertEqual(report["counts"]["duplicate_positive_joint"], 1)
        self.assertEqual(report["counts"]["influence_budget"], 1)
        self.assertNotIn("weight_sum", report["counts"])

    def test_interleaved_and_sparse_accessor_values_match_literal_data(self):
        path = fixture_glb(self.root / "source.glb")
        asset = audit.GLB(path)
        document, binary = asset.document, bytearray(asset.binary)
        while len(binary) % 4:
            binary.append(0)
        start = len(binary)
        for row in ((1., 2., 3., 99.), (4., 5., 6., 99.)):
            binary.extend(struct.pack("<4f", *row))
        document["bufferViews"].append({"buffer": 0, "byteOffset": start, "byteLength": 32, "byteStride": 16})
        document["accessors"].append({"bufferView": len(document["bufferViews"])-1,
                                      "componentType": 5126, "count": 2, "type": "VEC3"})
        index = len(document["accessors"])-1
        slot = len(binary)
        binary.extend(b"\x01\0\0\0")
        document["bufferViews"].append({"buffer": 0, "byteOffset": slot, "byteLength": 1})
        values = len(binary)
        binary.extend(struct.pack("<3f", 7., 8., 9.))
        document["bufferViews"].append({"buffer": 0, "byteOffset": values, "byteLength": 12})
        document["accessors"][index]["sparse"] = {"count": 1,
            "indices": {"bufferView": len(document["bufferViews"])-2, "componentType": 5121},
            "values": {"bufferView": len(document["bufferViews"])-1}}
        document["buffers"][0]["byteLength"] = len(binary)
        write_glb(path, document, binary)
        self.assertEqual(audit.GLB(path).accessor(index)[0], [(1., 2., 3.), (7., 8., 9.)])

    def test_hierarchy_cycle_is_reviewed_without_passing_to_blender(self):
        path = fixture_glb(self.root / "cycle.glb")
        asset = audit.GLB(path)
        asset.document["nodes"][1]["children"] = [0]
        write_glb(path, asset.document, asset.binary)
        with mock.patch.object(audit.subprocess, "run") as run:
            result = audit.run_audit(path, self.root / "audits", render=False, gate=True)
        run.assert_not_called()
        self.assertFalse(result["gate"]["passed"])
        self.assertEqual(result["deformation"]["status"], "not_run")
        self.assertTrue(Path(result["report"]).is_file())

    def test_worker_failure_preserves_source_and_separate_attempt_receipt(self):
        path = fixture_glb(self.root / "good.glb")
        original_hash = audit.sha256(path)
        with mock.patch.object(audit.shutil, "which", return_value="/bin/blender"), \
                mock.patch.object(audit.subprocess, "run", return_value=mock.Mock(returncode=17)) as run:
            for _ in range(2):
                with self.assertRaisesRegex(RuntimeError, "receipt and logs"):
                    audit.run_audit(path, self.root / "audits", render=False)
        jobs = list((self.root / "audits").glob("rig-audit-*"))
        self.assertEqual(len(jobs), 2)
        self.assertEqual(audit.sha256(path), original_hash)
        for job in jobs:
            self.assertEqual(json.loads((job / "audit.json").read_text())["status"], "failed")
            self.assertEqual(audit.sha256(job / "source.glb"), original_hash)
        self.assertIn("--disable-autoexec", run.call_args.args[0])
        self.assertIn("--factory-startup", run.call_args.args[0])
        self.assertEqual(run.call_args.kwargs["env"]["CUDA_VISIBLE_DEVICES"], "")


@unittest.skipUnless(os.environ.get("RIG_AUDIT_RUN_BLENDER_TESTS") == "1" and shutil.which("blender"),
                     "Set RIG_AUDIT_RUN_BLENDER_TESTS=1 for real CPU Blender fixture audits")
class RigAuditBlenderTests(unittest.TestCase):
    def test_analytical_rigid_skin_is_preserved_and_wrong_joint_skin_is_measurably_bad(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            good = fixture_glb(root / "good.glb")
            bad = fixture_glb(root / "bad.glb", wrong_joint=True)
            outputs = [audit.run_audit(path, root / "audits", render=False) for path in (good, bad)]
            good_report, bad_report = outputs
            self.assertFalse(good_report["base_asset"]["review_required"])
            self.assertFalse(bad_report["base_asset"]["review_required"])
            self.assertFalse(good_report["deformation"]["review_required"])
            self.assertTrue(bad_report["deformation"]["review_required"])
            # Neither two-joint fixture is certified as a complete humanoid.
            self.assertEqual(good_report["deformation"]["coverage"]["status"], "limited")
            self.assertFalse(good_report["gate"]["passed"])
            for result, expected in ((good_report, False), (bad_report, True)):
                samples = json.loads((Path(result["job_dir"]) / "pose_samples.json").read_text())["frames"]
                self.assertEqual(len(samples), 13)
                self.assertEqual([frame["frame"] for frame in samples], list(range(1, 14)))
                ratios = [mesh["edge_ratio_max"] for frame in samples for mesh in frame["meshes"]]
                if expected:
                    self.assertGreater(max(ratios), 2.)
                    self.assertTrue(result["deformation"]["offending_regions"])
                else:
                    self.assertLess(max(abs(ratio - 1.) for ratio in ratios), 1.e-5)
                self.assertEqual(audit.sha256(good if not expected else bad), result["input"]["sha256"])


if __name__ == "__main__":
    unittest.main()
