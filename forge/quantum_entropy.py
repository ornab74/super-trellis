"""Executable model-authored PennyLane RGB conditioning for Muse prompt diversity.

Muse writes the exact bounded circuit program. Trusted local Python validates that
source, executes that exact source in an isolated PennyLane interpreter, and derives
Shannon entropy/RGB/counterfactual metadata from the measured probabilities.
The resulting quantum_state is diversity conditioning, never factual evidence.
"""
from __future__ import annotations

import ast
import hashlib
import json
import math
import os
from pathlib import Path
import resource
import subprocess
import sys
import tempfile

VERSION="forge-quantum-rgb-exec-v2"
RUNTIME_VERSION="0.45.1"
IDENT=r"^[a-z][a-z0-9_]{2,47}$"
META_STAGES={"quantum_state_generator","nested_prompt_plan","nested_prompt_layer",
    "nested_prompt_micro_agent","nested_prompt_compose","nested_prompt_review",
    "nested_prompt_colorizer_design","nested_prompt_colorizer_feedback"}

GENERATOR_POLICY=r"""
[action]
author_and_execute_request_specific_rgb_pennylane_program
[/action]

[intent]
Create one custom quantum-conditioning program for this exact game/world/model/asset
generation. The program is a bounded diversity instrument for downstream Muse agents,
not a factual oracle, completion score, safety signal, or proof of quantum advantage.
Red represents geometry/construction emphasis, green represents motion/interaction,
and blue represents presentation/material/atmosphere unless the request-specific
semantic labels narrow those meanings.
[/intent]

[task]
Read the ORIGINAL USER REQUEST supplied in the input context and the immutable
request_signature/run identity. Write the ACTUAL Python/PennyLane source that will
be executed by Trellis Forge. The topology, gate sequence, rotations, entanglement,
RGB semantics and counterfactual phase behavior must be custom to this generation.
The trusted validator does not rewrite your circuit: accepted source is executed verbatim in an isolated Python 3.11 PennyLane default.qubit runtime.
[/task]

[rules]
1. Return exactly one schema-valid JSON object and nothing else.
2. The code field contains complete executable Python source, not pseudocode.
3. Imports are limited to:
   import json
   import math                 (optional)
   import numpy as np
   import pennylane as qml
4. Assign REQUEST_SIG exactly to the supplied request_signature. Embed at least two of the supplied signature_angles numeric anchors verbatim in actual gate-angle expressions so the executable circuit is cryptographically tied to this generation.
5. Assign WIRES exactly to the returned wires integer (3..6).
6. Assign PROBE_PHASE exactly to the returned phase_probe_delta.
7. Create exactly one qml.device("default.qubit", wires=WIRES, shots=None).
8. Define exactly one QNode named circuit(phase) using @qml.qnode(dev).
9. Use 6..72 approved gates total. Approved gates:
   Hadamard, RX, RY, RZ, Rot, PhaseShift, CNOT, CZ, CRX, CRY, CRZ.
10. All RGB wires 0,1,2 must participate. Additional wires are bounded ancilla/context.
11. Include at least one two-wire entangling operation.
12. The phase argument must affect at least one rotation/phase expression.
13. Return qml.probs over every wire in order.
14. Execute circuit(0.0) as base and circuit(PROBE_PHASE) as counterfactual.
15. Print exactly one JSON object with exactly:
    base_probabilities
    probe_probabilities
    Convert arrays using np.asarray(...).tolist().
16. No files, network, environment inspection, subprocesses, reflection, eval/exec,
    dynamic imports, classes, loops, branches, exception handlers, context managers,
    threads, cloud/hardware devices, training, optimization, gradients, or shot sampling.
17. Do not embed the user's original prose into executable code. Use REQUEST_SIG and
    request-derived numeric design choices instead.
18. Do not compute or claim Shannon entropy yourself. Trusted post-processing computes
    entropy, RGB marginals and Jensen-Shannon phase divergence from executed probabilities.
[/rules]

[rgb_semantics]
red   = geometry, silhouette, construction, topology, component fit
green = motion, interaction, controls, animation, dependency flow
blue  = materials, lighting, composition, atmosphere, world readability
[/rgb_semantics]

[entropy_augmentation]
Choose an entropy_target in [0.45,0.98] and governor_mode from
["explore","balanced","precise"]. These are diversity intentions only. The runtime
measures the actual Shannon entropy and uses a bounded stage-aware governor.
QA/review agents remain conservative even when measured entropy is high.
[/entropy_augmentation]

[validation_protocol]
Phase 1 — Intent decomposition
Extract the request's strongest structural, interactive and presentation motifs.

Phase 2 — RGB circuit architecture
Map those motifs to distinct R/G/B rotations and meaningful entanglement. Avoid a
generic circuit copied across unrelated requests. Use ancilla wires only when useful.

Phase 3 — Counterfactual phase probe
Choose a small nonzero PROBE_PHASE so the base and probe distributions are related
but not necessarily identical. It is a stability diagnostic, not a second answer.

Phase 4 — Executability audit
Check every import, assignment, gate, wire, decorator, call and output against the
strict runtime rules. The source will be rejected if it attempts anything outside
the bounded PennyLane program surface.

Phase 5 — Coherence handoff
Return request-specific semantic labels and design notes explaining why this topology
fits the requested generation. Never claim that prompt conditioning proves production.
[/validation_protocol]

[output_contract]
STRICT JSON ONLY — NOTHING ELSE.
Return the exact active schema:
- request_signature: exact supplied value
- circuit_name: lower-case snake_case identifier
- wires: integer 3..6
- rgb_semantics: red/green/blue request-specific labels
- circuit_intent: concise explanation of circuit topology and request fit
- phase_probe_delta: float 0.03..0.35
- entropy_target: float 0.45..0.98
- governor_mode: explore | balanced | precise
- code: exact executable PennyLane Python source
- design_notes: 3..7 concise strings
[/output_contract]

[execute]
ORIGINAL USER REQUEST -> RGB INTENT MAP -> MODEL-WRITTEN PENNYLANE PROGRAM ->
STATIC SELF-AUDIT -> STRICT JSON -> TRUSTED VALIDATOR -> EXACT PROGRAM EXECUTION
[/execute]
""".strip()

