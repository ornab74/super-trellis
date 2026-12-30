"""Exported-sample checks plus opt-in real CPU Blender/Godot action tests."""
import copy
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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "forge"))
import animation_library as library
import game_starter


def write_glb(path, document, binary):
    raw = json.dumps(document, allow_nan=False).encode()
    raw += b" " * ((-len(raw)) % 4)
    binary += b"\x00" * ((-len(binary)) % 4)
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, 28 + len(raw) + len(binary))
                     + struct.pack("<II", len(raw), 0x4E4F534A) + raw
                     + struct.pack("<II", len(binary), 0x004E4942) + binary)
    return path


def sampled_fixture(path, mutate=None):
    """Small actual accessor samples; not a claim of renderable fixture geometry."""
    document = {"asset": {"version": "2.0"}, "nodes": [{"name": name} for name in ("hips", "spine", "head")],
                "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "JOINTS_0": 0, "WEIGHTS_0": 0}}]}],
                "skins": [{"joints": [0, 1, 2]}], "buffers": [], "bufferViews": [], "accessors": [], "animations": []}
    binary = bytearray()
    def accessor(rows, kind):
        flat = [value for row in rows for value in row]
        data = struct.pack("<" + "f" * len(flat), *flat)
        index = len(document["accessors"])
        document["bufferViews"].append({"buffer": 0, "byteOffset": len(binary), "byteLength": len(data)})
        document["accessors"].append({"bufferView": index, "componentType": 5126, "count": len(rows), "type": kind})
        binary.extend(data)
        return index
    accessor([(0., 0., 0.)] * 3, "VEC3")
    times = accessor([(value,) for value in (0., .25, .5, .75, 1.)], "SCALAR")
    for name in library.CLIPS:
        animation = {"name": name, "samplers": [], "channels": []}
        for bone in range(3):
            angles = [0., .1 * (bone + 1), 0., -.1 * (bone + 1), 0.]
            if mutate:
                angles = mutate(name, bone, angles)
            rotations = [(0., 0., math.sin(value / 2), math.cos(value / 2)) for value in angles]
            output = accessor(rotations, "VEC4")
            animation["samplers"].append({"input": times, "output": output, "interpolation": "LINEAR"})
            animation["channels"].append({"sampler": bone, "target": {"node": bone, "path": "rotation"}})
        output = accessor([(0., 1., 0.)] * 5, "VEC3")
        animation["samplers"].append({"input": times, "output": output})
        animation["channels"].append({"sampler": 3, "target": {"node": 0, "path": "translation"}})
        document["animations"].append(animation)
    document["buffers"] = [{"byteLength": len(binary)}]
    write_glb(path, document, bytes(binary))
    return document, bytes(binary)


class LibraryDataTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def test_clip_specs_include_complete_cycle_endpoint_and_one_shot_jump(self):
        specs = library.clip_specs(24)
        self.assertEqual({name: item["key_samples"] for name, item in specs.items()},
                         {"idle": 49, "walk": 25, "run": 17, "jump": 18})
        self.assertEqual([name for name, item in specs.items() if item["loop"]], ["idle", "walk", "run"])
        for item in specs.values():
            self.assertAlmostEqual((item["frame_end"] - item["frame_start"]) / 24, item["duration_s"])
            self.assertEqual(item["root_motion"], "in_place")
        for fps in (0, 11, 61, 24.5, True):
            with self.assertRaises(ValueError):
                library.clip_specs(fps)

    def test_exported_samples_have_actual_motion_and_measured_seams(self):
        path = self.root / "sample.glb"
        sampled_fixture(path)
        result = library.validate_library(path)
        self.assertEqual(result["status"], "passed")
        self.assertEqual(set(result["clips"]), set(library.CLIPS))
        for name, clip in result["clips"].items():
            self.assertEqual(clip["animated_rotation_channels"], 3)
            self.assertGreater(clip["maximum_rotation_excursion_rad"], .25)
            self.assertEqual(clip["measured_root_speed_m_s"], 0)
            if name in library.LOOP_CLIPS:
                self.assertLess(clip["angular_velocity_seam_error_rad_s"], 1e-5)

    def test_wrong_pose_endpoint_and_wrong_velocity_seam_are_rejected(self):
        for index, message in ((4, "loop pose"), (3, "velocity seam")):
            def mutate(name, bone, values):
                if name == "walk" and bone == 0:
                    values[index] += .2
                return values
            path = self.root / "invalid.glb"
            sampled_fixture(path, mutate)
            with self.assertRaisesRegex(ValueError, message):
                library.validate_library(path)

    def test_jump_is_not_required_to_close_a_loop_velocity_seam(self):
        path = self.root / "jump.glb"
        def mutate(name, bone, values):
            if name == "jump":
                values[-1] += .2
            return values
        sampled_fixture(path, mutate)
        result = library.validate_library(path)
        self.assertFalse(result["clips"]["jump"]["loop"])
        self.assertGreater(result["clips"]["jump"]["rotation_endpoint_error_rad"], .1)

    def test_static_tracks_cannot_pass_as_an_action_library(self):
        path = self.root / "static.glb"
        sampled_fixture(path, lambda *_: [0.] * 5)
        with self.assertRaisesRegex(ValueError, "substantive"):
            library.validate_library(path)

    def test_duplicate_channels_or_missing_clip_are_rejected(self):
        path = self.root / "bad.glb"
        document, binary = sampled_fixture(path)
        duplicate = copy.deepcopy(document)
        duplicate["animations"][0]["channels"].append(duplicate["animations"][0]["channels"][0])
        write_glb(path, duplicate, binary)
        with self.assertRaisesRegex(ValueError, "duplicate|Duplicate"):
            library.validate_library(path)
        document["animations"].pop()
        write_glb(path, document, binary)
        with self.assertRaisesRegex(ValueError, "exactly"):
            library.validate_library(path)

    def test_metadata_embedding_preserves_binary_samples_and_labels_speed_hints(self):
        path = self.root / "library.glb"
        _, binary = sampled_fixture(path)
        library._embed_metadata(path, library.clip_specs(24))
        document, after, _ = library._load_container(path)
        self.assertEqual(after, binary)
        meta = document["asset"]["extras"]["trellis_action_library"]
        self.assertEqual(meta["clips"]["walk"]["authored_speed_hint_m_s"], 1.4)
        self.assertEqual(library.validate_library(path)["clips"]["walk"]["measured_root_speed_m_s"], 0)

    def test_noncanonical_rig_fails_before_creating_an_output_job(self):
        source = self.root / "arbitrary.glb"
        sampled_fixture(source)
        with self.assertRaisesRegex(ValueError, "canonical"):
            library.run_library(input_glb=source, output_root=self.root / "out")
        self.assertFalse((self.root / "out").exists())

    def test_missing_blender_and_invalid_settings_fail_before_work(self):
        with mock.patch.object(library.shutil, "which", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "Blender"):
                library.run_library(output_root=self.root / "out")
        with self.assertRaises(ValueError):
            library.run_library(output_root=self.root / "out", seed=-1)
        self.assertFalse((self.root / "out").exists())

    def test_failed_worker_keeps_an_honest_failure_manifest(self):
        with mock.patch.object(library.shutil, "which", return_value="/fixture/blender"), \
                mock.patch.object(library.subprocess, "run", return_value=mock.Mock(returncode=1)):
            with self.assertRaisesRegex(RuntimeError, "Action library failed"):
                library.run_library(output_root=self.root / "out")
        manifests = list((self.root / "out").glob("actions-*/manifest.json"))
        self.assertEqual(len(manifests), 1)
        receipt = json.loads(manifests[0].read_text())
        self.assertEqual(receipt["status"], "failed")
        self.assertIn("Blender action export failed", receipt["error"])


@unittest.skipUnless(os.environ.get("MOTION_STUDIO_RUN_BLENDER_TESTS") == "1" and shutil.which("blender"),
                     "Set MOTION_STUDIO_RUN_BLENDER_TESTS=1 for real CPU Blender action exports")
class LibraryIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temporary.name)
        cls.result = library.run_library(output_root=cls.root / "demo", fps=24)

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def test_real_blender_exports_four_distinct_animated_clips(self):
        self.assertEqual(self.result["status"], "completed")
        self.assertEqual(self.result["validation"]["skin"]["animations"], 4)
        self.assertEqual(self.result["validation"]["skin"]["max_skin_joints"], 17)
        for name in library.LOOP_CLIPS:
            measured = self.result["validation"]["clips"][name]
            self.assertLess(measured["rotation_endpoint_error_rad"], 1e-4)
            self.assertLess(measured["angular_velocity_seam_error_rad_s"], .005)
            self.assertEqual(measured["measured_root_speed_m_s"], 0)

    def test_canonical_input_is_preserved_while_its_copied_animation_is_replaced(self):
        source = Path(self.result["character"])
        before = library.sha256(source)
        result = library.run_library(input_glb=source, output_root=self.root / "copied", fps=24)
        self.assertEqual(library.sha256(source), before)
        self.assertEqual(result["source"]["sha256"], before)
        self.assertEqual(library.sha256(Path(result["job_dir"]) / "source.glb"), before)
        self.assertLess(result["worker"]["rig"]["max_rest_head_error_m"], .005)
        self.assertLess(result["worker"]["rig"]["max_rest_axis_error_rad"], .01)

    def test_changed_rest_proportions_are_rejected_by_real_blender(self):
        document, binary, _ = library._load_container(self.result["character"])
        root = next(node for node in document["nodes"] if node.get("name") == "hips")
        root["translation"][1] += .3
        source = write_glb(self.root / "wrong-rest.glb", document, binary)
        with self.assertRaisesRegex(RuntimeError, "Blender action export failed"):
            library.run_library(input_glb=source, output_root=self.root / "rejected")
        log = next((self.root / "rejected").glob("actions-*/blender.log")).read_text()
        self.assertIn("Rest proportions/axes differ", log)

    def test_real_godot_checks_selected_clips_bone_motion_and_transitions(self):
        binary = os.environ.get("TRELLIS_GODOT_TEST_BIN") or shutil.which("godot") or shutil.which("godot4")
        if not binary:
            self.skipTest("Set TRELLIS_GODOT_TEST_BIN to an existing Godot 4 executable")
        result = game_starter.create_project(input_glb=self.result["character"], output_root=self.root / "game",
                                            godot_bin=binary)
        report = result["validation"]
        self.assertTrue(report["passed"])
        self.assertTrue(report["action_library_enabled"])
        self.assertEqual([row["to"] for row in report["action_transitions"]], ["idle", "walk", "run", "jump", "landing", "idle"])
        for state in ("idle", "walk", "run", "jump", "landing"):
            expected = "idle" if state == "landing" else state
            self.assertIn(expected, report["state_observed_clips"][state])
            self.assertGreater(report["state_bone_pose_delta_rad"][state], .01)
        self.assertGreaterEqual(report["blended_transitions"], 4)
        self.assertLess(report["max_blend_bone_step_rad"], .45)
        self.assertGreater(report["max_jump_height_m"], .7)

    def test_explicit_single_clip_keeps_the_real_compatibility_path(self):
        binary = os.environ.get("TRELLIS_GODOT_TEST_BIN") or shutil.which("godot") or shutil.which("godot4")
        if not binary:
            self.skipTest("Set TRELLIS_GODOT_TEST_BIN to an existing Godot 4 executable")
        result = game_starter.create_project(input_glb=self.result["character"], output_root=self.root / "single",
                                            clip="walk", godot_bin=binary)
        self.assertTrue(result["validation"]["passed"])
        self.assertFalse(result["validation"]["action_library_enabled"])
        self.assertEqual(result["validation"]["clip"], "walk")


if __name__ == "__main__":
    unittest.main()
