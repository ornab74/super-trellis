"""Data validation and optional real Blender integration for Motion Studio."""
import copy
import json
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "forge"))
import motion_studio as studio


BVH = """HIERARCHY
ROOT Hips {
 OFFSET 0 1 0
 CHANNELS 6 Xposition Yposition Zposition Zrotation Xrotation Yrotation
 JOINT Spine {
  OFFSET 0 .12 0
  CHANNELS 3 Zrotation Xrotation Yrotation
  JOINT Head {
   OFFSET 0 .6 0
   CHANNELS 3 Zrotation Xrotation Yrotation
   End Site { OFFSET 0 .2 0 }
  }
 }
}
MOTION
Frames: 2
Frame Time: 0.0416666667
0 1 0 0 0 0 0 0 0 0 0 0
0 1 .05 0 5 0 0 0 0 0 0 0
"""


def glb_metadata():
    return {"asset": {"version": "2.0"}, "accessors": [{"count": 3}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "JOINTS_0": 0, "WEIGHTS_0": 0}}]}],
            "skins": [{"joints": [0, 1, 2]}], "nodes": [{}, {}, {}],
            "animations": [{"name": "fixture", "channels": [{"target": {"node": 0, "path": "rotation"}}]}]}


def write_metadata_glb(path, document):
    # These small containers test metadata inspection; Blender integration below
    # validates genuine geometry, weights and exported animation instead.
    payload = json.dumps(document).encode("utf-8")
    payload += b" " * ((-len(payload)) % 4)
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, 20 + len(payload)) +
                     struct.pack("<II", len(payload), 0x4E4F534A) + payload)
    return path


class MotionStudioDataTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)

    def tearDown(self):
        self.directory.cleanup()

    def bvh(self, value=BVH):
        path = self.root / "motion.bvh"
        path.write_text(value, encoding="utf-8")
        return path

    def test_bvh_preserves_channel_order_and_samples(self):
        parsed = studio.parse_bvh(self.bvh())
        self.assertEqual(parsed["channel_count"], 12)
        self.assertEqual(parsed["frame_count"], 2)
        self.assertEqual(parsed["nodes"][0]["channels"][-3:], ["Zrotation", "Xrotation", "Yrotation"])
        self.assertEqual(parsed["frames"][1][2], .05)
        self.assertEqual(parsed["nodes"][2]["parent"], "Spine")

    def test_bvh_rejects_nonfinite_and_inconsistent_data(self):
        for value in (BVH.replace("0 1 .05", "0 nan .05"),
                      BVH.replace("Frames: 2", "Frames: 3"),
                      BVH.replace("0.0416666667", "0"),
                      BVH.replace("JOINT Head", "JOINT Hips"),
                      BVH.replace("Zrotation Xrotation Yrotation", "Xrotation Xrotation Yrotation")):
            with self.subTest(value=value[-80:]), self.assertRaises(ValueError):
                studio.parse_bvh(self.bvh(value))

    def test_bvh_rejects_declared_excess_before_parsing_samples(self):
        with self.assertRaisesRegex(ValueError, "20,000"):
            studio.parse_bvh(self.bvh(BVH.replace("Frames: 2", "Frames: 20001")))

    def test_mapping_aliases_are_target_to_source(self):
        parsed = studio.parse_bvh(self.bvh())
        self.assertEqual(studio.bone_mapping(parsed["nodes"]), {"hips": "Hips", "spine": "Spine", "head": "Head"})
        nodes = copy.deepcopy(parsed["nodes"])
        for node in nodes:
            node["name"] = "mixamorig:" + node["name"]
            if node["parent"]:
                node["parent"] = "mixamorig:" + node["parent"]
        self.assertEqual(studio.bone_mapping(nodes)["hips"], "mixamorig:Hips")

    def test_mapping_rejects_unknown_names_and_nonroot_hips(self):
        nodes = studio.parse_bvh(self.bvh())["nodes"]
        for mapping in ({"hips": "Missing", "spine": "Spine", "head": "Head"},
                        {"hips": "Spine", "spine": "Hips", "head": "Head"},
                        {"hips": "Hips", "spine": "Spine", "finger": "Head"},
                        {"hips": "Hips"}):
            with self.subTest(mapping=mapping), self.assertRaises(ValueError):
                studio.bone_mapping(nodes, mapping)

    def test_glb_inspection_requires_real_skin_metadata(self):
        path = write_metadata_glb(self.root / "character.glb", glb_metadata())
        info = studio.inspect_glb(path, require_animation=True)
        self.assertEqual((info["vertices"], info["max_skin_joints"], info["animation_channels"]), (3, 3, 1))
        document = glb_metadata()
        document["meshes"][0]["primitives"][0]["attributes"].pop("WEIGHTS_0")
        write_metadata_glb(path, document)
        with self.assertRaisesRegex(RuntimeError, "skin"):
            studio.inspect_glb(path, require_animation=True)

    def test_glb_rejects_external_resources_and_duplicate_channels(self):
        document = glb_metadata()
        document["images"] = [{"uri": "outside.png"}]
        path = write_metadata_glb(self.root / "character.glb", document)
        with self.assertRaisesRegex(ValueError, "external"):
            studio.inspect_glb(path)
        document = glb_metadata()
        document["animations"][0]["channels"] *= 2
        write_metadata_glb(path, document)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            studio.inspect_glb(path)

    def test_glb_rejects_size_disagreement_and_excess_vertices(self):
        path = write_metadata_glb(self.root / "character.glb", glb_metadata())
        path.write_bytes(path.read_bytes() + b"trailing")
        with self.assertRaisesRegex(ValueError, "complete"):
            studio.inspect_glb(path)
        document = glb_metadata()
        document["accessors"][0]["count"] = studio.MAX_VERTICES + 1
        write_metadata_glb(path, document)
        with self.assertRaisesRegex(ValueError, "vertices"):
            studio.inspect_glb(path)

    def test_settings_are_bounded(self):
        options = dict(mode="demo", motion="walk", duration=4, fps=12, width=640, height=480, seed=42)
        self.assertEqual(studio.validate_settings(**options), 48)
        for key, value in (("duration", float("inf")), ("duration", 11), ("fps", 120),
                           ("width", 641), ("height", 1000), ("seed", -1), ("motion", "mocap")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                studio.validate_settings(**{**options, key: value})

    def test_invalid_modes_fail_before_binary_lookup_or_directory_creation(self):
        output = self.root / "uncreated"
        with mock.patch.object(studio, "_binary") as binary:
            for kwargs in ({"mode": "rig"}, {"mode": "retarget"}, {"mode": "demo", "bvh": "x.bvh"}):
                with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                    studio.run_job(output_root=output, **kwargs)
            binary.assert_not_called()
        self.assertFalse(output.exists())

    def test_job_isolated_and_failed_receipt_preserved(self):
        with mock.patch.object(studio, "_binary", return_value="/path/to/blender"), \
                mock.patch.object(studio, "_run", side_effect=RuntimeError("fixture process failure")) as run:
            for _ in range(2):
                with self.assertRaisesRegex(RuntimeError, "receipt and logs"):
                    studio.run_job(output_root=self.root, render=False, physics=False)
            jobs = list(self.root.glob("motion-*"))
            self.assertEqual(len(jobs), 2)
            for job in jobs:
                self.assertEqual(json.loads((job / "receipt.json").read_text())["status"], "failed")
            command = run.call_args.args[0]
            self.assertIn("--disable-autoexec", command)
            self.assertIn("--factory-startup", command)

    def test_parser_preserves_paths_with_spaces(self):
        args = studio.create_parser().parse_args(["retarget", "--output-root", "output path", "--bvh", "motion path.bvh", "--no-render"])
        self.assertEqual(args.output_root, Path("output path"))
        self.assertEqual(args.bvh, Path("motion path.bvh"))
        self.assertFalse(args.render)


@unittest.skipUnless(os.environ.get("MOTION_STUDIO_RUN_BLENDER_TESTS") == "1" and shutil.which("blender"),
                     "Set MOTION_STUDIO_RUN_BLENDER_TESTS=1 to run real Blender CPU integration")
class MotionStudioBlenderTests(unittest.TestCase):
    def test_actual_armature_skin_animation_and_bullet_export(self):
        with tempfile.TemporaryDirectory() as directory:
            receipt = studio.run_job(output_root=directory, duration=2, fps=12, render=False, physics=True)
            self.assertEqual(receipt["status"], "completed")
            self.assertEqual(receipt["glb_validation"]["max_skin_joints"], 17)
            self.assertEqual(receipt["glb_validation"]["animation_channels"], 51)
            document = studio.glb_document(Path(receipt["job_dir"]) / "character.glb")
            for animation in document["animations"]:
                for sampler in animation["samplers"]:
                    accessor = document["accessors"][sampler["input"]]
                    self.assertEqual(accessor["min"], [0.0])
                    self.assertAlmostEqual(accessor["max"][0], 23 / 12, places=5)
            self.assertEqual(receipt["blender"]["rig"]["weight_sum_range"], [1.0, 1.0])
            self.assertGreater(receipt["blender"]["physics"]["sphere_drop_m"], .3)
            self.assertTrue((Path(receipt["job_dir"]) / "scene.blend").is_file())


if __name__ == "__main__":
    unittest.main()