ALLOWED_QML={"device","qnode","Hadamard","RX","RY","RZ","Rot","PhaseShift",
             "CNOT","CZ","CRX","CRY","CRZ","probs"}
GATES=ALLOWED_QML-{"device","qnode","probs"}
ENTANGLERS={"CNOT","CZ","CRX","CRY","CRZ"}
ALLOWED_NP={"asarray"}
ALLOWED_MATH={"pi","sin","cos","tanh","sqrt"}
ALLOWED_JSON={"dumps"}
ALLOWED_NAMES={"json","math","np","qml","REQUEST_SIG","WIRES","PROBE_PHASE",
               "dev","circuit","phase","base","probe","print"}
PRECISE_TOKENS=("review","qa","acceptance","vision","repair","compose","supervisor",
                "component_selection","colorizer_feedback")
_RUNTIME_CACHE={}

def obj(props):
    return {"type":"object","properties":props,"required":list(props),"additionalProperties":False}
def string(maximum,minimum=1,**extra):
    return {"type":"string","minLength":minimum,"maxLength":maximum,**extra}
def number(lo,hi):
    return {"type":"number","minimum":lo,"maximum":hi}
def integer(lo,hi):
    return {"type":"integer","minimum":lo,"maximum":hi}
def enum(values):
    return {"type":"string","enum":list(values)}
def array(items,lo,hi):
    return {"type":"array","items":items,"minItems":lo,"maxItems":hi}

def digest(value):
    if isinstance(value,bytes):raw=value
    elif isinstance(value,str):raw=value.encode("utf-8")
    else:raw=json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()

def signature_angles(signature):
    raw=hashlib.sha256(signature.encode("ascii")).digest()
    return [round((int.from_bytes(raw[i*8:(i+1)*8],"big")/(2**64-1))*2*math.pi-math.pi,8) for i in range(3)]

