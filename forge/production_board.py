#!/usr/bin/env python3
"""Read-only evidence-based production board, safe to run during GPU work.

No model calls, shell execution or writes. Percentages measure passed
applicable gates, not an estimate of artistic quality or remaining time.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time

SCHEMA="forge-production-board-v1"
ID=re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
ROLES=("tower","midrise","corner_shop","stop_sign","streetlamp","signal_housing",
       "bike_body","bike_wheel","bike_fork","bike_handlebar")
SURFACES=("asphalt","sidewalk")
STATES=("passed","pending","failed","blocked","needs_review","not_applicable")
MATERIAL_DRIVERS={"surface_scroll","emission_pulse"}

class Evidence:
    def __init__(self,base):
        self.base=Path(base).resolve()
        self.cache={}
    def path(self,path):
        p=Path(path)
        if not p.is_absolute():p=self.base/p
        if p.is_symlink() or not p.resolve().is_relative_to(self.base):
            raise ValueError("Evidence path outside the workspace")
        return p
    def read(self,path):
        try:
            p=self.path(path)
            if not p.is_file() or p.stat().st_size>16*1024*1024:return None
            data=json.loads(p.read_text(encoding="utf8"))
            return data if isinstance(data,dict) else None
        except (ValueError,OSError):return None
    def hash(self,path):
        p=self.path(path)
        st=p.stat()
        key=(str(p),st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
        if key not in self.cache:
            h=hashlib.sha256()
            with p.open("rb") as f:
                for chunk in iter(lambda:f.read(4*1024*1024),b""):h.update(chunk)
            after=p.stat()
            if (after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns)!=(st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns):
                raise OSError("Evidence changed during hashing")
            self.cache[key]=h.hexdigest()
            # Bound memory in a long-running watch session.
            if len(self.cache)>4096:self.cache={key:self.cache[key]}
        return self.cache[key]
    def match(self,path,sha):
        if not isinstance(sha,str) or not re.fullmatch(r"[0-9a-f]{64}",sha):return False
        try:return self.hash(path)==sha
        except (OSError,ValueError):return False
    def relative(self,path):
        try:return self.path(path).relative_to(self.base).as_posix()
        except (ValueError,OSError):return "unavailable"

class Board:
    def __init__(self,world):
        self.world=world
        self.tasks=[]
        self.index={}
        self.notes=[]
    def add(self,id,module,subject,label,state="pending",evidence="",depends=(),detail=""):
        if id in self.index or state not in STATES:raise ValueError("Invalid duplicate production task")
        if any(d not in self.index for d in depends):raise ValueError("Unknown task dependency")
        declared=state
        if state=="passed" and any(self.index[d]["state"]!="passed" for d in depends):
            state="blocked"
            detail=("Dependent proof exists but prerequisite evidence is incomplete. "+detail).strip()
        elif state=="pending" and any(self.index[d]["state"] in ("failed","blocked","needs_review") for d in depends):
            state="blocked"
        task={"id":id,"module":module,"subject":subject,"label":label,"state":state,
            "declared_state":declared,"evidence":evidence,"depends":list(depends),"detail":detail}
        self.tasks.append(task);self.index[id]=task
        return id
    @staticmethod
    def counts(tasks):
        selected=[t for t in tasks if t["state"]!="not_applicable"]
        passed=sum(t["state"]=="passed" for t in selected)
        return {"passed":passed,"total":len(selected),"percent":round(100*passed/len(selected),1) if selected else None,
            **{s:sum(t["state"]==s for t in tasks) for s in STATES if s!="passed"}}
    def report(self):
        modules={}
        subjects={}
        for t in self.tasks:
            modules.setdefault(t["module"],[]).append(t)
            subjects.setdefault(t["subject"],[]).append(t)
        ready=[t["id"] for t in self.tasks if t["state"]=="pending" and all(self.index[d]["state"]=="passed" for d in t["depends"])]
        return {"schema":SCHEMA,"world":self.world,"completion":self.counts(self.tasks),
            "modules":{k:self.counts(v) for k,v in modules.items()},
            "subjects":{k:self.counts(v) for k,v in subjects.items()},
            "tasks":self.tasks,"ready_tasks":ready,"notes":self.notes,
            "definition":"One passed gate equals one completed applicable task. Unsupported required work remains blocked. Scope may expand as Muse plans new components; percentages are not subjective quality or time remaining."}

def verified(ev,path,sha):
    return "passed" if ev.match(path,sha) else "failed"

def accepted_audit(ev,path):
    data=ev.read(path) or {}
    return any(isinstance(x,dict) and x.get("status")=="accepted" and isinstance(x.get("accepted_proposal"),dict) for x in data.get("attempts",[]))

def agent_part(ev,world,aid,mesh,result):
    ext=".glb" if mesh["kind"]=="mesh" else ".png"
    filename="engine.glb" if ext==".glb" else "surface.png"
    target=world/"godot/assets/agent"/aid/(mesh["id"]+ext)
    # The finalized receipt is authoritative when present; otherwise inspect
    # the current graph's per-part checkpoint while the job is producing it.
    for row in (result or {}).get("parts",[]):
        if row.get("id")==mesh["id"]:
            return verified(ev,target,row.get("sha256")),str(row.get("receipt",""))
    parent=world/"agent/assets"/aid/"provenance"/mesh["id"]
    if parent.is_dir() and not parent.is_symlink():
        for path in sorted(parent.glob("*/receipt.json")):
            rec=ev.read(path)
            if rec and rec.get("identity",{}).get("prompt")==mesh.get("prompt"):
                expected=rec.get("files",{}).get(filename)
                if ev.match(target,expected):return "passed",ev.relative(path)
    return "pending",""

def agent_board(ev,world,b):
    folder=world/"agent"
    manifest=ev.read(folder/"manifest.json")
    plan=b.add("agent:plan","planning","project","Muse production allocation", "passed" if manifest and manifest.get("objects") else "pending",ev.relative(folder/"manifest.json"))
    if not manifest:
        b.notes.append("Object and component counts are not yet known; the denominator will expand after planning.")
        return
    for asset in manifest.get("objects",[]):
        aid=asset.get("id","")
        if not ID.fullmatch(aid):continue
        storage=folder/"assets"/aid
        result=ev.read(storage/"result.json")
        work=ev.read(storage/"working.json")
        graph=(result or work or {}).get("graph") or ev.read(storage/"original-graph.json")
        graph_id=b.add(aid+":graph","planning",aid,"Component graph", "passed" if graph else "pending",ev.relative(storage/"original-graph.json"),(plan,))
        if not graph:continue
        parts=[]
        for mesh in graph.get("meshes",[]):
            mid=mesh.get("id","")
            if not ID.fullmatch(mid):continue
            state,evidence=agent_part(ev,world,aid,mesh,result)
            parts.append(b.add(aid+":mesh:"+mid,"models",aid,mesh.get("label",mid)+" — verified neural bytes",state,evidence,(graph_id,)))
        # In-progress trial is eligible only when its candidate matches the
        # current graph; never credit a superseded repair's render.
        current_render=(result or {}).get("render")
        current_review=(result or {}).get("review")
        if not current_render:
            for trial in sorted(storage.glob("attempt-*"),key=lambda x:x.stat().st_mtime_ns,reverse=True):
                candidate=ev.read(trial/"candidate.json")
                if candidate and candidate.get("graph")==graph and candidate.get("presentation")==((work or {}).get("presentation","neutral")):
                    current_render=ev.read(trial/"render-receipt.json")
                    current_review=ev.read(trial/"review.json")
                    if current_render:break
        render=current_render or {}
        last=(render.get("samples") or [{}])[-1]
        images=render.get("images",[])
        pictures=len(images)==3 and all(ev.match(world/im.get("path",""),im.get("sha256")) for im in images)
        scene=world/"godot/scenes/agent"/(aid+".tscn")
        scene_graph=ev.read(scene.with_suffix(".json"))
        expected_graph=dict(graph)
        if scene_graph:
            # Compiler may reorder the DAG but must preserve the node records.
            expected_graph["nodes"]=sorted(graph.get("nodes",[]),key=lambda n:n["id"])
            scene_graph=dict(scene_graph);scene_graph["nodes"]=sorted(scene_graph.get("nodes",[]),key=lambda n:n["id"])
        compiled=scene.is_file() and scene_graph==expected_graph
        assembly=b.add(aid+":assembly","assembly",aid,"Reusable component scene", "passed" if compiled else "pending",ev.relative(scene),tuple(parts+[graph_id]))
        instance_state="passed" if pictures and render.get("gates",{}).get("visual_instances") is True else ("failed" if current_render and not render.get("ok") else "pending")
        runtime=b.add(aid+":render","rendering",aid,"Real Godot viewport samples",instance_state,ev.relative(storage/"result.json"),(assembly,))
        details={d.get("id"):d for d in last.get("joint_details",[])}
        motion_tasks=[]
        for node in graph.get("nodes",[]):
            driver=node.get("driver")
            if driver=="fixed":continue
            nid=node.get("id","");row=details.get(nid,{})
            module="surface_animation" if driver in MATERIAL_DRIVERS else "rigging"
            gate=b.add(aid+":driver:"+nid,module,aid,nid+" / "+str(driver),
                "passed" if pictures and row.get("driver")==driver and row.get("changed") is True and row.get("peak_delta",0)>0 else ("failed" if row else "pending"),
                ev.relative(storage/"result.json"),(runtime,),"Per-driver transform or material parameter exercise, not an artistic-quality guarantee.")
            motion_tasks.append(gate)
        lights={d.get("id"):d for d in last.get("light_details",[])}
        light_tasks=[]
        for light in graph.get("lights",[]):
            lid=light.get("id","");row=lights.get(lid,{})
            okay=pictures and row.get("on_seen") is True and (light.get("mode")=="always" or row.get("off_seen") is True)
            light_tasks.append(b.add(aid+":light:"+lid,"controls",aid,lid+" / "+str(light.get("mode")),
                "passed" if okay else ("failed" if row else "pending"),ev.relative(storage/"result.json"),(runtime,)))
        for i,interaction in enumerate(graph.get("interactions",[])):
            b.add(aid+":interaction:"+str(i),"controls",aid,"Gameplay integration: "+interaction,
                "needs_review","",tuple(motion_tasks+light_tasks or [runtime]),
                "Lab input exercise is not a verified game-specific control binding.")
        strategy=graph.get("strategy")
        if strategy in ("skeletal_required","deformation_required"):
            b.add(aid+":skin","rigging",aid,"Required "+strategy.replace("_"," "),"blocked","",(assembly,),
                "No validated continuous deformation/weighting backend in this release.")
        qa_state="passed" if result and result.get("status")=="accepted" and render.get("ok") and pictures and (current_review or {}).get("action")=="accept" else ("needs_review" if result else "pending")
        b.add(aid+":visual","visual_review",aid,"Muse acceptance of actual rendered prototype",qa_state,ev.relative(storage/"result.json"),tuple([runtime]+motion_tasks+light_tasks))
    summary=ev.read(folder/"summary.json")
    if summary:
        b.notes.append(f"Agent generation calls: {summary.get('generation_calls','?')}; repair calls: {summary.get('repair_calls','?')}; deferred: {len(summary.get('deferred',[]))}.")
    b.add("agent:archive","delivery","project","Archive present", "passed" if (world.parent/(world.name+".zip")).is_file() and summary else "pending",detail="Archive presence is not transfer verification.")

def role_state(ev,world,role,receipt,surface=False):
    filename=role+(".png" if surface else ".glb")
    target=world/"godot/assets/environment"/filename
    field="tile_sha256" if surface else "engine_sha256"
    key="surfaces" if surface else "meshes"
    for row in (receipt or {}).get(key,[]):
        if row.get("role")==role:return verified(ev,target,row.get(field)),ev.relative(world/"advanced/environment-receipt.json")
    path=world/"advanced/cache"/role/"receipt.json"
    rec=ev.read(path)
    if rec:
        # A committed inference checkpoint is meaningful even before final
        # binding; verify its actual cache bytes.
        cache=path.parent/("tile.png" if surface else "engine.glb")
        if ev.match(target,rec.get(field)) or ev.match(cache,rec.get(field)):
            return "passed",ev.relative(path)
        return "failed",ev.relative(path)
    return "pending",""

def capture(ev,folder,world):
    receipt=ev.read(folder/"capture_receipt.json")
    if not receipt:return "pending",{}
    if receipt.get("world_manifest_sha256") and not ev.match(world/"world.json",receipt["world_manifest_sha256"]):
        return "needs_review",receipt
    if not ev.match(folder/"screenshot.png",receipt.get("screenshot_sha256")) or not ev.match(folder/"playthrough.mp4",receipt.get("video_sha256")):
        return "failed",receipt
    return "passed",receipt

def world_board(ev,world,b,captures):
    advanced=world/"advanced"
    doc=ev.read(world/"world.json") or {}
    bp=doc.get("blueprint",{})
    config=doc.get("advanced_environment",{})
    receipt=ev.read(advanced/"environment-receipt.json")
    is_advanced=(advanced/"identity.json").is_file()
    plan=b.add("world:plan","planning","project","Validated world blueprint","passed" if bp.get("entities") else "pending",ev.relative(world/"world.json"))
    all_models=[]
    for entity in bp.get("entities",[]):
        eid=entity.get("id","")
        if not ID.fullmatch(eid) or eid=="rigged_bike":continue
        asset=ev.read(world/(eid+".asset.json"))
        target=world/"godot/assets"/(eid+".glb")
        sha=(asset or {}).get("engine_sha256") or (asset or {}).get("glb_sha256")
        state=verified(ev,target,sha) if asset else "pending"
        all_models.append(b.add("world:entity:"+eid,"models",eid,"Bound neural entity",state,ev.relative(world/(eid+".asset.json")),(plan,)))
    if is_advanced:
        art=b.add("advanced:art","planning","project","Muse art direction","passed" if (ev.read(advanced/"plan.json") or accepted_audit(ev,advanced/"muse-art-audit.json")) else "pending",ev.relative(advanced/"muse-art-audit.json"),(plan,))
        final_plan=ev.read(advanced/"plan.json")
        approved={row.get("role"):row for row in (final_plan or {}).get("plan",{}).get("assets",{}).get("assets",[]) if isinstance(row,dict)}
        role_folder=advanced/"role-dossiers"
        dossier_identity=ev.read(role_folder/"identity.json")
        per_role={}
        if dossier_identity:
            for role in ROLES+SURFACES:
                file=role_folder/(role+".json")
                dossier=ev.read(file)
                value=(dossier or {}).get("result",{})
                okay=(isinstance(value,dict) and value.get("role")==role
                      and (dossier or {}).get("version")=="forge-advanced-dossiers-v1"
                      and isinstance((dossier or {}).get("identity"),str)
                      and bool(re.fullmatch(r"[0-9a-f]{64}",dossier["identity"]))
                      and isinstance(value.get("production_spec"),str)
                      and 150<=len(value["production_spec"])<=8000
                      and isinstance(value.get("prompt"),str)
                      and 100<=len(value["prompt"])<=1250
                      and isinstance(value.get("acceptance_checks"),list)
                      and len(value["acceptance_checks"])>=3)
                if final_plan:
                    okay=okay and role in approved and value["prompt"]==approved[role].get("prompt")
                state="passed" if okay else ("failed" if file.is_file() else "pending")
                per_role[role]=b.add("advanced:dossier:"+role,"planning",role,"Individual production dossier",state,ev.relative(file),(art,),
                    "Validated planning checkpoint only; not a generated mesh or passed runtime test.")
        briefs=b.add("advanced:briefs","planning","project","Neural part briefs","passed" if (final_plan or accepted_audit(ev,advanced/"muse-assets-audit.json") or (per_role and all(b.index[key]["state"]=="passed" for key in per_role.values()))) else "pending",ev.relative(role_folder/"index.json" if per_role else advanced/"muse-assets-audit.json"),tuple([art]+list(per_role.values())))
        motion=b.add("advanced:motion","planning","project","Reviewed motion preset","passed" if ev.read(advanced/"plan.json") else "pending",ev.relative(advanced/"plan.json"),(briefs,))
        for role in ROLES+SURFACES:
            state,evidence=role_state(ev,world,role,receipt,role in SURFACES)
            all_models.append(b.add("advanced:role:"+role,"materials" if role in SURFACES else "models",role,"Verified generated visual",state,evidence,(briefs,)))
        environment=b.add("advanced:assembly","assembly","project","Advanced environment manifest","passed" if receipt and config.get("status")=="ready" else "pending",ev.relative(advanced/"environment-receipt.json"),tuple(all_models+[motion]))
    else:environment=plan
    original_state,original=capture(ev,captures,world)
    gameplay=b.add("world:gameplay","rendering","player_asset","Actual gameplay capture",original_state,ev.relative(captures/"capture_receipt.json"),(plan,))
    samples=original.get("hero_framing_samples",[])
    b.add("world:movement","controls","player_asset","Automatic movement exercise","passed" if original_state=="passed" and samples and samples[-1].get("traveled_m",0)>0 else "pending",ev.relative(captures/"capture_receipt.json"),(gameplay,),"Manual input/gameplay validation is separate.")
    if is_advanced:
        state,rig=capture(ev,captures/"rigged-preview",world)
        if state!="passed":
            # A mechanic attempt has its own receipt and selected snapshot.
            summary=ev.read(world/"mechanic/summary.json") or {}
            if summary.get("selected_round") is not None:
                state,rig=capture(ev,captures/("mechanic-round-"+str(summary["selected_round"])),world)
        rig_render=b.add("advanced:rig_capture","rendering","rigged_bike","Articulated gameplay capture",state,ev.relative(captures/"rigged-preview/capture_receipt.json"),(environment,))
        samples=rig.get("hero_framing_samples",[])
        for key,label in (("front_roll_rad","Front wheel spin"),("rear_roll_rad","Rear wheel spin")):
            okay=len(samples)>=2 and samples[-1].get(key,0)-samples[0].get(key,0)>.1
            b.add("bike:"+key,"rigging","rigged_bike",label,"passed" if state=="passed" and okay else "pending",ev.relative(captures/"rigged-preview/capture_receipt.json"),(rig_render,))
        okay=bool(samples and samples[-1].get("peak_abs_steering_rad",0)>.005)
        b.add("bike:steering","rigging","rigged_bike","Front steering exercise","passed" if state=="passed" and okay else "pending",depends=(rig_render,))
        for key,label in (("headlight_ever_on","Headlight emitter"),("brake_light_ever_on","Brake emitter")):
            b.add("bike:"+key,"controls","rigged_bike",label,"passed" if state=="passed" and samples and samples[-1].get(key) is True else "pending",depends=(rig_render,))
        b.add("bike:manual","controls","rigged_bike","Manual throttle, brake, steer and light controls","needs_review",depends=(rig_render,),detail="No manual/input-injection acceptance receipt yet.")
        b.add("bike:suspension","rigging","rigged_bike","Physical suspension and contact","blocked",detail="Rigid articulation is not suspension dynamics.")
    menu=ev.read(captures/"neural-interface/capture_receipt.json")
    menu_ok=menu and ev.match(captures/"neural-interface/interface_screenshot.png",menu.get("sha256")) and ev.match(captures/"neural-interface/interface_video.mp4",menu.get("video_sha256"))
    b.add("world:menu","rendering","interface","Actual neural menu capture","passed" if menu_ok else ("failed" if menu else "pending"),ev.relative(captures/"neural-interface/capture_receipt.json"))
    if (world/"mechanic/identity.json").is_file():
        report=ev.read(world/"mechanic/components.json")
        partition=ev.read(world/"mechanic/partition.json")
        summary=ev.read(world/"mechanic/summary.json")
        source_ok=report and ev.match(world/"godot/assets/player_asset.glb",report.get("source_sha256"))
        scan=b.add("mechanic:scan","deconstruction","source_hero","Topology and component inventory","passed" if source_ok else "pending",ev.relative(world/"mechanic/components.json"))
        conserved=source_ok and partition and report.get("source_triangles")==partition.get("triangles") and ev.match(world/"mechanic/components.glb",partition.get("sha256"))
        split=b.add("mechanic:partition","deconstruction","source_hero","Conserved triangle partition","passed" if conserved else "pending",ev.relative(world/"mechanic/partition.json"),(scan,))
        b.add("mechanic:pair","rigging","source_hero","Independent source wheel candidates","passed" if report and report.get("wheel_pairs") else ("blocked" if report else "pending"),depends=(split,),detail="Fused geometry requires semantic segmentation; a topology split cannot invent parts.")
        selected=summary.get("selected_round") if summary else None
        assembly=ev.read(world/"mechanic"/f"round-{selected}"/"assembly.json") if selected is not None else None
        accepted=summary and summary.get("status")=="accepted" and assembly and ev.match(world/"godot/assets/rigged_bike.glb",assembly.get("sha256"))
        b.add("mechanic:qa","visual_review","rigged_bike","Source-preserving reconstruction accepted","passed" if accepted else ("needs_review" if summary else "pending"),ev.relative(world/"mechanic/summary.json"),(split,rig_render) if is_advanced else (split,))
    review=ev.read(world/"qa/summary.json")
    b.add("world:visual","visual_review","project","Screenshot-guided presentation acceptance","passed" if review and review.get("status")=="accepted" and original_state=="passed" else ("needs_review" if review else "pending"),ev.relative(world/"qa/summary.json"),(gameplay,))
    b.add("world:archive","delivery","project","Archive present","passed" if (world.parent/(world.name+".zip")).is_file() else "pending",detail="Archive presence is not transfer verification.")

def snapshot(home,slug,evidence=None):
    if not ID.fullmatch(slug):raise ValueError("Invalid world slug")
    home=Path(home).expanduser().resolve()
    ev=evidence or Evidence(home)
    world=ev.path(home/"worlds"/slug)
    if not world.is_dir():raise ValueError("World is not present: "+slug)
    b=Board(slug)
    if (world/"agent/identity.json").is_file():agent_board(ev,world,b)
    else:world_board(ev,world,b,home/"captures"/slug)
    report=b.report()
    # Prompt progress is separate planning telemetry, not a new runtime gate.
    # Read only bounded receipts under this world, including unfinished tasks.
    programs=[]
    for path in world.glob("**/*.nested/*/progress.json"):
        if len(programs)>=128:
            report["notes"].append("Prompt progress display capped at 128 task receipts.")
            break
        data=ev.read(path)
        if (data and data.get("schema")=="forge-prompt-mesh-v1"
                and isinstance(data.get("nodes"),list) and len(data["nodes"])<=40):
            programs.append({"path":ev.relative(path),**data})
    report["prompt_programs"]=sorted(programs,key=lambda x:str(x.get("stage","")))
    # Standalone board is streamed over SSH; validate the receipt locally without imports.
    color_receipt=ev.read(world/"production-colorizer.json")
    basis={"world":report["world"],"completion":report["completion"],"modules":report["modules"],"subjects":report["subjects"],
           "tasks":[{k:t[k] for k in ("id","module","subject","state","depends")} for t in report["tasks"]]}
    fingerprint=hashlib.sha256(json.dumps(basis,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
    if color_receipt and color_receipt.get("version")=="forge-completion-colorizer-v1" and color_receipt.get("basis_sha256")==fingerprint and _valid_stops(color_receipt.get("policy")):
        report["production_colorizer"]=color_receipt
    return report

def _color_enabled():
    return "NO_COLOR" not in os.environ and os.environ.get("TRELLIS_COLOR")!="never" and (os.environ.get("TRELLIS_COLOR")=="always" or sys.stdout.isatty())

def _paint(value,rgb):
    return f"\033[38;2;{rgb[0]};{rgb[1]};{rgb[2]}m{value}\033[0m" if _color_enabled() else value

def _valid_stops(policy):
    stops=policy.get("stops") if isinstance(policy,dict) else None
    if not isinstance(stops,list) or not 3<=len(stops)<=6 or not all(isinstance(s,dict) and type(s.get("percent")) is int and isinstance(s.get("color"),str) and re.fullmatch(r"#[0-9a-fA-F]{6}",s["color"]) for s in stops):return False
    points=[s["percent"] for s in stops]; colors=[s["color"].lower() for s in stops]
    return points[0]==0 and points[-1]==100 and all(y-x>=8 for x,y in zip(points,points[1:])) and len(set(colors))==len(colors) and colors[-1]=="#22c55e" and not set(colors[:-1])&{"#22c55e","#ef4444","#c084fc"}

def _gradient(percent,policy=None):
    if _valid_stops(policy):
        value=max(0,min(100,float(percent or 0)))
        for lo,hi in zip(policy["stops"],policy["stops"][1:]):
            if lo["percent"]<=value<=hi["percent"]:
                t=(value-lo["percent"])/(hi["percent"]-lo["percent"])
                return tuple(round(int(lo["color"][i:i+2],16)+(int(hi["color"][i:i+2],16)-int(lo["color"][i:i+2],16))*t) for i in (1,3,5))
    p=max(0,min(100,float(percent or 0)))/100
    a,b,t=((239,68,68),(245,158,11),p*2) if p<=.5 else ((245,158,11),(34,197,94),(p-.5)*2)
    return tuple(round(x+(y-x)*t) for x,y in zip(a,b))

def _bar(percent,width=20,policy=None):
    n=int(max(0,min(100,float(percent or 0)))*width/100)
    return "".join(_paint("#",_gradient(100*(i+1)/width,policy)) if i<n else _paint(".",(100,116,139)) for i in range(width))

def _safe(value,limit=100):
    return "".join(c if c.isprintable() else "?" for c in str(value))[:limit]

def _status(state):
    palette={"passed":(34,197,94),"reviewed":(34,197,94),"complete":(34,197,94),
             "authored":(245,158,11),"needs_review":(245,158,11),"running":(56,189,248),
             "blocked":(192,132,252),"failed":(239,68,68),"pending":(148,163,184)}
    return _paint(_safe(state,20),palette.get(state.strip(),(148,163,184)))

def _legend(policy):
    if not _valid_stops(policy):return ""
    return " | ".join(_paint(f"{s['percent']}% {_safe(s.get('label'),38)}",_gradient(s["percent"],policy)) for s in policy["stops"])

def print_prompt_programs(report,scope):
    programs=report.get("prompt_programs",[])
    if scope=="prompts" or scope=="all":
        selected=programs
    else:
        selected=[p for p in programs if scope in (p.get("stage"),p.get("identity"))]
    if not selected:
        if scope=="prompts":print("No expanded PromptMesh progress receipts found for this world yet.")
        return
    print("\nPROMPTMESH | Live specialist and micro-agent completion (planning only)")
    for p in selected:
        pct=p.get("percent")
        if pct is not None and type(pct) not in (int,float):continue
        status=p.get("status","pending")
        if not isinstance(status,str):continue
        colorizer=p.get("colorizer") if isinstance(p.get("colorizer"),dict) else {}
        policy=colorizer.get("policy")
        print(f"  {_safe(p.get('stage'))} [{_bar(pct,policy=policy)}] {pct if pct is not None else '?'}% "
              f"{_status(status)} | {_safe(p.get('micro_agents',0))} micro-agents | {_safe(p.get('active'))}")
        for node in p["nodes"]:
            if not isinstance(node,dict):continue
            value,branch,depth=node.get("percent"),node.get("branch_percent"),node.get("depth")
            state=node.get("state","pending")
            if type(value) not in (int,float) or type(branch) not in (int,float) or type(depth) is not int or not isinstance(state,str):continue
            kind="micro" if node.get("kind")=="micro_agent" else "specialist"
            branch_state=node.get("branch_state","partial")
            branch_label=f"{branch:5.1f}%"
            if isinstance(branch_state,str) and branch_state in ("failed","blocked","running","needs_review"):
                branch_label+=" "+_status(branch_state)
            print(f"    {'  '*max(0,min(depth,8))}{kind:10} {_safe(node.get('label'),50)} "
                  f"[{_bar(value,10,policy)}] {value:5.1f}% | branch {branch_label} | {_status(state)}")
        if colorizer:
            print(f"    Colorizer: {colorizer.get('passed',0)}/{colorizer.get('total',0)} feedback gates | range 0..100")
            if _valid_stops(policy):print("    Gradient: "+_legend(policy))
            feedback=colorizer.get("feedback")
            if isinstance(feedback,dict):
                print("    Feedback: "+_safe(feedback.get("summary"),240))
                for focus in (feedback.get("focus") if isinstance(feedback.get("focus"),list) else [])[:4]:
                    if isinstance(focus,dict):print("      "+_safe(focus.get("target"),64)+": "+_safe(focus.get("advice"),200))
    print("Prompt coverage reflects authored nodes and a whole-tree review; it does not prove mesh, rig or gameplay acceptance.")

def print_report(report,scope="all"):
    completion=report["completion"]
    print("TRELLIS FORGE | PRODUCTION CONTROL | "+report["world"])
    if scope=="prompts":
        print_prompt_programs(report,scope)
        return
    print(f"Verified gate completion: {completion['percent']}% ({completion['passed']}/{completion['total']})")
    production_colorizer=report.get("production_colorizer",{})
    production_policy=production_colorizer.get("policy")
    for module,row in report["modules"].items():
        percent=row["percent"]
        bar=_bar(percent,policy=production_policy)
        label="   n/a" if percent is None else f"{percent:6.1f}%"
        print(f"{module:20} [{bar}] {label}  {row['passed']}/{row['total']}")
    if production_colorizer:
        print("Workflow gradient: "+_legend(production_policy))
        feedback=production_colorizer.get("feedback")
        if isinstance(feedback,dict):print("Workflow colorizer: "+_safe(feedback.get("summary"),240))
    print("\nPer-asset / subject completion:")
    for subject,row in report["subjects"].items():
        if scope=="all" or scope==subject:
            label="   n/a" if row["percent"] is None else f"{row['percent']:6.1f}%"
            print(f"  {subject[:36]:36} [{_bar(row['percent'],12,production_policy)}] {label} ({row['passed']}/{row['total']})")
    print("\nTask evidence:")
    for row in report["tasks"]:
        if scope!="all" and scope not in (row["module"],row["subject"]):continue
        label=" ".join(str(row["label"]).split())
        label="".join(c if c.isprintable() else "?" for c in label)
        print(f"{_status(row['state'].ljust(13))} {row['subject'][:22]:22} {label[:100]}")
    print_prompt_programs(report,scope)
    print("\nReady tasks: "+(", ".join(report["ready_tasks"]) or "none"))
    for note in report["notes"]:print("NOTE: "+note)
    print("\nProgress is evidence coverage, not visual quality, estimated time, or a guarantee of production readiness.")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home",type=Path,default=Path.home()/"trellis-forge")
    parser.add_argument("--world",required=True)
    parser.add_argument("--scope",default="all")
    parser.add_argument("--json",action="store_true")
    parser.add_argument("--watch",action="store_true")
    args=parser.parse_args()
    ev=Evidence(args.home)
    try:
        while True:
            report=snapshot(args.home,args.world,ev)
            if args.watch and not args.json and _color_enabled():print("\033[2J\033[H",end="")
            if args.json:print(json.dumps(report,indent=2))
            else:print_report(report,args.scope)
            if not args.watch:return 0
            sys.stdout.flush();time.sleep(4)
    except KeyboardInterrupt:return 0
    except (ValueError,OSError) as exc:
        print("Production board: "+str(exc),file=sys.stderr);return 2

if __name__=="__main__":raise SystemExit(main())
