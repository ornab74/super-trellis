"""Model-authored PennyLane RGB circuits and evidence-bounded entropy augmentation.

The model writes the exact circuit program. Trusted Python validates the source,
executes that exact source in an isolated interpreter, and derives bounded
conditioning metadata from the returned probabilities. Quantum metrics influence
prompt diversity only; they never establish factual evidence or production success.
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

VERSION="forge-quantum-entropy-v1"
RUNTIME_VERSION="0.45.1"
META_STAGES={"quantum_state_generator","nested_prompt_plan","nested_prompt_layer",
    "nested_prompt_micro_agent","nested_prompt_compose","nested_prompt_review",
    "nested_prompt_colorizer_design","nested_prompt_colorizer_feedback"}
IDENTIFIER=r"^[a-z][a-z0-9_]{2,47}$"

AGENT_POLICY=r"""
[action]
Author one request-specific PennyLane RGB quantum circuit program and return it as data for verified execution.
[/action]

[task]
Read the complete original request context for the current game, model, world, asset, rig, animation, review, or production task. Write a UNIQUE Python program whose circuit topology and numeric rotations are meaningfully derived from that request and its supplied request signature. The exact returned code will be statically validated and then executed by the trusted Trellis runtime. You are authoring the code; do not pretend execution has already happened.
[/task]

[intent]
Create a reproducible quantum-conditioning state that can increase bounded ideation diversity across downstream Muse agents without replacing evidence, schema validation, physics validation, visual review, or deterministic production receipts. RGB channels are semantic emphasis channels: R=geometry/structure, G=motion/interaction, B=presentation/material/atmosphere. The quantum state is a diversity lens, not a truth oracle.
[/intent]

[rules]
1. Return ONLY the active JSON schema. No markdown, code fences, commentary, URLs, shell commands, or extra fields.
2. The "code" field must contain complete executable Python source. It must execute immediately when passed to Python; do not use an if __name__ guard.
3. Imports are limited to: json, math, numpy as np, pennylane as qml.
4. Use qml.device("default.qubit", wires=WIRES, shots=None). WIRES must equal the schema field and be 3..6.
5. Assign REQUEST_SIG exactly to the supplied request_signature. Use that signature as design input by embedding distinct deterministic constants/angles derived from it.
6. Define exactly one QNode function named circuit(phase). Use at least six and no more than seventy-two approved PennyLane gate calls. Keep wire 0 semantically R, wire 1 G, wire 2 B; additional wires are ancilla/context wires.
7. Produce actual entanglement. Include at least one two-wire gate and ensure all R/G/B wires participate in the circuit.
8. Return qml.probs over every wire. Run circuit twice: base phase 0.0 and a nonzero counterfactual phase. The counterfactual must change at least one rotation or phase term.
9. Print exactly one JSON object with EXACT keys "base_probabilities" and "probe_probabilities". Values must be arrays produced from the QNode results. Print nothing else.
10. Do not read files, write files, inspect environment variables, open sockets, use subprocesses, dynamic imports, reflection, eval/exec/compile, threads, multiprocessing, hardware plugins, cloud devices, or external services.
11. Do not include the original user text inside executable source. Use the supplied request signature and your circuit design instead.
12. The circuit must remain small enough for CPU default.qubit simulation. Do not perform optimization loops, training, gradients, measurements with shots, or unbounded control flow.
[/rules]

[quantum_design_protocol]
Phase 1 — Intent decomposition:
Identify the strongest geometry/structure, motion/interaction, and presentation/material motifs in the original request.

Phase 2 — RGB circuit synthesis:
Translate those motifs into distinct R/G/B rotations and entangling relationships. Use ancilla wires only when they encode cross-domain context. Avoid generic identical circuits across unrelated requests.

Phase 3 — Counterfactual phase probe:
Design the phase input so circuit(0.0) and circuit(nonzero) create related but non-identical distributions. This allows trusted code to calculate Jensen-Shannon divergence and conditioning stability.

Phase 4 — Executability audit:
Before answering, inspect every import, function call, attribute, wire, constant, and output key against the rules. The trusted validator will reject forbidden Python even if the idea is reasonable.

Phase 5 — Handoff:
Return the exact program plus short RGB semantic labels and rationale. Do not compute or claim Shannon entropy yourself; trusted runtime computes it from the executed probabilities.
[/quantum_design_protocol]