def program_schema(signature):
    return obj({
        "request_signature":{"type":"string","enum":[signature]},
        "circuit_name":string(48,3,pattern=IDENT),
        "wires":integer(3,6),
        "rgb_semantics":obj({"red":string(100,5),"green":string(100,5),"blue":string(100,5)}),
        "circuit_intent":string(1000,80),
        "phase_probe_delta":number(0.03,0.35),
        "entropy_target":number(0.45,0.98),
        "governor_mode":enum(("explore","balanced","precise")),
        "code":string(14000,500),
        "design_notes":array(string(320,20),3,7),
    })

def extract_original_request(user):
    if not isinstance(user,str):user=str(user)
    try:data=json.loads(user)
    except (TypeError,ValueError):return user[:12000]
    keys=("original_user_request","game_brief","user_request","brief","prompt","request","description")
    def search(value,depth=0):
        if depth>7:return None
        if isinstance(value,dict):
            for key in keys:
                item=value.get(key)
                if isinstance(item,str) and item.strip():return item.strip()
            for item in value.values():
                found=search(item,depth+1)
                if found:return found
        elif isinstance(value,list):
            for item in value[:24]:
                found=search(item,depth+1)
                if found:return found
        return None
    return (search(data) or user)[:12000]

def runtime_python():
    raw=os.environ.get("TRELLIS_QUANTUM_PYTHON","").strip()
    return Path(raw) if raw else Path(sys.executable)

def runtime_available():
    python=runtime_python();key=str(python)
    if key in _RUNTIME_CACHE:return _RUNTIME_CACHE[key]
    if not python.is_file():_RUNTIME_CACHE[key]=False;return False
    try:
        run=subprocess.run([str(python),"-I","-c",
            f'import pennylane as qml; assert qml.__version__=="{RUNTIME_VERSION}"; qml.device("default.qubit",wires=3,shots=None)'],
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=20,check=False)
        ok=run.returncode==0
    except (OSError,subprocess.TimeoutExpired):ok=False
    _RUNTIME_CACHE[key]=ok
    return ok

def _root_name(node):
    while isinstance(node,ast.Attribute):node=node.value
    return node.id if isinstance(node,ast.Name) else None

def _constant_assignment(tree,name):
    for node in tree.body:
        if isinstance(node,ast.Assign) and len(node.targets)==1 and isinstance(node.targets[0],ast.Name) and node.targets[0].id==name:
            if isinstance(node.value,ast.Constant):return node.value.value
    return None

def _number_literal(node):
    if isinstance(node,ast.Constant) and type(node.value) in (int,float):return float(node.value)
    if isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.UAdd,ast.USub)) and isinstance(node.operand,ast.Constant) and type(node.operand.value) in (int,float):
        value=float(node.operand.value)
        return -value if isinstance(node.op,ast.USub) else value
    return None

def _call_attr(call,root,name):
    return isinstance(call,ast.Call) and isinstance(call.func,ast.Attribute) and _root_name(call.func)==root and call.func.attr==name

def _wire_values(call):
    target=None
    for kw in call.keywords:
        if kw.arg=="wires":target=kw.value
    if target is None:
        return None
    if isinstance(target,ast.Constant) and type(target.value) is int:return [target.value]
    if isinstance(target,(ast.List,ast.Tuple)) and all(isinstance(x,ast.Constant) and type(x.value) is int for x in target.elts):
        return [x.value for x in target.elts]
    return None

