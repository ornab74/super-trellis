"""Offline contracts for advanced production; does not claim GPU/Godot validation."""
import sys
import json
import tempfile
from unittest.mock import patch
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"forge"))
import advanced_studio as studio
import trellis_forge as forge

class AdvancedTests(unittest.TestCase):
    def test_fixed_pack_and_presets(self):
        plan=studio.reviewed_plan()
        studio.exact_roles(plan["assets"])
        self.assertEqual(len(studio.ROLES),10)
        self.assertEqual(len(studio.SURFACES),2)
        self.assertEqual(studio.profile("bike_body","ultra"),(1536,4096,500000))
        self.assertEqual(studio.profile("tower","ultra"),(1536,4096,100000))
        self.assertEqual(studio.profile("bike_wheel","ultra"),(1024,2048,50000))
    def test_reject_duplicate_role(self):
        plan=studio.reviewed_plan()["assets"]
        plan["assets"][1]["role"]=plan["assets"][0]["role"]
        with self.assertRaises(ValueError):
            studio.exact_roles(plan)
    def test_lot_clearance(self):
        for size in (48,64,160):
            rows=studio.lots(0,-1,size)
            self.assertEqual(len(rows),4)
            for row in rows:
                x,_,z=row["pos"];w,_,d=row["size"]
                self.assertGreater(abs(x)-w/2,7)
                self.assertGreater(abs(z)-d/2,7)
                self.assertLessEqual(abs(x)+w/2,size/2)
                self.assertLessEqual(abs(z)+d/2,size/2)
    def test_variant_and_rig_contract(self):
        self.assertEqual(studio.variant_slug("demo","ultra"),"demo-adv-ultra")
        with self.assertRaises(ValueError):
            studio.variant_slug("../demo","ultra")
        env=forge.GODOT_SCRIPTS["neural_environment.gd"]
        self.assertIn('front.add_child(front_wheel)',env)
        self.assertIn('rig.add_child(rear)',env)
        self.assertIn('ADVANCED.building(',forge.GODOT_SCRIPTS["world.gd"])
        self.assertIn('total_front_roll',forge.GODOT_SCRIPTS["wheel_rig.gd"])
        self.assertIn('ADVANCED.motorcycle(self)',forge.GODOT_SCRIPTS["actor.gd"])


    def test_reviewed_motion_presets(self):
        for values in studio.MOTION_PRESETS.values():
            self.assertTrue(.15<=values["lean_limit"]<=.5)
            self.assertTrue(.25<=values["steer_limit"]<=.6)
            self.assertTrue(3.<=values["burnout_slip"]<=10.)
            self.assertTrue(1.8<=values["camera_span"]<=2.2)

    def test_finalized_legacy_plan_never_replans(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);world=root/"worlds/demo"
            expected=studio.reviewed_plan()
            forge.atomic_json(world/"advanced/plan.json",{"schema":studio.SCHEMA,"planner":"muse","plan":expected})
            with patch.object(forge,"_muse_engine",side_effect=AssertionError("Must not replan")):
                actual=studio.plan(forge,root,world,"muse","ultra")
            self.assertEqual(actual,expected)

if __name__=="__main__":
    unittest.main()
