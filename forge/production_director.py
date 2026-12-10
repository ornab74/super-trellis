"""Evidence-led bounded production supervisor.

It can dispatch the existing mechanic and presentation workers, in that
order when both are selected. It cannot run arbitrary commands or declare
a gate complete. Each worker is reserved before dispatch; a restart never
silently retries an interrupted worker.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import re

import agent_studio
import mechanic_studio
import production_board
import world_qa
import completion_colorizer as colorizer

SCHEMA="forge-production-cycle-v1"
POLICY="""You are the senior production supervisor for an existing playable neural city.
Use only the supplied evidence board and recorded worker outcomes. Progress is
the count of passed, applicable evidence gates, not your opinion of artistic
quality. Identify the highest-value remaining defect and choose a permitted
reviewed worker. The mechanic worker attempts source-preserving decomposition,
wheel reconstruction and visual/motion validation. It cannot segment a fused
mesh. The presentation worker reviews real game frames and selects camera or
lighting presets; it cannot fix geometry or write arbitrary code. Both workers
preserve the original world. Prefer mechanical validation before presentation
when appropriate. Stop when no supported worker can resolve the remaining
defects. Do not claim untested controls, skinning, animations or game quality
are complete. You may invoke each worker only once in the approved cycle.
Return only the schema-valid action, rationale and acceptance condition.
No scripts, paths, commands, network access, or irreversible changes."""

def choose(Forge,root,profile,allowed,report,state):
    engine=Forge._muse_engine()
    schema=engine.obj({"action":engine.enum(allowed+["stop"]),
        "rationale":engine.string(2200,40),"acceptance":engine.string(1600,30)})
    # Bound prompt size even when a library contains hundreds of gates.
    context={"completion":report["completion"],"modules":report["modules"],
             "unresolved":[{k:t[k] for k in ("id","module","subject","label","state","detail")} for t in report["tasks"] if t["state"] not in ("passed","not_applicable")][:60],
             "allowed":allowed,"outcomes":state["workers"]}
    with agent_studio.server(Forge,root,profile):
        if profile in ("studio","deep"):
            targets=colorizer.board_targets(report)
            evidence={"completion":report["completion"],"modules":report["modules"],"subjects":report["subjects"],"unresolved":context["unresolved"],
                      "allowed_workers":allowed,"colorrangelimitor":colorizer.LIMIT,"state_colors":colorizer.STATE_COLORS}
            palette=engine.request_json(colorizer.DESIGN,json.dumps(evidence,ensure_ascii=False),colorizer.policy_schema(),
                stage="nested_prompt_colorizer_design",profile=profile,budget=4096,timeout=900,semantic=colorizer.validate_policy)
            feedback=engine.request_json(colorizer.FEEDBACK,json.dumps({"evidence":evidence,"gradient_policy":palette,
                "allowed_targets":targets,"prior_outcomes":state["workers"]},ensure_ascii=False),colorizer.feedback_schema(targets),
                stage="nested_prompt_colorizer_feedback",profile=profile,budget=4096,timeout=900,
                semantic=lambda value:colorizer.validate_feedback(value,targets))
            receipt=colorizer.board_receipt(report,palette,feedback)
            Forge.atomic_json(root/"worlds"/report["world"]/"production-colorizer.json",receipt)
            state["colorizer"]=receipt
            context["completion_colorizer"]=receipt
            context["prompt_feedback"]=[{"stage":p["stage"],"state":p["status"],"percent":p["percent"],"scope":"prompt authoring only","feedback":p["colorizer"].get("feedback")}
                for p in report.get("prompt_programs",[]) if isinstance(p.get("colorizer"),dict) and p["colorizer"].get("feedback")][:6]
        return engine.request_json(POLICY,json.dumps(context,ensure_ascii=False),schema,
            stage="production_supervisor",profile=profile,budget=4096,timeout=900)

def run(Forge,root,source,frames,profile,output,*,approve=False):
    if not approve:raise PermissionError("Production cycle requires explicit approval")
    if not re.fullmatch(r"[a-z0-9-]{1,56}",source) or source.endswith(("-mech","-qa")):
        raise ValueError("Select an original advanced world slug, at most 56 characters")
    if not 30<=frames<=180 or profile not in ("fast","studio","deep"):
        raise ValueError("Invalid production cycle frames or profile")
    original=root/"worlds"/source
    Forge.recovery_project(root,original)
    if Forge.read_json(original/"world.json",ceiling=8*1024*1024).get("advanced_environment",{}).get("status")!="ready":
        raise ValueError("Finish advanced neural production first")
    output=Forge.validate_work_path(root,Path(output))
    identity={"schema":SCHEMA,"source":source,"world_sha256":Forge.sha256(original/"world.json"),
              "frames":frames,"profile":profile}
    key=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()[:16]
    journal=root/"jobs"/("production-"+key)/"journal.json"
    if journal.exists():
        state=Forge.read_json(journal,ceiling=8*1024*1024)
        if state["identity"]!=identity:raise RuntimeError("Production journal identity changed")
    else:
        state={"identity":identity,"selected":source,"workers":[],"status":"running"}
    def publish():
        Forge.atomic_json(journal,state)
        Forge.atomic_json(output,state)
    publish()
    # A reserved worker without a terminal outcome is not silently restarted:
    # its own recovery command is available to the operator.
    for row in state["workers"]:
        if row["status"]=="running":
            row["status"]="interrupted"
            row["reason"]="Worker reservation persisted before completion; resume its own bounded workflow explicitly."
    publish()
    if state["status"]!="running":return state
    for _ in range(2):
        used={x["action"] for x in state["workers"]}
        allowed=[x for x in ("mechanic","presentation") if x not in used]
        if "presentation" in used:allowed=[]  # canonical order, no destructive cycles
        if not allowed:break
        current=state["selected"]
        report=production_board.snapshot(root,current)
        decision=choose(Forge,root,profile,allowed,report,state)
        state["last_decision"]=decision
        if decision["action"]=="stop":
            publish();break
        action=decision["action"]
        row={"action":action,"input":current,"status":"running","decision":decision,
             "before":report["completion"]}
        state["workers"].append(row);publish()
        try:
            result=(mechanic_studio.run(Forge,root,current,frames,approve=True) if action=="mechanic"
                    else world_qa.run(Forge,root,current,frames,approve=True))
            row["outcome"]=result
            row["status"]=result.get("status","needs_review")
            if row["status"]=="accepted":
                variant=result["variant"]
                if not re.fullmatch(r"[a-z0-9-]{1,64}",variant):raise ValueError("Unexpected worker output")
                state["selected"]=variant
                row["after"]=production_board.snapshot(root,variant)["completion"]
        except (RuntimeError,ValueError,OSError) as exc:
            row["status"]="needs_review"
            row["reason"]=str(exc)[:1800]
        publish()
    final=production_board.snapshot(root,state["selected"])
    state["completion"]=final["completion"]
    state["remaining"]=[{"id":t["id"],"state":t["state"],"label":t["label"]} for t in final["tasks"] if t["state"] not in ("passed","not_applicable")]
    state["status"]="cycle_finished" if state["workers"] and all(x["status"]=="accepted" for x in state["workers"]) else "needs_review"
    state["limitation"]="Cycle outcome describes selected workers only. Unresolved production gates remain visible; no claim of a finished game."
    publish()
    return state
