"""Offline tests for the Muse Agent data/compiler boundary."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"forge"))
import agent_contract as c
import agent_studio as a
import muse_engine as e

ASSET={"id":"motorcycle","label":"Sport motorcycle","category":"vehicle","purpose":"Ride with functional steering and lights in a motorcycle component laboratory.","slots":2,"priority":"hero","strategy":"rigid"}

def node(id,parent,mesh,driver,pivot,orientation="none",axis="y"):
    return {"id":id,"parent":parent,"mesh":mesh,"driver":driver,"pivot":pivot,"center":list(pivot),
            "extent":[.25,.35,.3],"orientation":orientation,"axis":axis}

def graph():
    return {"size_m":[.85,1.3,2.2],"strategy":"rigid","meshes":[
        {"id":"body","label":"Chassis","kind":"mesh","detail":"hero","prompt":"A complete isolated sport motorcycle chassis, tank, seat and engine, with no tires, no wheel, coherent proportions, clean studio illumination."},
        {"id":"wheel","label":"Wheel","kind":"mesh","detail":"standard","prompt":"One isolated motorcycle wheel with a narrow black tire and circular metal rim, visible axle and brake disc, coherent complete silhouette."}],
        "nodes":[node("frontwheel","frontsteer","wheel","spin",[0,.25,-.32],"wheel_x","x"),
                 node("body","","body","fixed",[0,.55,0]),node("frontsteer","","","steer",[0,.25,-.32]),
                 node("rearwheel","","wheel","spin",[0,.25,.32],"wheel_x","x")],
        "lights":[{"id":"head","parent":"body","position":[0,.65,-.45],"kind":"spot","mode":"headlight","color":"white","direction":"forward"},
                  {"id":"tail","parent":"body","position":[0,.55,.45],"kind":"omni","mode":"brake","color":"red","direction":"backward"}],
        "interactions":["Steer and roll the separate wheels"],"acceptance":["Verify front wheel follows steering","Verify independent rear wheel and brake light"],
        "limitations":["Rigid geometry; no suspension dynamics or full vehicle physics."]}

class AgentTests(unittest.TestCase):
    def test_valid_component_graph_and_parent_order(self):
        data=graph()
        e.check_schema(data,c.graph_schema(e,2))
        c.validate_graph(data,ASSET)
        ordered=[n["id"] for n in c.order_nodes(data["nodes"])]
        self.assertLess(ordered.index("frontsteer"),ordered.index("frontwheel"))

    def test_cycle_and_missing_parent(self):
        data=graph()
        data["nodes"][2]["parent"]="frontwheel"
        with self.assertRaises(ValueError):c.validate_graph(data,ASSET)
        data=graph()
        data["nodes"][0]["parent"]="missing"
        with self.assertRaises(ValueError):c.validate_graph(data,ASSET)

    def test_vehicle_needs_real_pivots_chassis_and_lights(self):
        for change in ("missing_light","unsteered","wrong_center","wrong_axis","same_body"):
            data=graph()
            if change=="missing_light":data["lights"].pop()
            elif change=="unsteered":data["nodes"][0]["parent"]="body";data["nodes"].pop(2)
            elif change=="wrong_center":data["nodes"][0]["center"]=[.2,.25,-.32]
            elif change=="wrong_axis":data["nodes"][0]["axis"]="z"
            else:data["nodes"][1]["mesh"]="wheel";data["meshes"].pop(0)
            with self.subTest(change=change),self.assertRaises(ValueError):
                c.validate_graph(data,ASSET)

    def test_budget_and_deferred_vehicle(self):
        data={"objects":[ASSET]}
        c.validate_manifest(data,2)
        with self.assertRaises(ValueError):c.validate_manifest(data,1)
        with self.assertRaises(ValueError):
            c.validate_manifest({"objects":[{**ASSET,"strategy":"static"}]},2)

    def test_bounded_subtree_repair_preserves_axle_center(self):
        original=graph()
        updated,view=c.apply_repair(original,ASSET,"neutral",
            {"action":"adjust_component","target":"frontsteer","adjustment":"raise"})
        before=original["nodes"][0]
        after=updated["nodes"][0]
        self.assertEqual(after["pivot"],after["center"])
        self.assertAlmostEqual(after["pivot"][1],before["pivot"][1]+.06)
        self.assertEqual(original["nodes"][0]["pivot"],[0,.25,-.32])
        self.assertEqual(view,"neutral")

    def test_invalid_repair_target_rejected(self):
        with self.assertRaises(ValueError):
            c.apply_repair(graph(),ASSET,"neutral",{"action":"adjust_component","target":"absent","adjustment":"raise"})

    def test_generation_budgets_and_profiles(self):
        self.assertEqual(c.generation_profile("ultra","hero"),(1536,4096,500000))
        self.assertEqual(c.generation_profile("ultra","repeated"),(1024,2048,50000))
        class Forge:
            @staticmethod
            def atomic_json(path,data):path.write_text(json.dumps(data))
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"journal.json"; state={}
            a.reserve(Forge,state,path,"generation_calls",2)
            state=json.loads(path.read_text())
            a.reserve(Forge,state,path,"generation_calls",2)
            with self.assertRaises(RuntimeError):
                a.reserve(Forge,json.loads(path.read_text()),path,"generation_calls",2)
            self.assertEqual(json.loads(path.read_text())["generation_calls"],2)

    def test_reusable_scene_source_and_graph(self):
        class Forge:
            GODOT_SCRIPTS={"asset_fit.gd":"extends RefCounted\n"}
            @staticmethod
            def atomic_json(path,data):path.write_text(json.dumps(data))
            @staticmethod
            def read_json(path,ceiling=0):return json.loads(path.read_text())
        with tempfile.TemporaryDirectory() as tmp:
            world=Path(tmp)
            row={"id":"motorcycle","label":"Motorcycle","graph":graph(),"presentation":"neutral"}
            project=a.compile_project(Forge,world,[row])
            self.assertIn('asset_id = "motorcycle"',(project/"scenes/agent/motorcycle.tscn").read_text())
            plan=json.loads((project/"agent-plan.json").read_text())
            self.assertEqual(plan["assets"][0]["scene"],"res://scenes/agent/motorcycle.tscn")
            self.assertIn("configured_ok=configure", (project/"scripts/agent_asset.gd").read_text())
            a.compile_project(Forge,world,[])
            self.assertFalse((project/"scenes/agent/motorcycle.tscn").exists())

if __name__=="__main__":unittest.main()
