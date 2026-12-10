import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"forge"))
import quantum_entropy as q

SIG="0123456789abcdef"

def program(signature=SIG):
    a0,a1,a2=q.signature_angles(signature)
    code=f'''import json
import numpy as np
import pennylane as qml

REQUEST_SIG = "{signature}"
WIRES = 3
PROBE_PHASE = 0.12

dev = qml.device("default.qubit", wires=WIRES, shots=None)

@qml.qnode(dev)
def circuit(phase):
    qml.Hadamard(wires=0)
    qml.RY({a0!r}, wires=0)
    qml.RX({a1!r} + phase * 0.11, wires=1)
    qml.RZ({a2!r} + phase * 0.05, wires=2)
    qml.CNOT(wires=[0, 1])
    qml.CZ(wires=[1, 2])
    qml.RY(0.42 + phase * 0.13, wires=2)
    return qml.probs(wires=[0, 1, 2])

base = circuit(0.0)
probe = circuit(PROBE_PHASE)
print(json.dumps({{"base_probabilities": np.asarray(base).tolist(), "probe_probabilities": np.asarray(probe).tolist()}}))
'''
    return {"request_signature":signature,"circuit_name":"rgb_world_circuit","wires":3,
        "rgb_semantics":{"red":"mechanical geometry and component fit",
                         "green":"motion interaction and control dependency",
                         "blue":"materials lighting and world presentation"},
        "circuit_intent":"Tie this generation to structural, interactive, and presentation dimensions using request-bound rotations, entanglement, and a counterfactual phase probe.",
        "phase_probe_delta":0.12,"entropy_target":0.78,"governor_mode":"balanced",
        "code":code,
        "design_notes":["Red carries generation-specific structural angle anchors.",
                        "Green couples interaction emphasis into the counterfactual phase.",
                        "Blue preserves presentation diversity while remaining entangled."]}

def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value),encoding="utf-8")

class Tests(unittest.TestCase):
    def test_generator_policy_is_long_structured_and_explicitly_executable(self):
        for tag in ("action","intent","task","rules","rgb_semantics","entropy_augmentation",
                    "validation_protocol","output_contract","execute"):
            self.assertIn(f"[{tag}]",q.GENERATOR_POLICY)
            self.assertIn(f"[/{tag}]",q.GENERATOR_POLICY)
        self.assertIn("ACTUAL Python/PennyLane source",q.GENERATOR_POLICY)
        self.assertIn("executed verbatim",q.GENERATOR_POLICY)

    def test_program_validator_accepts_only_bounded_exact_execution_surface(self):
        value=program()
        self.assertIs(q.validate_program(value,SIG),value)
        a0,a1,_=q.signature_angles(SIG)
        mutations=(
            lambda p:p.update(code=p["code"].replace("import json","import os")),
            lambda p:p.update(code=p["code"].replace(f'REQUEST_SIG = "{SIG}"','REQUEST_SIG = "wrong"')),
            lambda p:p.update(code=p["code"].replace('qml.CZ(wires=[1, 2])','open("/tmp/x","w")')),
            lambda p:p.update(code=p["code"].replace('qml.device("default.qubit"','qml.device("lightning.qubit"')),
            lambda p:p.update(code=p["code"].replace('shots=None','shots=100')),
            lambda p:p.update(code=p["code"].replace(repr(a0),"0.12345678").replace(repr(a1),"0.23456789")),
        )
        for mutate in mutations:
            bad=program();mutate(bad)
            with self.assertRaises(ValueError):q.validate_program(bad,SIG)

    def test_signature_anchors_change_with_generation_identity(self):
        self.assertNotEqual(q.signature_angles(SIG),q.signature_angles("fedcba9876543210"))
        source=program()["code"]
        self.assertGreaterEqual(sum(repr(x) in source for x in q.signature_angles(SIG)),2)

    def test_real_pennylane_execution_when_runtime_is_available(self):
        if not q.runtime_available():self.skipTest("Pinned PennyLane runtime unavailable")
        value=program()
        raw=q.execute_program(value["code"],value["wires"])
        self.assertEqual(len(raw["base_probabilities"]),8)
        self.assertAlmostEqual(sum(raw["base_probabilities"]),1.0,places=9)
        state=q.analyze(value,raw,"Build a detailed articulated motorcycle",1)
        self.assertEqual(state["schema"],q.VERSION)
        self.assertTrue(0<=state["entropy"]["normalized"]<=1)
        self.assertTrue(0<=state["counterfactual"]["jensen_shannon_bits"]<=1)
        self.assertEqual(set(state["rgb"]),{"red","green","blue"})

    def test_sampling_governor_remains_bounded_and_review_is_conservative(self):
        state={"entropy":{"normalized":0.9},"counterfactual":{"jensen_shannon_bits":0.01},
               "governor":{"mode":"explore"}}
        creative=q.sampling("advanced_art_direction",0,state)
        review=q.sampling("agent_qa",0,state)
        self.assertGreater(creative["temperature"],review["temperature"])
        self.assertLessEqual(creative["temperature"],0.34)
        self.assertLessEqual(review["temperature"],0.18)

    def test_cached_model_program_is_reexecuted_each_invocation(self):
        calls={"model":0,"execute":0}
        def request(policy,user,schema,**kwargs):
            calls["model"]+=1
            signature=json.loads(user)["request_signature"]
            value=program(signature)
            kwargs["semantic"](value)
            return value
        def execute(code,wires):
            calls["execute"]+=1
            return {"base_probabilities":[.125]*8,"probe_probabilities":[.125]*8}
        with tempfile.TemporaryDirectory() as temp,patch.object(q,"execute_program",side_effect=execute),patch.dict(os.environ,{"TRELLIS_RUN_ID":"tx-test-run"}):
            audit=Path(temp)/"world-audit.json"
            one=q.prepare(user=json.dumps({"brief":"build an original world"}),stage="world_layout",profile="deep",
                          request=request,write=write,audit_path=audit)
            two=q.prepare(user=json.dumps({"brief":"build an original world"}),stage="world_layout",profile="deep",
                          request=request,write=write,audit_path=audit)
            self.assertEqual(calls,{"model":1,"execute":2})
            self.assertEqual(one["quantum_state_sig"],two["quantum_state_sig"])
            self.assertEqual(two["execution_count"],2)
            receipt=json.loads(audit.with_suffix(".quantum.json").read_text())
            self.assertEqual(receipt["execution_count"],2)
            source=audit.with_suffix(".quantum.json").with_name("world-audit.quantum-generated.py")
            self.assertEqual(source.read_text(),receipt["program"]["code"])

if __name__=="__main__":unittest.main()