def validate_program(value,signature=None):
    required={"request_signature","circuit_name","wires","rgb_semantics","circuit_intent",
              "phase_probe_delta","entropy_target","governor_mode","code","design_notes"}
    if not isinstance(value,dict) or set(value)!=required:raise ValueError("Quantum program packet has missing or unexpected fields")
    signature=signature or value["request_signature"]
    if value["request_signature"]!=signature:raise ValueError("Quantum request signature changed")
    if not isinstance(value["circuit_name"],str) or not __import__("re").fullmatch(IDENT,value["circuit_name"]):raise ValueError("Invalid quantum circuit name")
    wires=value["wires"]
    if type(wires) is not int or not 3<=wires<=6:raise ValueError("Invalid quantum wire count")
    semantics=value["rgb_semantics"]
    if not isinstance(semantics,dict) or set(semantics)!={"red","green","blue"} or any(not isinstance(x,str) or not 5<=len(x)<=100 for x in semantics.values()):
        raise ValueError("Invalid RGB semantic labels")
    if not isinstance(value["circuit_intent"],str) or not 80<=len(value["circuit_intent"])<=1000:raise ValueError("Invalid circuit intent")
    if type(value["phase_probe_delta"]) not in (int,float) or not math.isfinite(value["phase_probe_delta"]) or not 0.03<=value["phase_probe_delta"]<=0.35:
        raise ValueError("Invalid phase probe")
    if type(value["entropy_target"]) not in (int,float) or not math.isfinite(value["entropy_target"]) or not 0.45<=value["entropy_target"]<=0.98:
        raise ValueError("Invalid entropy target")
    if value["governor_mode"] not in ("explore","balanced","precise"):raise ValueError("Invalid entropy governor")
    notes=value["design_notes"]
    if not isinstance(notes,list) or not 3<=len(notes)<=7 or any(not isinstance(x,str) or not 20<=len(x)<=320 for x in notes):raise ValueError("Invalid quantum design notes")
    code=value["code"]
    if not isinstance(code,str) or not 500<=len(code)<=14000:raise ValueError("Invalid quantum source size")
    try:tree=ast.parse(code,mode="exec")
    except SyntaxError as exc:raise ValueError("Quantum program is not valid Python") from exc

    forbidden=(ast.ImportFrom,ast.ClassDef,ast.Lambda,ast.For,ast.AsyncFor,ast.While,ast.If,
               ast.Try,ast.With,ast.AsyncWith,ast.Raise,ast.Delete,ast.Global,ast.Nonlocal,
               ast.AsyncFunctionDef,ast.Yield,ast.YieldFrom,ast.Await,ast.ListComp,ast.SetComp,
               ast.DictComp,ast.GeneratorExp,ast.NamedExpr,ast.Subscript)
    for node in ast.walk(tree):
        if isinstance(node,forbidden):raise ValueError("Quantum program contains forbidden Python syntax")
        if isinstance(node,ast.Name) and node.id not in ALLOWED_NAMES:
            raise ValueError("Quantum program references unsupported name: "+node.id)
        if isinstance(node,ast.Attribute):
            if node.attr.startswith("_"):raise ValueError("Quantum program references private attribute")
            root=_root_name(node)
            if root=="qml" and node.attr not in ALLOWED_QML:raise ValueError("Unsupported PennyLane API: "+node.attr)
            if root=="np" and node.attr not in ALLOWED_NP:raise ValueError("Unsupported NumPy API: "+node.attr)
            if root=="json" and node.attr not in ALLOWED_JSON:raise ValueError("Unsupported JSON API")
            if root=="math" and node.attr not in ALLOWED_MATH:raise ValueError("Unsupported math API")
            if root is None and node.attr!="tolist":raise ValueError("Unsupported chained object attribute")
            if root not in ("qml","np","json","math",None):raise ValueError("Unsupported object attribute")
        if isinstance(node,ast.BinOp) and not isinstance(node.op,(ast.Add,ast.Sub,ast.Mult,ast.Div)):
            raise ValueError("Unsupported quantum arithmetic operator")
        if isinstance(node,ast.UnaryOp) and not isinstance(node.op,(ast.UAdd,ast.USub)):
            raise ValueError("Unsupported quantum unary operator")

    imports={}
    for node in tree.body:
        if isinstance(node,ast.Import):
            for alias in node.names:
                if alias.name not in ("json","math","numpy","pennylane"):raise ValueError("Unsupported quantum import")
                imports[alias.name]=alias.asname
    if "json" not in imports or imports.get("json") not in (None,"json") or imports.get("numpy")!="np" or imports.get("pennylane")!="qml" or ("math" in imports and imports.get("math") not in (None,"math")):
        raise ValueError("Quantum program must import json, numpy as np and pennylane as qml")
    if _constant_assignment(tree,"REQUEST_SIG")!=signature:raise ValueError("REQUEST_SIG does not match generation")
    if _constant_assignment(tree,"WIRES")!=wires:raise ValueError("WIRES does not match packet")
    probe=_constant_assignment(tree,"PROBE_PHASE")
    if type(probe) not in (int,float) or abs(float(probe)-float(value["phase_probe_delta"]))>1e-12:raise ValueError("PROBE_PHASE does not match packet")

    funcs=[x for x in tree.body if isinstance(x,ast.FunctionDef)]
    if len(funcs)!=1 or funcs[0].name!="circuit" or [a.arg for a in funcs[0].args.args]!=["phase"]:
        raise ValueError("Quantum source must define exactly circuit(phase)")
    deco=funcs[0].decorator_list
    if len(deco)!=1 or not _call_attr(deco[0],"qml","qnode") or len(deco[0].args)!=1 or not isinstance(deco[0].args[0],ast.Name) or deco[0].args[0].id!="dev":
        raise ValueError("circuit must use @qml.qnode(dev)")

    allowed_assign={"REQUEST_SIG","WIRES","PROBE_PHASE","dev","base","probe"}
    for stmt in tree.body:
        if isinstance(stmt,ast.Import) or isinstance(stmt,ast.FunctionDef):continue
        if isinstance(stmt,ast.Assign):
            if len(stmt.targets)!=1 or not isinstance(stmt.targets[0],ast.Name) or stmt.targets[0].id not in allowed_assign:
                raise ValueError("Unsupported top-level quantum assignment")
        elif isinstance(stmt,ast.Expr):
            if not isinstance(stmt.value,ast.Call) or not isinstance(stmt.value.func,ast.Name) or stmt.value.func.id!="print":
                raise ValueError("Only final print call is allowed at top level")
        else:raise ValueError("Unsupported top-level quantum statement")

    device_calls=[];gate_count=0;used_wires=set();entangled=False;phase_used=False;probs_calls=[]
    for node in ast.walk(tree):
        if not isinstance(node,ast.Call):continue
        if isinstance(node.func,ast.Name):
            if node.func.id not in ("circuit","print"):raise ValueError("Unsupported quantum function call")
        elif isinstance(node.func,ast.Attribute):
            root=_root_name(node.func);name=node.func.attr
            if root=="qml":
                if name=="device":device_calls.append(node)
                elif name=="qnode":pass
                elif name=="probs":probs_calls.append(node)
                elif name in GATES:
                    gate_count+=1
                    wires_used=_wire_values(node)
                    if not wires_used or any(w<0 or w>=wires for w in wires_used):raise ValueError("Gate uses invalid wires")
                    used_wires.update(wires_used)
                    if name in ENTANGLERS:
                        if len(wires_used)!=2:raise ValueError("Entangler must use exactly two wires")
                        entangled=True
                    if any(isinstance(x,ast.Name) and x.id=="phase" for x in ast.walk(node)):
                        phase_used=True
            elif root in ("np","json","math"):pass
            elif root is None and name=="tolist":pass
            else:raise ValueError("Unsupported quantum method call")
        else:raise ValueError("Unsupported callable expression")

    if len(device_calls)!=1:raise ValueError("Quantum source requires exactly one device")
    device=device_calls[0]
    if not (device.args and isinstance(device.args[0],ast.Constant) and device.args[0].value=="default.qubit"):
        raise ValueError("Quantum device must be default.qubit")
    kw={x.arg:x.value for x in device.keywords}
    if not isinstance(kw.get("wires"),ast.Name) or kw["wires"].id!="WIRES":raise ValueError("Quantum device wires must equal WIRES")
    if not isinstance(kw.get("shots"),ast.Constant) or kw["shots"].value is not None:raise ValueError("Quantum device must use shots=None")
    if not 6<=gate_count<=72:raise ValueError("Quantum circuit gate count must be 6..72")
    if not {0,1,2}.issubset(used_wires):raise ValueError("All RGB wires must participate")
    if not entangled:raise ValueError("Quantum circuit requires entanglement")
    if not phase_used:raise ValueError("Counterfactual phase must affect a gate")
    constants=[value for value in (_number_literal(x) for x in ast.walk(funcs[0])) if value is not None]
    anchors=signature_angles(signature)
    matched=sum(any(abs(value-anchor)<5e-9 for value in constants) for anchor in anchors)
    if matched<2:raise ValueError("Quantum circuit must embed at least two request signature angle anchors")
    if len(probs_calls)!=1 or _wire_values(probs_calls[0])!=list(range(wires)):raise ValueError("qml.probs must measure every wire in order")

    assigns={x.targets[0].id:x.value for x in tree.body if isinstance(x,ast.Assign) and len(x.targets)==1 and isinstance(x.targets[0],ast.Name)}
    for key,arg in (("base",0.0),("probe","PROBE_PHASE")):
        call=assigns.get(key)
        if not isinstance(call,ast.Call) or not isinstance(call.func,ast.Name) or call.func.id!="circuit" or len(call.args)!=1:
            raise ValueError("Base/probe must call circuit exactly once")
        if key=="base" and not (isinstance(call.args[0],ast.Constant) and float(call.args[0].value)==arg):
            raise ValueError("Base circuit must use phase 0.0")
        if key=="probe" and not (isinstance(call.args[0],ast.Name) and call.args[0].id==arg):
            raise ValueError("Probe circuit must use PROBE_PHASE")

    prints=[x.value for x in tree.body if isinstance(x,ast.Expr) and isinstance(x.value,ast.Call) and isinstance(x.value.func,ast.Name) and x.value.func.id=="print"]
    if len(prints)!=1 or len(prints[0].args)!=1 or not _call_attr(prints[0].args[0],"json","dumps"):
        raise ValueError("Quantum source must print exactly json.dumps(...) once")
    payload=prints[0].args[0].args[0] if prints[0].args[0].args else None
    if not isinstance(payload,ast.Dict) or [k.value for k in payload.keys if isinstance(k,ast.Constant)]!=["base_probabilities","probe_probabilities"]:
        raise ValueError("Quantum output JSON keys are invalid")
    return value

