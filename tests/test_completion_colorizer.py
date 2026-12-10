import copy
import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"forge"))
import completion_colorizer as c

def palette():
    return {"action":"Track mechanical evidence","role":"Rig completion colorizer",
            "objective":"Identify missing mechanical interfaces and measured evidence coverage.",
            "stops":[{"percent":0,"color":"#64748b","label":"Waiting"},
                     {"percent":40,"color":"#60a5fa","label":"Design"},
                     {"percent":75,"color":"#f59e0b","label":"Review"},
                     {"percent":100,"color":"#22c55e","label":"Complete"}],
            "feedback_prompt":"Read actual evidence and advise the next specialist about missing requirements.",
            "range_rationale":"Use separate phases of planning and review."}

class Tests(unittest.TestCase):
    def test_range_and_interpolation(self):
        p=palette(); c.validate_policy(p)
        self.assertEqual(c.gradient(0,p),"#64748b")
        self.assertEqual(c.gradient(100,p),"#22c55e")
        self.assertNotEqual(c.gradient(20,p),c.gradient(0,p))
        self.assertEqual(c.gradient(None,p),c.STATE_COLORS["pending"])
        for value in (-1,101,float("nan"),True):
            with self.assertRaises(ValueError):c.gradient(value,p)
    def test_bad_stops_and_reserved_colors(self):
        for mutation in (lambda p:p["stops"][0].update(percent=1),
                         lambda p:p["stops"][1].update(percent=0),
                         lambda p:p["stops"][2].update(percent=44),
                         lambda p:p["stops"][1].update(color="#22c55e"),
                         lambda p:p["stops"][1].update(color="#ef4444"),
                         lambda p:p["stops"][2].update(color="bad"),
                         lambda p:p["stops"][-1].update(color="#ffffff")):
            p=palette();mutation(p)
            with self.assertRaises(ValueError):c.validate_policy(p)
    def test_status_overrides_gradient(self):
        p=palette()
        self.assertEqual(c.color(95,"failed",p),"#ef4444")
        self.assertEqual(c.color(95,"blocked",p),"#c084fc")
        self.assertEqual(c.color(50,"running",p),"#38bdf8")
    def test_feedback_rejects_unknown_or_duplicate_target(self):
        f={"focus":[{"target":"axle","reason":"Missing actual evidence","advice":"Check actual clearance."}],"summary":"Focus on missing evidence."}
        c.validate_feedback(f,["axle"])
        with self.assertRaises(ValueError):c.validate_feedback(f,["rim"])
        f["focus"].append(copy.deepcopy(f["focus"][0]))
        with self.assertRaises(ValueError):c.validate_feedback(f,["axle"])
    def test_projection_preserves_gate_counts_and_inherits_branch_state(self):
        node={"id":"root","parent":"","kind":"specialist","state":"authored","passed":1,"total":2,"percent":50,
              "branch_passed":2,"branch_total":4,"branch_percent":50,"branch_state":"blocked"}
        snapshot={"stage":"rig","passed":3,"total":7,"percent":42.9,"reviewed":False,"nodes":[node]}
        view=c.projection(snapshot,palette())
        self.assertEqual(view["passed"],3)
        self.assertEqual(view["nodes"][0]["branch_color"],"#c084fc")
        self.assertNotIn("color",node)
        self.assertEqual(view["nodes"][0]["branch_percent"],50)
    def test_board_receipt_bound_to_evidence(self):
        p=palette()
        report={"world":"demo","completion":{"percent":50},"modules":{"rig":{"percent":50}},
                "tasks":[{"id":"wheel","module":"rig","subject":"bike","state":"pending","depends":[]}]}
        receipt=c.board_receipt(report,p,{"focus":[],"summary":"Need evidence."})
        self.assertEqual(receipt["basis_sha256"],c.digest(c.board_basis(report)))
        self.assertEqual(receipt["module_colors"]["rig"],c.gradient(50,p))
        report["tasks"][0]["state"]="passed"
        self.assertNotEqual(receipt["basis_sha256"],c.digest(c.board_basis(report)))
        self.assertEqual(c.board_targets(report),["@workflow"])

if __name__=="__main__":unittest.main()
