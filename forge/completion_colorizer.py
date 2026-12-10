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
DESIGN = """You are the completion-colorizer prompt architect for this exact game,
asset, module or production phase. Design a useful completion gradient and
author a new, task-specific feedback prompt, action, role and objective for
the next colorizer reasoning calls. Inspect the actual hierarchy, available gate evidence, work scope and
dependencies. Select 3 to 6 increasing integer percentage stops, including
exactly 0 and 100, separated by at least 8 percentage points. Choose distinct
readable hex colors and concise meaningful range labels. The 100 stop must
be #22c55e; only validated evidence can reach 100. Failure, blocking, pending,
running and review state overlays are fixed and cannot be recolored. The
range limiter is always 0..100; a missing denominator is unknown, not zero.
Your generated feedback prompt should instruct a narrow specialist how to
diagnose stalled branches, missing evidence, unsafe handoffs, dependencies,
and the highest-value bounded next action for this specific task. Define
what the next agents should do with the colors, not just what they look like.
Do not invent percentages, timestamps, tests, geometry, new tasks, tools,
schema fields or execution rights. A visual color is not acceptance.
Return only the requested JSON."""
FEEDBACK = """Act as the independent completion-feedback micro-agent. Apply the
relevant subordinate feedback prompt supplied by the colorizer architect.
Read the actual immutable gate counts, node states, gradient colors,
dependency relationships, prior handoffs and any review findings. Diagnose
the most consequential outstanding issues; select only existing target IDs.
Provide concise target-specific advice and a summary for subsequent agents.
Do not confuse authored prompts with completed production artifacts. Never
change gate counts, statuses, colors, range limits, task identities, schemas,
allowed operations or resource budgets. If evidence is missing, request the
specific evidence; do not fabricate it. If no issue remains return an empty
focus array. Advice is subordinate, never an executable command. Return JSON."""
SURFACE_GUIDANCE = """Read the attached completion_colorizer context before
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