def _resource_limits():
    resource.setrlimit(resource.RLIMIT_CPU,(12,12))
    resource.setrlimit(resource.RLIMIT_AS,(2*1024**3,2*1024**3))
    resource.setrlimit(resource.RLIMIT_FSIZE,(1024*1024,1024*1024))
    resource.setrlimit(resource.RLIMIT_NOFILE,(64,64))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))

def _probabilities(values,wires):
    if not isinstance(values,list) or len(values)!=2**wires:raise ValueError("Quantum probability vector has wrong length")
    out=[]
    for value in values:
        if type(value) not in (int,float) or not math.isfinite(value) or value < -1e-9:raise ValueError("Invalid quantum probability")
        out.append(max(0.0,float(value)))
    total=sum(out)
    if not 0.999<=total<=1.001:raise ValueError("Quantum probabilities do not sum to one")
    return [x/total for x in out]

def execute_program(code,wires):
    python=runtime_python()
    if not runtime_available():raise RuntimeError("Pinned PennyLane quantum runtime is unavailable")
    with tempfile.TemporaryDirectory(prefix="trellis-quantum-") as temp:
        source=Path(temp)/"generated_rgb_circuit.py";source.write_text(code,encoding="utf-8")
        env={"HOME":temp,"TMPDIR":temp,"PYTHONNOUSERSITE":"1","OMP_NUM_THREADS":"1",
             "OPENBLAS_NUM_THREADS":"1","MKL_NUM_THREADS":"1","PATH":str(python.parent)}
        try:
            run=subprocess.run([str(python),"-I",str(source)],cwd=temp,env=env,text=True,
                capture_output=True,timeout=20,check=False,preexec_fn=_resource_limits)
        except subprocess.TimeoutExpired as exc:raise ValueError("Generated quantum program exceeded timeout") from exc
        if run.returncode!=0:raise ValueError("Generated quantum program failed: "+run.stderr.strip()[-600:])
        raw=run.stdout.strip()
        if len(raw)>65536:raise ValueError("Quantum program output exceeds limit")
        try:data=json.loads(raw)
        except json.JSONDecodeError as exc:raise ValueError("Quantum program did not print strict JSON") from exc
    if not isinstance(data,dict) or set(data)!={"base_probabilities","probe_probabilities"}:raise ValueError("Unexpected quantum output fields")
    return {"base_probabilities":_probabilities(data["base_probabilities"],wires),
            "probe_probabilities":_probabilities(data["probe_probabilities"],wires)}

