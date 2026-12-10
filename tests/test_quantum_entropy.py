import json,math,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"forge"))
import quantum_entropy as q

def spec():
    return {"circuit_name":"road_bike_rgb","intent":"Balance mechanical construction, motion and presentation diversity.",
            "depth":3,
            "channels":[{"channel":"red","focus":"mechanical geometry","weight":0.36},
                        {"channel":"green","focus":"motion interfaces","weight":0.34},
                        {"channel":"blue","focus":"night presentation","weight":0.30}],
            "layers":[
                {"red":{"rx":0.3,"ry":0.8,"rz":-0.2},"green":{"rx":-0.4,"ry":0.2,"rz":0.7},"blue":{"rx":0.5,"ry":-0.3,"rz":0.4},"entangler":"cnot_rg","coupling":0.0},
                {"red":{"rx":-0.7,"ry":0.4,"rz":0.2},"green":{"rx":0.6,"ry":-0.5,"rz":0.1},"blue":{"rx":0.2,"ry":0.9,"rz":-0.6},"entangler":"cry_gb","coupling":0.55},
                {"red":{"rx":0.25,"ry":-0.35,"rz":0.45},"green":{"rx":-0.2,"ry":0.75,"rz":-0.5},"blue":{"rx":0.65,"ry":0.15,"rz":0.3},"entangler":"cz_br","coupling":0.0}],
            "phase_probe_delta":0.12,"entropy_target":0.78,"governor_mode":"balanced"}

class Tests(unittest.TestCase):
    def test_generator_policy_uses_structured_contract(self):
        for tag in ("action","intent","task","rules","rgb_semantics","validation_protocol","output_contract","execute"):
            self.assertIn(f"[{tag}]",q.GENERATOR_POLICY)
            self.assertIn(f"[/{tag}]",q.GENERATOR_POLICY)
        self.assertIn("{quantum_state}",q.GENERATOR_POLICY)
    def test_spec_validation_and_original_request(self):
        value=spec();self.assertIs(q.validate_spec(value),value)
        self.assertEqual(q.extract_original_request(json.dumps({"asset":{"label":"wheel"},"brief":"Build an articulated bike"})),"Build an articulated bike")
        bad=spec();bad["channels"][1]["channel"]="red"
        with self.assertRaises(ValueError):q.validate_spec(bad)
        bad=spec();bad["depth"]=2
        with self.assertRaises(ValueError):q.validate_spec(bad)
        bad=spec();bad["layers"][0]["red"]["rx"]=float("nan")
        with self.assertRaises(ValueError):q.validate_spec(bad)
        bad=spec();bad["circuit_name"]="BAD NAME"
        with self.assertRaises(ValueError):q.validate_spec(bad)
    def test_sampling_governor_is_bounded(self):
        state={"entropy":{"normalized":0.9},"counterfactual":{"jensen_shannon_bits":0.01},"governor":{"mode":"explore"}}
        creative=q.sampling("advanced_art_direction",0,state)
        review=q.sampling("agent_qa",0,state)
        self.assertGreater(creative["temperature"],review["temperature"])
        self.assertLessEqual(creative["temperature"],0.34)
        self.assertGreaterEqual(review["top_k"],32)
    def test_rendered_script_is_trusted_template(self):
        text=q.render_script(spec(),"Build a bike")
        self.assertIn("qml.device('default.qubit'",text)
        self.assertIn("return qml.probs",text)
        self.assertIn("qml.CNOT(wires=[0, 1])",text)
        self.assertIn("qml.CRY(0.55, wires=[1, 2])",text)
        self.assertIn("phase_shift",text)
        self.assertNotIn("Build a bike",text)
    def test_pennylane_execution_when_available(self):
        try:import pennylane
        except ImportError:self.skipTest("PennyLane optional in CPU test environment")
        state=q.execute(spec(),"Build a detailed articulated motorcycle")
        self.assertEqual(state["schema"],q.VERSION)
        self.assertTrue(0<=state["entropy"]["normalized"]<=1)
        self.assertTrue(0<=state["counterfactual"]["jensen_shannon_bits"]<=1)
        self.assertEqual(set(state["rgb"]),{"red","green","blue"})
        self.assertEqual(len(state["top_basis"]),4)

if __name__=="__main__":unittest.main()
