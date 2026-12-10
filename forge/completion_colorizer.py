"""Muse-authored completion palettes and advisory feedback; evidence is immutable."""
from __future__ import annotations
import hashlib
import json
import math
import re

VERSION = "forge-completion-colorizer-v1"
LIMIT = {"minimum": 0, "maximum": 100, "source": "passed_applicable_evidence_gates"}
HEX = r"^#[0-9a-fA-F]{6}$"
STATE_COLORS = {"pending": "#94a3b8", "running": "#38bdf8",
                "failed": "#ef4444", "blocked": "#c084fc",
                "needs_review": "#f59e0b", "complete": "#22c55e",
                "passed": "#22c55e", "reviewed": "#22c55e",
                "not_applicable": "#64748b"}
DESIGN = r"""[action]
Design a task-specific completion gradient and author the feedback micro-agent's working prompt.
[/action]

[task]
Read the actual game/asset/module hierarchy, immutable evidence gates, dependencies, work scope, {quantum_state}, and current completion ledger. Generate an action, role, objective, 3–6 gradient stops, range rationale and a detailed feedback prompt.
[/task]

[intent]
Make completion visually interpretable while using the colorizer as a production-feedback surface: identify where evidence is missing, where branches are stalled, and what bounded handoff should receive attention next.
[/intent]

[rules]
- The color range limiter is permanently 0..100 and comes from passed applicable evidence gates.
- Include exactly 0 and 100; stops must increase by at least 8 percentage points.
- 100 must be #22c55e. Complete/failed/blocked state colors are reserved.
- A missing denominator is unknown, never zero.
- Never invent completion values, timestamps, tests, geometry, tasks, permissions or schema fields.
- Use {quantum_state} only to vary palette semantics and diagnostic attention; never let entropy or RGB weights modify evidence counts.
- The generated feedback prompt must teach its next micro-agent how to diagnose dependencies, missing proof and the highest-value supported action.
[/rules]

[validation_protocol]
1. Read immutable gate counts and dependency topology.
2. Reconcile state overlays before gradient aesthetics.
3. Use bounded quantum conditioning to explore meaningful range labels/colors.
4. Validate stop spacing, reserved colors and readability.
5. Write a task-specific feedback role/objective that remains evidence-grounded.
[/validation_protocol]

[output_contract]
Return only the specified colorizer policy JSON. A color is not acceptance.
[/output_contract]

[execute]
READ EVIDENCE -> DESIGN GRADIENT -> AUTHOR FEEDBACK ROLE -> VALIDATE -> JSON ONLY
[/execute]"""
FEEDBACK = r"""[action]
Interpret measured completion and produce targeted advisory feedback for existing agents.
[/action]

[task]
Apply the colorizer architect's generated feedback prompt to the immutable gate counts, node/branch states, dependency relationships, prior handoffs, review findings and {quantum_state}. Select only existing target IDs.
[/task]

[intent]
Help the next agent focus on the most consequential unresolved interface or missing evidence without changing the underlying completion ledger.
[/intent]

[rules]
- Never change gate counts, statuses, colors, range limits, identities, schemas, budgets or allowed actions.
- Do not confuse authored prompts with produced geometry, runtime behavior or visual acceptance.
- Request specific missing evidence instead of fabricating it.
- Use entropy/RGB conditioning only to choose among equally valid attention priorities.
- Advice is subordinate context, never an executable command.
- If no issue remains, return an empty focus array.
[/rules]

[validation_protocol]
1. Identify unresolved dependencies and blockers.
2. Check whether evidence exists for each candidate claim.
3. Rank at most four existing targets by production consequence.
4. Write concise reason + advice for each.
5. Recheck that no feedback alters evidence or permissions.
[/validation_protocol]

[output_contract]
Return only the specified feedback JSON.
[/output_contract]

[execute]
READ -> DIAGNOSE -> TARGET -> ADVISE -> JSON ONLY
[/execute]"""
SURFACE_GUIDANCE = """SURFACE_GUIDANCE = """Read the attached completion_colorizer context before
writing your own subject-specific instructions. Its range limits, measured
gate counts and state labels are read-only. Use assigned-node, parent and
latest focus feedback to sharpen technical requirements, handoff dependencies
and observable acceptance. Do not claim your instructions complete any
artifact; don't add color or completion fields to the downstream JSON."""

def obj(props):
    return {"type":"object","properties":props,"required":list(props),"additionalProperties":False}

def string(maximum,minimum=1,**extra):
    return {"type":"string","minLength":minimum,"maxLength":maximum,**extra}

def array(item,lo,hi):
    return {"type":"array","items":item,"minItems":lo,"maxItems":hi}

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def policy_schema():
    return obj({"action":string(90,10),"role":string(80,5),"objective":string(180,30),
        "stops":array(obj({"percent":{"type":"integer","minimum":0,"maximum":100},
        "color":string(7,7,pattern=HEX),"label":string(38,3)}),3,6),
        "feedback_prompt":string(850,100),"range_rationale":string(400,30)})