def _shannon(values):
    return -sum(p*math.log2(p) for p in values if p>0)
def _js(a,b):
    midpoint=[(x+y)/2 for x,y in zip(a,b)]
    def kl(x,y):return sum(px*math.log2(px/py) for px,py in zip(x,y) if px>0 and py>0)
    return max(0.0,min(1.0,(kl(a,midpoint)+kl(b,midpoint))/2))

def _rgb(values,wires):
    marginals=[]
    for wire in range(3):
        shift=wires-1-wire
        marginals.append(sum(p for i,p in enumerate(values) if (i>>shift)&1))
    total=sum(marginals)
    weights=[x/total for x in marginals] if total>1e-12 else [1/3]*3
    return marginals,weights

def analyze(program,raw,original_request,execution_count=1):
    base=raw["base_probabilities"];probe=raw["probe_probabilities"];wires=program["wires"]
    entropy=_shannon(base);normalized=entropy/wires;js=_js(base,probe)
    stability=max(0.0,1.0-min(1.0,js/0.25))
    marginals,weights=_rgb(base,wires)
    top=sorted(enumerate(base),key=lambda x:x[1],reverse=True)[:4]
    semantics=program["rgb_semantics"]
    state={
        "schema":VERSION,
        "engine":"pennylane.default.qubit.model_authored",
        "pennylane_version":RUNTIME_VERSION,
        "circuit_name":program["circuit_name"],
        "circuit_sha256":digest(program["code"]),
        "prompt_sha256":hashlib.sha256(original_request.encode("utf-8")).hexdigest(),
        "request_signature":program["request_signature"],
        "execution_count":execution_count,
        "entropy":{"shannon_bits":round(entropy,8),"normalized":round(normalized,8),
                   "target":round(float(program["entropy_target"]),8),
                   "target_error":round(abs(normalized-float(program["entropy_target"])),8)},
        "rgb":{
            "red":{"probability_one":round(marginals[0],8),"weight":round(weights[0],8),"focus":semantics["red"]},
            "green":{"probability_one":round(marginals[1],8),"weight":round(weights[1],8),"focus":semantics["green"]},
            "blue":{"probability_one":round(marginals[2],8),"weight":round(weights[2],8),"focus":semantics["blue"]},
        },
        "top_basis":[{"state":format(i,f"0{wires}b"),"probability":round(p,8)} for i,p in top],
        "counterfactual":{"phase_probe_delta":round(float(program["phase_probe_delta"]),8),
                          "jensen_shannon_bits":round(js,8),"stability":round(stability,8)},
        "governor":{"mode":program["governor_mode"],"principle":"diversity_only_not_evidence"},
        "provenance":{"program_source":"model_authored_exact_execution","wires":wires,
                      "runtime":"PennyLane "+RUNTIME_VERSION+" / default.qubit"},
        "interpretation":"Quantum state is bounded diversity conditioning only; not factual evidence or production acceptance.",
    }
    state["quantum_state_sig"]=f"H={normalized:.5f}|JSD={js:.6f}|RGB={weights[0]:.4f},{weights[1]:.4f},{weights[2]:.4f}|{state['circuit_sha256'][:16]}"
    return state

