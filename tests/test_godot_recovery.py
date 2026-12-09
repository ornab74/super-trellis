"""Offline tests for the render recovery contract (no GPU/Godot required)."""
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"forge"))
import trellis_forge as forge

class RecoveryTests(unittest.TestCase):
    def test_error_detection(self):
        self.assertTrue(forge.render_failure("SCRIPT ERROR: Parse Error: bad type"))
        self.assertTrue(forge.render_failure("ERROR: Parent node is busy adding/removing children"))
        self.assertFalse(forge.render_failure("WARNING: All audio drivers failed"))
    def test_template_fixes(self):
        self.assertIn("var depth: float",forge.GODOT_SCRIPTS["world.gd"])
        self.assertIn('get_tree().call_deferred("change_scene_to_file", "res://Main.tscn")',forge.CINEMATIC_MENU_GD)
    def test_preserve_assets_and_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);world=root/"worlds/demo";scripts=world/"godot/scripts"
            scripts.mkdir(parents=True)
            (world/"world.json").write_text("{}")
            asset=world/"godot/assets/hero.glb";asset.parent.mkdir();asset.write_bytes(b"original")
            for name in (*forge.GODOT_SCRIPTS,"cinematic_menu.gd"):(scripts/name).write_text("old")
            report=forge.refresh_generated_scripts(root,world)
            self.assertEqual(report["status"],"repaired")
            self.assertEqual(asset.read_bytes(),b"original")
            self.assertEqual((Path(report["backup"])/"world.gd").read_text(),"old")
            self.assertEqual(forge.refresh_generated_scripts(root,world)["status"],"already_current")
    def test_model_fit_and_camera_contract(self):
        fit=forge.GODOT_SCRIPTS["asset_fit.gd"]
        world=forge.GODOT_SCRIPTS["world.gd"]
        actor=forge.GODOT_SCRIPTS["actor.gd"]
        self.assertIn("local * mesh_node.get_aabb()",fit)
        self.assertIn("bottom - box.position.y * factor",fit)
        self.assertIn("FIT.attach(self, instance, target",actor)
        self.assertIn("_update_follow_camera()",world)
        self.assertNotIn("camera.global_position.lerp(preferred",world)
        self.assertIn("ambient_light_sky_contribution = 0.0",world)
        self.assertIn("FORGE_HERO_FRAME ",world)
        self.assertTrue(forge.render_failure("FORGE_VISIBILITY_ERROR: too small"))
        self.assertIn('cards[i].rotation.y +=',forge.CINEMATIC_MENU_GD)
    def test_add_new_fit_script_to_old_world(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);world=root/"worlds/demo";scripts=world/"godot/scripts"
            scripts.mkdir(parents=True)
            (world/"world.json").write_text("{}")
            for name in ("actor.gd","entity.gd","world.gd","cinematic_menu.gd"):
                (scripts/name).write_text("old")
            report=forge.refresh_generated_scripts(root,world)
            self.assertIn("asset_fit.gd",report["changed"])
            self.assertEqual((scripts/"asset_fit.gd").read_text(),forge.GODOT_SCRIPTS["asset_fit.gd"])
            self.assertFalse((Path(report["backup"])/"asset_fit.gd").exists())
    def test_street_and_joint_contract(self):
        street=forge.GODOT_SCRIPTS["street_kit.gd"]
        rig=forge.GODOT_SCRIPTS["wheel_rig.gd"]
        actor=forge.GODOT_SCRIPTS["actor.gd"]
        self.assertIn("_stop_sign(",street)
        self.assertIn("FORGE_SIGNAL_INTERSECTION",street)
        self.assertIn("_window_batch(",street)
        self.assertIn("front_steer.is_ancestor_of(front_wheel)",rig)
        self.assertIn("Basis(Vector3.RIGHT,front_angle)",rig)
        self.assertIn("Basis(Vector3.UP,steering)",rig)
        self.assertIn("unrigged_neural_mesh",actor)
        self.assertIn("wheel_rig.advance(moved",actor)
        self.assertIn("preview_time += delta",actor)
    def test_street_kit_migrates_existing_world(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);world=root/"worlds/demo";folder=world/"godot/scripts"
            folder.mkdir(parents=True)
            (world/"world.json").write_text("{}")
            for name in ("actor.gd","entity.gd","world.gd","cinematic_menu.gd","asset_fit.gd"):
                (folder/name).write_text("old")
            report=forge.refresh_generated_scripts(root,world)
            for name in ("street_kit.gd","wheel_rig.gd"):
                self.assertIn(name,report["changed"])
                self.assertEqual((folder/name).read_text(),forge.GODOT_SCRIPTS[name])
    def test_old_capture_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);folder=root/"capture";(folder/"frames").mkdir(parents=True)
            (folder/"frames/frame_00000.png").write_bytes(b"old")
            forge.preserve_capture(root,folder,("frames",))
            self.assertFalse((folder/"frames").exists())
            self.assertEqual(len(list((root/"capture-backups").rglob("frame_00000.png"))),1)

if __name__=="__main__":
    unittest.main()
