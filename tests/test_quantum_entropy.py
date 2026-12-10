import json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"forge"))
import quantum_entropy as q

SIG="0123456789abcdef"
CODE='''import json
import numpy as np
import pennylane as qml
REQUEST_SIG = "0123456789abcdef"
WIRES = 3
dev = qml.device("default.qubit", wires=WIRES, shots=None)
@qml.qnode(dev)
def circuit(phase):
    qml.Hadamard(wires=0)
    qml.RY(0.31 + phase * 0.11, wires=0)
    qml.RX(0.73 + phase * 0.07, wires=1)
    qml.RZ(1.17 + phase * 0.05, wires=2)
    qml.CNOT(wires=[0, 1])
    qml.CZ(wires=[1, 2])
    qml.RY(0.42 + phase * 0.13, wires=2)
    return qml.probs(wires=[0, 1, 2])
base = circuit(0.0)
probe = circuit(0.61803398875)
print(json.dumps({"base_probabilities": np.asarray(base).tolist(), "probe_probabilities": np.asarray(probe).tolist()}))
'''
def program():
    return {"request_signature":SIG,"circuit_name":"rgb_world_circuit","wires":3,
        "rgb_semantics":{"r":"geometry structure","g":"motion interaction","b":"presentation atmosphere"},
        "circuit_intent":"A request-specific circuit connecting structural, motion, and presentation emphasis with a counterfactual phase probe.",
        "code":CODE,"design_notes":["R controls structural emphasis.","G controls interaction emphasis.","B controls presentation emphasis."]}
def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value),encoding="utf-8")

class Tests(unittest.TestCase):
    def test_structured_quantum_agent_contract(self):
        for tag in ("[action]","[task]","[intent]","[rules]","[quantum_design_protocol]","[output_contract]","[execute]"):self.assertIn(tag,q.AGENT_POLICY)
    def test_program_validator_accepts_bounded_pennylane(self):
        self.assertEqual(q.validate_program(program(),SIG),program())
        for mutation in (lambda p:p.update(code=p["code"].replace("import json","import os")),
                         lambda p:p.update(code=p["code"].replace('REQUEST_SIG = "0123456789abcdef"','REQUEST_SIG = "wrong"')),
                         lambda p:p.update(code=p["code"].replace('qml.CZ(wires=[1, 2])','open("/tmp/x","w")')),
                         lambda p:p.update(code=p["code"].replace('qml.device("default.qubit"','qml.device("braket.aws.qubit"')),
                         lambda p:p.update(code=p["code"].replace('dev = qml.device("default.qubit", wires=WIRES, shots=None)',
                            'dev = qml.device("default.qubit", wires=WIRES, shots=None)\nrogue = qml.device("lightning.qubit", wires=WIRES, shots=None)')),
                         lambda p:p.update(code=p["code"].replace('shots=None','shots=100'))):
            p=program();mutation(p)
            with self.assertRaises(ValueError):q.validate_program(p,SIG)
    def test_entropy_rgb_phase_and_sampling(self):
        raw={"base_probabilities":[.125]*8,"probe_probabilities":[.125]*8};state=q.analyze(program(),raw,"world_layout","deep","a"*64)
        self.assertEqual(state["shannon_entropy"]["bits"],3);self.assertEqual(state["shannon_entropy"]["normalized"],1)
        self.assertEqual(state["phase_probe"]["jensen_shannon_divergence"],0);self.assertAlmostEqual(state["rgb"]["r"]["marginal"],.5)
        self.assertGreater(q.sampling_params(state,"world_layout")["temperature"],q.sampling_params(state,"agent_qa")["temperature"])
    def test_cached_model_program_is_still_executed_each_invocation(self):
        calls={"model":0,"execute":0}
        def request(policy,user,schema,**kwargs):
            calls["model"]+=1;value=program();value["request_signature"]=json.loads(user)["request_signature"];value["code"]=value["code"].replace(SIG,value["request_signature"]);kwargs["semantic"](value);return value
        def execute(code,wires):calls["execute"]+=1;return {"base_probabilities":[.125]*8,"probe_probabilities":[.125]*8}
        with tempfile.TemporaryDirectory() as temp,patch.object(q,"execute_program",side_effect=execute):
            audit=Path(temp)/"world-audit.json"
            one=q.prepare(original_user="build an original world",stage="world_layout",profile="deep",request=request,validate=lambda v,s:None,write=write,audit_path=audit)
            two=q.prepare(original_user="build an original world",stage="world_layout",profile="deep",request=request,validate=lambda v,s:None,write=write,audit_path=audit)
            self.assertEqual(calls,{"model":1,"execute":2});self.assertEqual(one["quantum_state_sig"],two["quantum_state_sig"])
            self.assertEqual(json.loads(next(Path(temp).rglob("state.json")).read_text())["execution_count"],2)
    def test_enabled_explicit_disable(self):
        with patch.dict(os.environ,{"TRELLIS_QUANTUM_AUGMENT":"0"},clear=False):self.assertFalse(q.enabled("world_layout","deep"))
if __name__=="__main__":unittest.main()