def prepare(*,user,stage,profile,request,write,audit_path=None):
    original=extract_original_request(user)
    run_id=os.environ.get("TRELLIS_RUN_ID","standalone")
    request_hash=hashlib.sha256(original.encode("utf-8")).hexdigest()
    signature=digest({"version":VERSION,"stage":stage,"profile":profile,"run_id":run_id,"request_sha256":request_hash})[:16]
    schema=program_schema(signature)
    context={"request_signature":signature,"run_id":run_id,"stage":stage,"profile":profile,
             "original_user_request":original,
             "signature_angles":signature_angles(signature),
             "runtime":{"pennylane":RUNTIME_VERSION,"device":"default.qubit",
                        "execution":"exact model-written source after bounded static validation"},
             "rgb_semantics":{"red":"geometry/construction","green":"motion/interaction","blue":"presentation/materials"}}
    identity=digest({"version":VERSION,"context":context,"schema":schema,"policy":GENERATOR_POLICY})
    path=Path(audit_path).with_suffix(".quantum.json") if audit_path is not None else None
    program=None;count=0
    if path is not None and path.is_file():
        if path.stat().st_size>2*1024*1024:raise ValueError("Quantum receipt exceeds size cap")
        saved=json.loads(path.read_text(encoding="utf-8"))
        if saved.get("identity")!=identity or saved.get("version")!=VERSION:raise RuntimeError("Quantum program receipt differs from current generation")
        program=validate_program(saved["program"],signature)
        count=int(saved.get("execution_count",0))
    if program is None:
        executed={}
        def semantic(value):
            validate_program(value,signature)
            executed["raw"]=execute_program(value["code"],value["wires"])
        program=request(GENERATOR_POLICY,json.dumps(context,ensure_ascii=False),schema,
            stage="quantum_state_generator",budget=8192 if profile=="deep" else 4096,
            timeout=1200,semantic=semantic,
            audit_path=path.with_name(path.stem+"-audit.json") if path is not None else None)
        raw=executed["raw"]
    else:
        raw=execute_program(program["code"],program["wires"])
    count+=1
    state=analyze(program,raw,original,count)
    receipt={"version":VERSION,"identity":identity,"execution_count":count,
             "program":program,"state":state,
             "note":"Exact model-authored source executed on every invocation; quantum state is diversity conditioning, not evidence."}
    if path is not None:
        write(path,receipt)
        code_path=path.with_name(path.stem+"-generated.py")
        code_path.write_text(program["code"],encoding="utf-8")
    print(f"[QuantumRGB] {stage}: H={state['entropy']['normalized']:.3f} JSD={state['counterfactual']['jensen_shannon_bits']:.5f} {state['quantum_state_sig']}",flush=True)
    return state

