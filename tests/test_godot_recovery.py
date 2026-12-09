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
    def test_old_capture_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);folder=root/"capture";(folder/"frames").mkdir(parents=True)
            (folder/"frames/frame_00000.png").write_bytes(b"old")
            forge.preserve_capture(root,folder,("frames",))
            self.assertFalse((folder/"frames").exists())
            self.assertEqual(len(list((root/"capture-backups").rglob("frame_00000.png"))),1)

if __name__=="__main__":
    unittest.main()