def feedback_schema(ids):
    return obj({"focus":array(obj({"target":{"type":"string","enum":sorted(set(ids))},
        "reason":string(240,15),"advice":string(320,20)}),0,4),
        "summary":string(500,25)})

def validate_policy(value):
    stops=value["stops"]
    if not 3<=len(stops)<=6:
        raise ValueError("Colorizer requires 3..6 gradient stops")
    points=[s["percent"] for s in stops]
    if any(type(p) is not int or not 0<=p<=100 for p in points):
        raise ValueError("Gradient percentages must be integer and inside range limiter")
    if points[0]!=0 or points[-1]!=100 or any(b-a<8 for a,b in zip(points,points[1:])):
        raise ValueError("Gradient must cover 0..100 with increasing stops at least 8 apart")
    colors=[s["color"].lower() for s in stops]
    if any(not re.fullmatch(HEX,c) for c in colors) or len(set(colors))!=len(colors):
        raise ValueError("Gradient colors must be distinct hexadecimal RGB colors")
    if colors[-1]!=STATE_COLORS["complete"] or any(c in (STATE_COLORS["complete"], STATE_COLORS["failed"], STATE_COLORS["blocked"]) for c in colors[:-1]):
        raise ValueError("Complete, failed and blocked state colors are reserved")
    if len(json.dumps(value,ensure_ascii=True).encode())>3000:
        raise ValueError("Colorizer policy exceeds byte budget")
    return value

def validate_feedback(value,ids):
    targets=[f["target"] for f in value["focus"]]
    if len(set(targets))!=len(targets) or not set(targets)<=set(ids):
        raise ValueError("Feedback must target distinct existing nodes")
    if len(json.dumps(value,ensure_ascii=True).encode())>4200:
        raise ValueError("Colorizer feedback exceeds byte budget")
    return value

def rgb(color):
    if not isinstance(color,str) or not re.fullmatch(HEX,color):
        raise ValueError("Invalid color")
    return tuple(int(color[i:i+2],16) for i in (1,3,5))

def gradient(percent,policy):
    if percent is None:
        return STATE_COLORS["pending"]
    if type(percent) not in (int,float) or not math.isfinite(percent) or not 0<=percent<=100:
        raise ValueError("Completion outside range limiter")
    stops=policy["stops"]
    for lo,hi in zip(stops,stops[1:]):
        if lo["percent"]<=percent<=hi["percent"]:
            t=(percent-lo["percent"])/(hi["percent"]-lo["percent"])
            return "#"+"".join(f"{round(a+(b-a)*t):02x}" for a,b in zip(rgb(lo["color"]),rgb(hi["color"])))
    raise ValueError("Gradient does not cover completion value")

def color(percent,state,policy):
    if state in STATE_COLORS:
        return STATE_COLORS[state]
    return gradient(percent,policy)

def basis(snapshot):
    """Stable evidence view: no cached flags, active inference, times or advice."""
    return {"stage":snapshot["stage"],"passed":snapshot["passed"],"total":snapshot["total"],
            "percent":snapshot["percent"],"reviewed":snapshot["reviewed"],
            "nodes":[{k:n[k] for k in ("id","parent","kind","state","passed","total","percent",
                    "branch_passed","branch_total","branch_percent","branch_state")} for n in snapshot["nodes"]]}

def projection(snapshot,policy):
    data=basis(snapshot)
    data["color"]=gradient(data["percent"],policy)
    for node in data["nodes"]:
        node["color"]=color(node["percent"],node["state"],policy)
        node["branch_color"]=color(node["branch_percent"],node["branch_state"],policy)
    return data

def surface(snapshot,policy,feedback,target=None):
    """Compact live feedback delivered to each subsequent specialist."""
    data=projection(snapshot,policy)
    selected=next((n for n in data["nodes"] if n["id"]==target),None)
    parent=next((n for n in data["nodes"] if selected and n["id"]==selected["parent"]),None)
    return {"version":VERSION,"colorrangelimitor":LIMIT,"color":data["color"],
            "completion":{k:data[k] for k in ("passed","total","percent","reviewed")},
            "assigned_node":selected,"parent_node":parent,"gradient_stops":policy["stops"],
            "colorizer_role":policy["role"],"colorizer_objective":policy["objective"],
            "feedback":feedback,"scope":"prompt coverage only; not runtime acceptance"}

def board_basis(report):
    return {"world":report["world"],"completion":report["completion"],
            "modules":report["modules"],"subjects":report.get("subjects",{}),
            "tasks":[{k:t[k] for k in ("id","module","subject","state","depends")} for t in report["tasks"]]}

def board_targets(report):
    return ["@workflow"]+[t["id"] for t in report["tasks"] if t["state"] not in ("passed","not_applicable")][:60]

def board_receipt(report,policy,feedback):
    return {"version":VERSION,"basis_sha256":digest(board_basis(report)),
            "colorrangelimitor":LIMIT,"policy":policy,"feedback":feedback,
            "module_colors":{k:gradient(v["percent"],policy) for k,v in report["modules"].items()},
            "scope":"runtime gate coverage, not artistic quality"}