def sampling(stage,attempt,state):
    base=0.20 if attempt==0 else 0.10
    if not isinstance(state,dict):
        return {"temperature":base,"top_p":0.95,"top_k":64,"mode":"standard"}
    h=float(state.get("entropy",{}).get("normalized",0.5))
    js=float(state.get("counterfactual",{}).get("jensen_shannon_bits",0.0))
    stability=max(0.25,1.0-min(1.0,js/0.20))
    precise=any(token in stage for token in PRECISE_TOKENS)
    if precise:
        temp=max(0.07,min(0.18,base-0.035+0.025*h*stability))
        top_p=max(0.88,min(0.94,0.89+0.04*h))
        top_k=max(32,min(56,round(36+20*h)))
        mode="precision_governed"
    else:
        mode_hint=state.get("governor",{}).get("mode","balanced")
        multiplier={"explore":1.15,"balanced":1.0,"precise":0.65}.get(mode_hint,1.0)
        boost=(0.02+0.085*h)*stability*multiplier*(1.0 if attempt==0 else 0.45)
        temp=max(0.10,min(0.34,base+boost))
        top_p=max(0.93,min(0.985,0.94+0.045*h*stability))
        top_k=max(48,min(96,round(52+44*h*stability)))
        mode="entropy_augmented"
    return {"temperature":round(temp,4),"top_p":round(top_p,4),"top_k":int(top_k),"mode":mode}