[output_contract]
STRICT JSON ONLY. The caller's schema is authoritative. Required fields describe:
- request_signature: exact supplied signature
- circuit_name: stable snake_case name
- wires: integer 3..6
- rgb_semantics: concise request-specific labels for r/g/b
- circuit_intent: why this circuit shape fits this request
- code: exact executable PennyLane source
- design_notes: short bounded list of circuit design choices
[/output_contract]

[execute]
ORIGINAL REQUEST -> INTENT DECOMPOSITION -> CUSTOM RGB PENNYLANE PROGRAM -> SELF-AUDIT -> JSON ONLY
[/execute]
""".strip()

ALLOWED_QML={"device","qnode","Hadamard","RX","RY","RZ","Rot","PhaseShift",
             "CNOT","CZ","CRX","CRY","CRZ","probs"}
GATES=ALLOWED_QML-{"device","qnode","probs"}
ALLOWED_NP={"asarray","array","pi","sin","cos","tanh","sqrt","abs","clip"}
ALLOWED_MATH={"pi","sin","cos","tanh","sqrt"}
ALLOWED_JSON={"dumps"}
ALLOWED_BUILTIN_CALLS={"print","float","int"}
FORBIDDEN_NAMES={"open","exec","eval","compile","__import__","getattr","setattr",
                 "delattr","globals","locals","vars","input","help","breakpoint"}

CREATIVE_STAGES={"world_layout","gameplay_blueprint","advanced_art_direction",
    "advanced_asset_director","agent_production_director","agent_technical",
    "specialist_assembly","specialist_motion","specialist_material",
    "world_entity_visual","world_menu_visual","advanced_role_visual",
    "advanced_surface_visual"}
REVIEW_STAGES={"advanced_technical_qa","agent_qa","mechanic_component_selection",
    "mechanic_visual_review","world_visual_review","production_supervisor",
    "godot_repair","specialist_acceptance"}

_RUNTIME_CACHE={}

def digest(value):
    if isinstance(value,bytes):raw=value
    elif isinstance(value,str):raw=value.encode()
    else:raw=json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()

def obj(props):
    return {"type":"object","properties":props,"required":list(props),"additionalProperties":False}

def string(maximum,minimum=1,**extra):
    return {"type":"string","minLength":minimum,"maxLength":maximum,**extra}

def array(item,lo,hi):
    return {"type":"array","items":item,"minItems":lo,"maxItems":hi}

def program_schema(signature):
    return obj({"request_signature":{"type":"string","enum":[signature]},
        "circuit_name":string(48,3,pattern=IDENTIFIER),
        "wires":{"type":"integer","minimum":3,"maximum":6},
        "rgb_semantics":obj({"r":string(80,5),"g":string(80,5),"b":string(80,5)}),
        "circuit_intent":string(900,80),
        "code":string(12000,700),
        "design_notes":array(string(280,20),3,7)})

def runtime_python():
    raw=os.environ.get("TRELLIS_QUANTUM_PYTHON","").strip()
    return Path(raw) if raw else Path(sys.executable)

def runtime_available():
    python=runtime_python();key=str(python)
    if key in _RUNTIME_CACHE:return _RUNTIME_CACHE[key]
    if not python.is_file():_RUNTIME_CACHE[key]=False;return False
    try:
        run=subprocess.run([str(python),"-I","-c",
            f'import pennylane as qml; assert qml.__version__=="{RUNTIME_VERSION}"; qml.device("default.qubit",wires=3)'],
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15,check=False)
        ok=run.returncode==0
    except (OSError,subprocess.TimeoutExpired):ok=False
    _RUNTIME_CACHE[key]=ok
    return ok

def enabled(stage,profile):
    if stage in META_STAGES:return False
    raw=os.environ.get("TRELLIS_QUANTUM_AUGMENT","auto").lower()
    if raw in ("0","false","off","never"):return False
    wanted=raw in ("1","true","on","always") or profile in ("studio","deep")
    if not wanted:return False
    ok=runtime_available()
    if raw in ("1","true","on","always") and not ok:
        raise RuntimeError("Quantum augmentation was required but the pinned PennyLane runtime is unavailable")
    return ok

def _root_name(node):
    while isinstance(node,ast.Attribute):node=node.value
    return node.id if isinstance(node,ast.Name) else None

def _assignment(tree,name):
    for node in tree.body:
        if isinstance(node,ast.Assign) and len(node.targets)==1 and isinstance(node.targets[0],ast.Name) and node.targets[0].id==name:
            if isinstance(node.value,ast.Constant):return node.value.value
    return None

def validate_program(value,signature=None):
    code=value["code"];wires=value["wires"];signature=signature or value["request_signature"]
    try:tree=ast.parse(code,mode="exec")
    except SyntaxError as exc:raise ValueError("Quantum program is not valid Python") from exc
    if len(code.encode())>16000:raise ValueError("Quantum program exceeds source byte limit")
    forbidden_nodes=(ast.ImportFrom,ast.ClassDef,ast.Lambda,ast.For,ast.AsyncFor,ast.While,
                     ast.If,ast.Try,ast.With,ast.AsyncWith,ast.Raise,ast.Delete,ast.Global,
                     ast.Nonlocal,ast.AsyncFunctionDef,ast.Yield,ast.YieldFrom,ast.Await)
    for node in ast.walk(tree):
        if isinstance(node,forbidden_nodes):raise ValueError("Quantum program contains forbidden control or execution syntax")
        if isinstance(node,ast.Name) and (node.id.startswith("_") or node.id in FORBIDDEN_NAMES):raise ValueError("Quantum program references a forbidden name")
        if isinstance(node,ast.Attribute):
            if node.attr.startswith("_"):raise ValueError("Quantum program references a private attribute")
            root=_root_name(node)
            if root=="qml" and node.attr not in ALLOWED_QML:raise ValueError("Unsupported PennyLane API: "+node.attr)
            if root=="np" and node.attr not in ALLOWED_NP:raise ValueError("Unsupported NumPy API: "+node.attr)
            if root=="json" and node.attr not in ALLOWED_JSON:raise ValueError("Unsupported JSON API")
            if root=="math" and node.attr not in ALLOWED_MATH:raise ValueError("Unsupported math API")
            if root is None and node.attr!="tolist":raise ValueError("Unsupported chained object attribute")
            if root not in ("qml","np","json","math",None) and node.attr!="tolist":raise ValueError("Unsupported object attribute")
    imports={}
    for node in tree.body:
        if isinstance(node,ast.Import):
            for alias in node.names:
                if alias.name not in ("json","math","numpy","pennylane"):raise ValueError("Quantum program imports an unsupported module")
                imports[alias.name]=alias.asname
    if "json" not in imports or imports.get("json") not in (None,"json") or imports.get("numpy")!="np" or imports.get("pennylane")!="qml" or ("math" in imports and imports.get("math") not in (None,"math")):
        raise ValueError("Quantum program must import json, numpy as np, and pennylane as qml")
    if _assignment(tree,"REQUEST_SIG")!=signature:raise ValueError("Quantum program REQUEST_SIG does not match request")
    if _assignment(tree,"WIRES")!=wires:raise ValueError("Quantum program WIRES does not match schema")
    funcs=[n for n in tree.body if isinstance(n,ast.FunctionDef)]
    if len(funcs)!=1 or funcs[0].name!="circuit" or [a.arg for a in funcs[0].args.args]!=["phase"]:raise ValueError("Quantum program must define exactly circuit(phase)")
    if len(funcs[0].decorator_list)!=1:raise ValueError("Quantum circuit requires exactly one qnode decorator")
    gate_count=0;device_ok=False;device_calls=0;qnode=False;probs=False;circuit_calls=0;print_calls=0
    for node in ast.walk(tree):
        if not isinstance(node,ast.Call):continue
        if isinstance(node.func,ast.Attribute):
            root=_root_name(node.func);attr=node.func.attr
            if root=="qml":
                gate_count+=attr in GATES;qnode|=attr=="qnode";probs|=attr=="probs"
                if attr=="device":
                    device_calls+=1
                    if not (node.args and isinstance(node.args[0],ast.Constant) and node.args[0].value=="default.qubit"):
                        raise ValueError("Every quantum device must be default.qubit")
                    shots=[kw.value for kw in node.keywords if kw.arg=="shots"]
                    if len(shots)!=1 or not isinstance(shots[0],ast.Constant) or shots[0].value is not None:
                        raise ValueError("Quantum device must explicitly use shots=None")
                    device_ok=True
            elif root is None and attr!="tolist":raise ValueError("Quantum program calls an unsupported chained object")
            elif root not in ("np","json","math",None):raise ValueError("Quantum program calls an unsupported object")
        elif isinstance(node.func,ast.Name):
            if node.func.id=="circuit":circuit_calls+=1
            elif node.func.id=="print":print_calls+=1
            elif node.func.id not in ALLOWED_BUILTIN_CALLS|{"circuit"}:raise ValueError("Quantum program calls unsupported function: "+node.func.id)
    if not device_ok or device_calls!=1 or not qnode or not probs:raise ValueError("Quantum program must use exactly one analytic default.qubit device, qnode and probs")
    if not 6<=gate_count<=72:raise ValueError("Quantum circuit gate count must be 6..72")
    if circuit_calls<2:raise ValueError("Quantum program must execute base and counterfactual circuit")
    if print_calls!=1:raise ValueError("Quantum program must print exactly one JSON object")
    if not any(isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and _root_name(n.func)=="qml"
               and n.func.attr in ("CNOT","CZ","CRX","CRY","CRZ") for n in ast.walk(tree)):raise ValueError("Quantum circuit must include entanglement")
    return value

def _resource_limits():
    resource.setrlimit(resource.RLIMIT_CPU,(12,12));resource.setrlimit(resource.RLIMIT_AS,(2*1024**3,2*1024**3))
    resource.setrlimit(resource.RLIMIT_FSIZE,(1024*1024,1024*1024));resource.setrlimit(resource.RLIMIT_NOFILE,(64,64))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))

def execute_program(code,wires):
    python=runtime_python()
    if not runtime_available():raise RuntimeError("Pinned PennyLane quantum runtime is unavailable")
    with tempfile.TemporaryDirectory(prefix="trellis-quantum-") as temp:
        path=Path(temp)/"generated_rgb_circuit.py";path.write_text(code,encoding="utf-8")
        env={"HOME":temp,"TMPDIR":temp,"PYTHONNOUSERSITE":"1","OMP_NUM_THREADS":"1","OPENBLAS_NUM_THREADS":"1","MKL_NUM_THREADS":"1","PATH":str(python.parent)}
        try:run=subprocess.run([str(python),"-I",str(path)],cwd=temp,env=env,text=True,capture_output=True,timeout=20,check=False,preexec_fn=_resource_limits)
        except subprocess.TimeoutExpired as exc:raise ValueError("Generated quantum program exceeded execution timeout") from exc
        if run.returncode!=0:raise ValueError("Generated quantum program failed: "+run.stderr.strip()[-500:])
        raw=run.stdout.strip()
        if len(raw)>65536:raise ValueError("Generated quantum output exceeds limit")
        try:data=json.loads(raw)
        except json.JSONDecodeError as exc:raise ValueError("Generated quantum program did not print strict JSON") from exc
    if not isinstance(data,dict) or set(data)!={"base_probabilities","probe_probabilities"}:raise ValueError("Generated quantum program output has unexpected fields")
    return {"base_probabilities":_probs(data["base_probabilities"],wires),"probe_probabilities":_probs(data["probe_probabilities"],wires)}

def _probs(value,wires):
    if not isinstance(value,list) or len(value)!=2**wires:raise ValueError("Quantum probability vector has wrong length")
    out=[]
    for item in value:
        if type(item) not in (int,float) or not math.isfinite(item) or item < -1e-9:raise ValueError("Quantum probability vector contains invalid value")
        out.append(max(0.0,float(item)))
    total=sum(out)
    if not 0.999<=total<=1.001:raise ValueError("Quantum probabilities do not sum to one")
    return [p/total for p in out]

def shannon(probabilities):return -sum(p*math.log2(p) for p in probabilities if p>0)
def js_divergence(a,b):
    m=[(x+y)/2 for x,y in zip(a,b)]
    def kl(x,y):return sum(px*math.log2(px/py) for px,py in zip(x,y) if px>0 and py>0)
    return max(0.0,min(1.0,(kl(a,m)+kl(b,m))/2))

def rgb_marginals(probabilities,wires):
    values=[]
    for wire in range(3):
        shift=wires-1-wire;values.append(sum(p for i,p in enumerate(probabilities) if (i>>shift)&1))
    total=sum(values);weights=[v/total for v in values] if total>1e-12 else [1/3]*3
    return values,weights

def sampling_params(state,stage,attempt=0):
    if not state:return {"temperature":.2 if not attempt else .1,"top_p":.95,"top_k":64}
    h=state["shannon_entropy"]["normalized"];stability=state["phase_probe"]["stability"]
    factor=1.0 if stage in CREATIVE_STAGES else .2 if stage in REVIEW_STAGES else .55;retry=.28 if attempt else 1.0
    delta=.16*h*(.7+.3*stability)*factor*retry;base=.2 if not attempt else .1
    return {"temperature":round(min(.46,base+delta),4),"top_p":round(min(.995,.95+.035*h*factor*retry),4),
            "top_k":min(128,64+round(56*h*factor*retry))}

def analyze(program,raw,stage,profile,request_sha):
    base=raw["base_probabilities"];probe=raw["probe_probabilities"];wires=program["wires"]
    entropy=shannon(base);normalized=entropy/wires;jsd=js_divergence(base,probe);stability=1-jsd
    marginals,weights=rgb_marginals(base,wires);top=sorted(enumerate(base),key=lambda x:x[1],reverse=True)[:min(8,len(base))]
    state={"version":VERSION,"token":"{quantum_state}","request_sha256":request_sha,"request_signature":program["request_signature"],
        "circuit":{"name":program["circuit_name"],"wires":wires,"sha256":digest(program["code"]),"runtime":"PennyLane "+RUNTIME_VERSION+" / default.qubit"},
        "shannon_entropy":{"bits":round(entropy,8),"maximum_bits":wires,"normalized":round(normalized,8)},
        "phase_probe":{"jensen_shannon_divergence":round(jsd,8),"stability":round(stability,8)},
        "rgb":{"r":{"semantic":program["rgb_semantics"]["r"],"marginal":round(marginals[0],8),"weight":round(weights[0],8)},
               "g":{"semantic":program["rgb_semantics"]["g"],"marginal":round(marginals[1],8),"weight":round(weights[1],8)},
               "b":{"semantic":program["rgb_semantics"]["b"],"marginal":round(marginals[2],8),"weight":round(weights[2],8)}},
        "basis_anchors":[{"state":format(i,f"0{wires}b"),"p":round(p,8)} for i,p in top],
        "interpretation":"Bounded diversity conditioning only; not factual evidence, completion proof, or authority."}
    state["sampling_governor"]=sampling_params(state,stage,0);state["quantum_state_sig"]=digest(state)[:32]
    return state

def prepare(*,original_user,stage,profile,request,validate,write,audit_path=None):
    request_sha=digest(original_user);signature=digest({"version":VERSION,"stage":stage,"profile":profile,"request_sha256":request_sha})[:16]
    identity=digest({"version":VERSION,"request_signature":signature,"policy":AGENT_POLICY});folder=Path(audit_path).with_suffix(".quantum")/identity[:24] if audit_path else None
    schema=program_schema(signature);program=None;raw=None
    if folder is not None:
        path=folder/"program.json"
        if path.is_file():
            saved=json.loads(path.read_text(encoding="utf-8"))
            if saved.get("version")!=VERSION or saved.get("identity")!=identity:raise RuntimeError("Quantum program checkpoint identity changed")
            program=saved["result"];validate(program,schema);validate_program(program,signature)
            raw=execute_program(program["code"],program["wires"])
    if program is None:
        context={"request_signature":signature,"stage":stage,"profile":profile,"original_user_request":original_user,
            "runtime":{"pennylane":RUNTIME_VERSION,"device":"default.qubit","execution":"exact returned code after static validation"}}
        executed={}
        def semantic(value):
            validate_program(value,signature);executed["raw"]=execute_program(value["code"],value["wires"])
        program=request(AGENT_POLICY,json.dumps(context,ensure_ascii=False),schema,stage="quantum_state_generator",
            budget=8192,timeout=1200,semantic=semantic,audit_path=(folder/"generator-audit.json") if folder is not None else None)
        raw=executed["raw"]
        if folder is not None:
            write(folder/"program.json",{"version":VERSION,"identity":identity,"result":program});folder.mkdir(parents=True,exist_ok=True)
            (folder/"generated_rgb_circuit.py").write_text(program["code"],encoding="utf-8")
    state=analyze(program,raw,stage,profile,request_sha)
    if folder is not None:
        state_path=folder/"state.json";count=0
        if state_path.is_file():
            try:count=int(json.loads(state_path.read_text(encoding="utf-8")).get("execution_count",0))
            except (ValueError,TypeError,json.JSONDecodeError):count=0
        write(state_path,{"version":VERSION,"identity":identity,"execution_count":count+1,"program_sha256":digest(program["code"]),"state":state})
    return state
