"""Checkpointed, opt-in Muse asset-production agent.

The agent chooses a bounded asset library, produces typed component graphs,
uses the existing pinned neural workers, renders genuine Godot previews and
requests targeted repairs. Model replies are data, never executable scripts.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time

import agent_contract as contract
import prompt_specialists as specialists

MAX_REPAIRS=contract.REPAIR_LIMIT
SOURCE=Path(__file__).resolve().parent

def digest_json(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()

def read(Forge,path):
    return Forge.read_json(path,ceiling=8*1024*1024)

def checkpoint(Forge,path,schema,engine,semantic,produce):
    if path.exists():
        data=read(Forge,path)
        engine.check_schema(data,schema)
        semantic(data)
        print("[Agent] Reusing validated "+path.name,flush=True)
        return data
    data=produce()
    engine.check_schema(data,schema)
    semantic(data)
    Forge.atomic_json(path,data)
    return data

@contextmanager
def server(Forge,root,profile,vision=False):
    if (root/"jobs/muse.pid.json").exists():
        raise RuntimeError("Another Muse server is recorded; stop the other job first")
    Forge.muse_serve(root,approve=True,profile=profile,vision=vision)
    try:
        yield
    finally:
        Forge.muse_stop(root)

def verify_vision(Forge,root,world,engine,evidence_dir=None):
    """Do not accept text-only guesses as proof that image input is working."""
    from PIL import Image,ImageDraw
    colors={"red":(215,25,25),"green":(20,180,45),"blue":(25,60,220),"yellow":(230,210,30)}
    keys=list(colors)
    left=secrets.choice(keys)
    right=secrets.choice([x for x in keys if x!=left])
    shape=secrets.choice(["circle","triangle","square"])
    image=Image.new("RGB",(640,360),(245,245,245))
    draw=ImageDraw.Draw(image)
    draw.rectangle((65,80,255,280),fill=colors[left])
    if shape=="circle":draw.ellipse((385,80,575,280),fill=colors[right])
    elif shape=="triangle":draw.polygon(((480,70),(380,280),(580,280)),fill=colors[right])
    else:draw.rectangle((385,80,575,280),fill=colors[right])
    evidence_dir=Path(evidence_dir) if evidence_dir is not None else world/"agent"
    evidence_dir.mkdir(parents=True,exist_ok=True)
    path=evidence_dir/"vision-probe.png"
    image.save(path)
    expected={"left":left,"right":right,"right_shape":shape}
    schema=engine.obj({"left":engine.enum(keys),"right":engine.enum(keys),"right_shape":engine.enum(["circle","triangle","square"])})
    def semantic(value):
        if value!=expected:raise ValueError("Incorrect visual probe; no verified image understanding")
    with server(Forge,root,"studio",vision=True):
        result=engine.request_json(
            "Inspect the actual image. Identify the left shape's color and the right shape's color and geometric shape. Return only JSON.",
            "What colors and right-side shape do you see?",schema,stage="agent_vision_probe",profile="studio",
            images=(path,),semantic=semantic,audit_path=evidence_dir/"vision-probe-audit.json",timeout=600)
    Forge.atomic_json(evidence_dir/"vision-probe-receipt.json",{"ok":True,"image_sha256":Forge.sha256(path),
        "expected":expected,"observed":result,"projector_sha256":engine.VISION_SHA256,
        "limitation":"Simple image-input test; not a benchmark of general visual accuracy"})
    print("[Agent] Actual image-input probe passed",flush=True)

def planning(Forge,root,world,brief,budget,profile,engine):
    folder=world/"agent"
    manifest_schema=contract.manifest_schema(engine,budget)
    manifest_path=folder/"manifest.json"
    manifest_semantic=lambda d:contract.validate_manifest(d,budget)
    original_context={"brief":brief,"max_unique_visual_parts":budget,"categories":contract.CATEGORIES,
        "supported_motion_drivers":contract.DRIVERS,"light_modes":contract.LIGHT_MODES,"repair_budget":MAX_REPAIRS}
    rich=profile in ("studio","deep")
    # Keep accepted manifests and finalized graphs immutable. New dossiers are
    # checkpointed independently so a retry cannot erase accepted work.
    with server(Forge,root,profile):
        requirements=None
        if rich and (not manifest_path.exists() or (folder/"specialists/requirements.json").exists()):
            requirements=specialists.requirements(Forge,engine,folder/"specialists",original_context,profile)
        context={**original_context,"requirements_dossier":requirements}
        manifest=checkpoint(Forge,manifest_path,manifest_schema,engine,manifest_semantic,
            lambda:engine.request_json(contract.DIRECTOR_POLICY,json.dumps(context,ensure_ascii=False),manifest_schema,
                stage="agent_production_director",profile=profile,budget=8192,timeout=1200,
                semantic=manifest_semantic,audit_path=folder/"director-audit.json"))
        graphs={}
        for asset in manifest["objects"]:
            aid=asset["id"]
            schema=contract.graph_schema(engine,asset["slots"])
            semantic=lambda d,a=asset:contract.validate_graph(d,a)
            target=folder/"assets"/aid/"original-graph.json"
            if target.exists():
                data=read(Forge,target)
                engine.check_schema(data,schema);semantic(data)
                graphs[aid]=data
                print("[Agent] Reusing validated "+aid+" graph; no prompt-driven cache invalidation",flush=True)
                continue
            detail={"brief":brief,"art_direction":manifest["direction"],"asset":asset,
                "category_requirements":contract.CATEGORIES[asset["category"]],
                "motion_drivers":contract.DRIVERS,"light_modes":contract.LIGHT_MODES}
            def technical(context,path,audit):
                return checkpoint(Forge,path,schema,engine,semantic,
                    lambda:engine.request_json(contract.TECHNICAL_POLICY,json.dumps(context,ensure_ascii=False),
                        schema,stage="agent_technical_"+aid,profile=profile,budget=8192,
                        timeout=1200,semantic=semantic,audit_path=audit))
            if not rich:
                graphs[aid]=technical(detail,target,target.with_name("planning-audit.json"))
                continue
            storage=target.parent/"specialists"
            design=specialists.assembly(Forge,engine,storage,detail,asset,profile)
            motion=specialists.motion(Forge,engine,storage,{**detail,"assembly_dossier":design},asset,profile)
            expanded={**detail,"assembly_dossier":design,"motion_dossier":motion}
            draft=technical(expanded,storage/"draft-graph.json",target.with_name("planning-audit.json"))
            lookdev=specialists.materials(Forge,engine,storage,{**expanded,"graph":draft},asset,draft,profile)
            final=specialists.apply_materials(draft,lookdev)
            engine.check_schema(final,schema);semantic(final)
            specialists.acceptance(Forge,engine,storage,{**detail,"graph":final,
                "assembly_risks":design["risks"],"motion_dependencies":motion["runtime_dependencies"],
                "material_review":[{"id":v["id"],"review_focus":v["review_focus"]} for v in lookdev["visuals"]]},
                asset,profile)
            Forge.atomic_json(target,final)
            graphs[aid]=final
    return manifest,graphs

def reserve(Forge,journal,path,kind,maximum):
    # Persist before execution, including failed attempts. A restart cannot
    # reset the spending limit merely by replaying the same prompt.
    current=int(journal.get(kind,0))
    if current>=maximum:raise RuntimeError("Agent "+kind+" budget exhausted")
    journal[kind]=current+1
    Forge.atomic_json(path,journal)

def verify_mesh_cache(Forge,cache,identity):
    rec=read(Forge,cache/"receipt.json")
    if rec["identity"]!=identity:raise RuntimeError("Asset cache identity differs")
    for name,sha in rec["files"].items():
        file=cache/name
        if file.is_symlink() or not file.is_file() or Forge.sha256(file)!=sha:
            raise RuntimeError("Asset cache digest mismatch: "+name)
    if identity["kind"]=="mesh":
        generation=read(Forge,cache/"source.generation.json")
        if generation.get("status")!="generated_by_official_model" or generation.get("model_id")!=Forge.TRELLIS_ID or generation.get("source_commit")!=Forge.TRELLIS_COMMIT or generation.get("result_sha256")!=Forge.sha256(cache/"source.glb"):
            raise RuntimeError("Neural generation receipt failed provenance gate")
        if not Forge.audit_glb(cache/"engine.glb")["ok"]:raise RuntimeError("Cached engine GLB is invalid")
    return rec

def produce_part(Forge,root,world,asset,mesh,quality,locks,journal,journal_path,maximum):
    from PIL import Image,ImageOps
    profile=contract.generation_profile(quality,mesh["detail"])
    identity={"schema":contract.VERSION,"kind":mesh["kind"],"prompt":mesh["prompt"],"quality":quality,
              "profile":list(profile),"locks":locks,"trellis_commit":Forge.TRELLIS_COMMIT}
    key=digest_json(identity)
    identity["seed"]=int(key[:8],16)&0x7fffffff
    cache=root/"agent-cache"/key
    cache.parent.mkdir(parents=True,exist_ok=True)
    if cache.exists():
        rec=verify_mesh_cache(Forge,cache,identity)
        print("[Agent] Reusing SHA-256-verified visual "+mesh["id"],flush=True)
    else:
        reserve(Forge,journal,journal_path,"generation_calls",maximum)
        print(f"[Agent] Visual {journal['generation_calls']}/{maximum}: {asset['id']}/{mesh['id']} {profile}",flush=True)
        with tempfile.TemporaryDirectory(prefix=".agent-part-",dir=cache.parent) as tmp:
            stage=Path(tmp)/"artifact"
            stage.mkdir()
            ref=stage/"reference.png"
            Forge.image_from_prompt(root,mesh["prompt"],approve=True,seed=identity["seed"],output=ref,
                surface=mesh["kind"]=="surface")
            files=["reference.png"]
            if mesh["kind"]=="mesh":
                raw=stage/"source.glb"
                resolution,texture,triangles=profile
                Forge.infer_trellis(root,ref,resolution=resolution,texture=texture,decimation=triangles,
                    seed=identity["seed"],approve=True,python_bin=sys.executable,output=raw)
                generation=read(Forge,raw.with_suffix(".generation.json"))
                if generation.get("status")!="generated_by_official_model" or generation.get("model_id")!=Forge.TRELLIS_ID or generation.get("source_commit")!=Forge.TRELLIS_COMMIT or generation.get("result_sha256")!=Forge.sha256(raw) or generation.get("reference_sha256")!=Forge.sha256(ref) or generation.get("seed")!=identity["seed"] or generation.get("requested_resolution")!=resolution or generation.get("texture_size")!=texture or generation.get("target_triangles")!=triangles:
                    raise RuntimeError("Generated part receipt mismatch")
                conversion=Forge.import_engine_pbr_glb(raw,stage/"engine.glb")
                audit=Forge.audit_glb(stage/"engine.glb")
                if not audit["ok"]:raise RuntimeError("Part GLB failed structural audit")
                files.extend(("source.glb","source.generation.json","engine.glb"))
                details={"triangles":audit["triangle_count"],"conversion":conversion}
            else:
                with Image.open(ref) as source:
                    image=source.convert("RGB")
                    w,h=image.size
                    if min(w,h)<512 or max(w,h)>2048:raise ValueError("Unexpected generated surface dimensions")
                    tile=Image.new("RGB",(2*w,2*h))
                    tile.paste(image,(0,0));tile.paste(ImageOps.mirror(image),(w,0))
                    tile.paste(ImageOps.flip(image),(0,h));tile.paste(ImageOps.flip(ImageOps.mirror(image)),(w,h))
                    tile.save(stage/"surface.png")
                files.append("surface.png")
                details={"source":"FLUX-generated diffuse tile; substrate and roughness engine-authored"}
            rec={"identity":identity,"cache_key":key,"details":details,"files":{f:Forge.sha256(stage/f) for f in files}}
            Forge.atomic_json(stage/"receipt.json",rec)
            os.replace(stage,cache)
        rec=verify_mesh_cache(Forge,cache,identity)
    ext=".glb" if mesh["kind"]=="mesh" else ".png"
    filename="engine.glb" if mesh["kind"]=="mesh" else "surface.png"
    target=world/"godot"/"assets"/"agent"/asset["id"]/(mesh["id"]+ext)
    target.parent.mkdir(parents=True,exist_ok=True)
    if target.is_symlink():raise ValueError("Unexpected project asset symlink")
    tmp=target.with_suffix(".partial")
    shutil.copy2(cache/filename,tmp)
    if Forge.sha256(tmp)!=rec["files"][filename]:raise RuntimeError("Part copy digest mismatch")
    os.replace(tmp,target)
    evidence=world/"agent"/"assets"/asset["id"]/"provenance"/mesh["id"]/key
    evidence.mkdir(parents=True,exist_ok=True)
    for name in ("reference.png","receipt.json","source.generation.json"):
        if (cache/name).is_file():shutil.copy2(cache/name,evidence/name)
    return {"id":mesh["id"],"kind":mesh["kind"],"cache_key":key,"sha256":rec["files"][filename],
        "path":target.relative_to(world).as_posix(),"receipt":str((evidence/"receipt.json").relative_to(world)),
        "details":rec["details"]}

def compile_project(Forge,world,rows):
    project=world/"godot"
    scripts=project/"scripts"
    scripts.mkdir(parents=True,exist_ok=True)
    for name in ("agent_rig.gd","agent_asset.gd","agent_lab.gd"):
        (scripts/name).write_text((SOURCE/name).read_text(),encoding="utf-8")
    (scripts/"asset_fit.gd").write_text(Forge.GODOT_SCRIPTS["asset_fit.gd"],encoding="utf-8")
    (project/"project.godot").write_text('''config_version=5
[application]
config/name="Trellis Forge - Muse Agent Asset Lab"
run/main_scene="res://AgentLab.tscn"
config/features=PackedStringArray("4.7", "GL Compatibility")
[rendering]
renderer/rendering_method="gl_compatibility"
renderer/rendering_method.mobile="gl_compatibility"
[display]
window/size/viewport_width=1600
window/size/viewport_height=900
window/stretch/mode="canvas_items"
''',encoding="utf-8")
    (project/"AgentLab.tscn").write_text('''[gd_scene load_steps=2 format=3]
[ext_resource type="Script" path="res://scripts/agent_lab.gd" id="1"]
[node name="AgentLab" type="Node3D"]
script = ExtResource("1")
''',encoding="utf-8")
    compiled=[]
    scenes=project/"scenes"/"agent"
    scenes.mkdir(parents=True,exist_ok=True)
    previous=project/"agent-plan.json"
    previous_ids=set()
    if previous.is_file():
        previous_ids={row["id"] for row in read(Forge,previous)["assets"] if contract.ID.fullmatch(row["id"])}
    for row in rows:
        aid=row["id"]
        if not contract.ID.fullmatch(aid):raise ValueError("Invalid reusable scene ID")
        graph=json.loads(json.dumps(row["graph"]))
        graph["nodes"]=contract.order_nodes(graph["nodes"])
        Forge.atomic_json(scenes/(aid+".json"),graph)
        scene=('[gd_scene load_steps=2 format=3]\n'
            '[ext_resource type="Script" path="res://scripts/agent_asset.gd" id="1"]\n'
            '[node name="'+aid+'" type="Node3D"]\n'
            'script = ExtResource("1")\nasset_id = "'+aid+'"\n'
            'graph_path = "res://scenes/agent/'+aid+'.json"\n')
        (scenes/(aid+".tscn")).write_text(scene,encoding="utf-8")
        compiled.append({"id":aid,"label":row["label"],"graph":graph,"presentation":row["presentation"],
                         "scene":"res://scenes/agent/"+aid+".tscn"})
    # Only retire files that were explicitly generated by the previous compiler.
    for aid in previous_ids-{r["id"] for r in compiled}:
        for suffix in (".tscn",".json"):
            (scenes/(aid+suffix)).unlink(missing_ok=True)
    Forge.atomic_json(project/"agent-plan.json",{"schema":contract.VERSION,"assets":compiled})
    return project

def validate_lab(Forge,root,project,log):
    engine=Forge.godot_bin(root)
    if not engine:raise RuntimeError("Pinned Godot executable required")
    commands=[[engine,"--headless","--path",str(project),"--editor","--quit"]]
    commands.extend([engine,"--headless","--path",str(project),"--check-only","--script","res://scripts/"+n]
        for n in ("asset_fit.gd","agent_rig.gd","agent_asset.gd","agent_lab.gd"))
    log.parent.mkdir(parents=True,exist_ok=True)
    with log.open("w",encoding="utf-8") as out:
        for cmd in commands:
            p=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,errors="replace",timeout=300)
            out.write(repr(cmd)+"\n"+p.stdout+"\n");out.flush()
            if p.returncode or Forge.render_failure(p.stdout):
                raise RuntimeError("Agent Godot preflight failed; see "+str(log))
    return engine

def render_lab(Forge,root,world,asset,graph,folder,frames):
    from PIL import Image,ImageStat
    project=world/"godot"
    engine=validate_lab(Forge,root,project,folder/"godot-import.log")
    cmd=[engine,"--path",str(project),"--rendering-driver","opengl3","--rendering-method","gl_compatibility",
         "--fixed-fps","30","--resolution","1920x1080","res://AgentLab.tscn","--",
         "--agent-id="+asset["id"],"--agent-capture-dir="+str(folder.absolute()),"--agent-frames="+str(frames)]
    if os.environ.get("DISPLAY") is None:
        xvfb=shutil.which("xvfb-run")
        if not xvfb:raise RuntimeError("Real preview requires Xvfb or a display")
        cmd=[xvfb,"-a"]+cmd
    log=Forge.run_render(cmd,timeout=max(240,frames*8),log=folder/"render.log",
        frames_dir=folder,pattern="sample_*.png",total=3)
    samples=[json.loads(s.split("FORGE_AGENT_SAMPLE ",1)[1]) for s in log.splitlines() if s.startswith("FORGE_AGENT_SAMPLE ")]
    images=sorted(folder.glob("sample_*.png"))
    if len(images)!=3 or len(samples)!=3 or any(s.get("asset")!=asset["id"] for s in samples) or [s.get("frame") for s in samples]!=[1,frames//2,frames]:
        raise RuntimeError("Actual Godot frame/motion samples incomplete")
    last=samples[-1]
    visuals=sum(bool(n["mesh"]) for n in graph["nodes"])
    joints=sum(n["driver"]!="fixed" for n in graph["nodes"])
    dynamic=sum(l["mode"]!="always" for l in graph["lights"])
    gates={"visual_instances":last["visual_instances"]==visuals,
           "joint_motion":last["moving_joints"]==joints and last["joints_exercised"]==joints,
           "light_states":last["light_emitters"]==len(graph["lights"]) and last["lights_ever_on"]==len(graph["lights"]) and last["dynamic_lights"]==dynamic and last["lights_switched"]==dynamic}
    details={row["id"]:row for row in last.get("joint_details",[])}
    light_details={row["id"]:row for row in last.get("light_details",[])}
    gates["per_driver"]=set(details)=={n["id"] for n in graph["nodes"] if n["driver"]!="fixed"} and all(
        details[n["id"]].get("changed") is True and details[n["id"]].get("driver")==n["driver"] and details[n["id"]].get("peak_delta",0)>0
        for n in graph["nodes"] if n["driver"]!="fixed")
    gates["per_light"]=set(light_details)=={l["id"] for l in graph["lights"]} and all(
        light_details[l["id"]].get("on_seen") is True and (l["mode"]=="always" or light_details[l["id"]].get("off_seen") is True)
        for l in graph["lights"])
    receipts=[]
    for path in images:
        with Image.open(path) as opened:
            opened.load()
            if min(opened.size)<360:raise RuntimeError("Preview image too small")
            im=opened.convert("L")
            im.thumbnail((512,288))
            values=ImageStat.Stat(im)
            receipts.append({"path":path.relative_to(world).as_posix(),"sha256":Forge.sha256(path),
                "dimensions":list(opened.size),"mean_luma":round(values.mean[0],2),"luma_stddev":round(values.stddev[0],2)})
    result={"ok":all(gates.values()),"gates":gates,"samples":samples,"images":receipts,
        "limitation":"Rigid transform and light-state checks in an asset lab with simulated distance inputs, not full gameplay, skinning or physics validation"}
    Forge.atomic_json(folder/"render-receipt.json",result)
    return result,images

def review_asset(Forge,root,engine,asset,graph,view,render,images,folder):
    # Read the planned acceptance dossier as context, not as a passed test.
    # Earlier jobs have no specialist directory and remain compatible.
    asset_dir=folder.parent
    agent_dir=asset_dir.parent.parent
    acceptance=asset_dir/"specialists/acceptance.json"
    manifest=agent_dir/"manifest.json"
    identity_path=agent_dir/"identity.json"
    data={"asset":asset,"graph":graph,"presentation":view,"runtime":render,
        "available_repairs":contract.ADJUSTMENTS}
    if acceptance.is_file():
        data["planned_acceptance_dossier"]=read(Forge,acceptance).get("result")
    if manifest.is_file():data["art_direction"]=read(Forge,manifest).get("direction")
    if identity_path.is_file():data["brief"]=read(Forge,identity_path).get("brief")
    context=json.dumps(data,ensure_ascii=False)
    schema=contract.review_schema(engine,graph)
    def semantic(proposal):
        if proposal["action"]=="accept" and not render.get("ok"):
            raise ValueError("Failed runtime checks cannot be accepted")
    # Studio vision profile; no image is claimed when only runtime logs exist.
    with server(Forge,root,"studio",vision=True):
        return engine.request_json(contract.REVIEW_POLICY+
            ("\nNo valid preview is available. Diagnose the supplied runtime error only; acceptance is prohibited." if not images else ""),
            context,schema,stage="agent_qa_"+asset["id"],profile="studio",budget=4096,timeout=900,
            images=tuple(images),semantic=semantic,audit_path=folder/"muse-review-audit.json")

def verify_finished(Forge,world,result):
    for part in result["parts"]:
        path=world/part["path"]
        if not path.resolve().is_relative_to(world.resolve()):raise ValueError("Unsafe part receipt path")
        if path.is_symlink() or not path.is_file() or Forge.sha256(path)!=part["sha256"]:
            raise RuntimeError("Finished asset digest mismatch; do not silently regenerate")
    for image in result.get("render",{}).get("images",[]):
        path=world/image["path"]
        if not path.resolve().is_relative_to(world.resolve()):raise ValueError("Unsafe image receipt path")
        if not path.is_file() or path.is_symlink() or Forge.sha256(path)!=image["sha256"]:
            raise RuntimeError("Finished render digest mismatch")

def build(Forge,root,job,brief,quality,budget,profile,frames,*,approve=False):
    if not approve:raise PermissionError("Agent production requires explicit GPU approval")
    if not re.fullmatch(r"agent-[0-9a-f]{16}",job) or not 1<=len(brief)<=12000 or not 1<=budget<=18 or not 30<=frames<=180:
        raise ValueError("Invalid agent job, brief, budget or frames")
    if quality not in ("draft","quality","ultra") or profile not in ("fast","studio","deep"):
        raise ValueError("Invalid generation or planning profile")
    candidate=root/"worlds"/job
    if candidate.is_symlink():raise ValueError("Unexpected agent workspace symlink")
    world=Forge.validate_work_path(root,candidate)
    folder=world/"agent"
    folder.mkdir(parents=True,exist_ok=True)
    identity={"schema":contract.VERSION,"brief":brief,"quality":quality,"budget":budget,"profile":profile,"frames":frames}
    identity_path=folder/"identity.json"
    if identity_path.exists():
        if read(Forge,identity_path)!=identity:raise RuntimeError("Existing agent job identity differs")
    else:Forge.atomic_json(identity_path,identity)
    journal_path=folder/"journal.json"
    journal=read(Forge,journal_path) if journal_path.exists() else {"generation_calls":0,"repair_calls":0}
    if not Forge.gpu_report()["nvidia_detected"]:raise RuntimeError("CUDA GPU required")
    for repo in (Forge.FLUX_ID,Forge.TRELLIS_ID,Forge.MUSE_ID):
        if not Forge.verify_download(root,repo)["ok"]:raise RuntimeError("Pinned model verification failed: "+repo)
    locks={repo:Forge.sha256(root/"models"/(repo.replace("/","--")+".lock.json")) for repo in (Forge.FLUX_ID,Forge.TRELLIS_ID,Forge.MUSE_ID)}
    pinned=folder/"model-locks.json"
    if pinned.exists() and read(Forge,pinned)!=locks:raise RuntimeError("Model locks changed during agent job")
    Forge.atomic_json(pinned,locks)
    engine=Forge._muse_engine()
    # Parse reviewed scripts before any expensive new asset generation.
    with tempfile.TemporaryDirectory(prefix="agent-preflight-",dir=root/"jobs") as temporary:
        preflight=compile_project(Forge,Path(temporary),[])
        validate_lab(Forge,root,preflight,folder/"preflight.log")
    verify_vision(Forge,root,world,engine)
    print("[Agent] Stage 1: production director and category-specific component plans",flush=True)
    manifest,graphs=planning(Forge,root,world,brief,budget,profile,engine)
    finished=[]
    gallery=[]
    for asset in manifest["objects"]:
        aid=asset["id"]
        storage=folder/"assets"/aid
        result_path=storage/"result.json"
        graph_schema=contract.graph_schema(engine,asset["slots"])
        if result_path.exists():
            result=read(Forge,result_path)
            engine.check_schema(result["graph"],graph_schema)
            contract.validate_graph(result["graph"],asset)
            verify_finished(Forge,world,result)
            finished.append(result)
            if result["preview_ok"]:gallery.append(result)
            print("[Agent] Reusing reviewed asset "+aid,flush=True)
            continue
        work_path=storage/"working.json"
        work=read(Forge,work_path) if work_path.exists() else {"graph":graphs[aid],"presentation":"neutral","attempt":0}
        graph=work["graph"];view=work["presentation"];attempt=int(work["attempt"])
        while True:
            engine.check_schema(graph,graph_schema);contract.validate_graph(graph,asset)
            if view not in contract.VIEWS or not 0<=attempt<=MAX_REPAIRS:raise ValueError("Invalid saved repair state")
            Forge.atomic_json(work_path,{"graph":graph,"presentation":view,"attempt":attempt})
            print(f"[Agent] Stage 2: {asset['label']} / component production / attempt {attempt+1}",flush=True)
            parts=[produce_part(Forge,root,world,asset,m,quality,locks,journal,journal_path,budget+MAX_REPAIRS)
                   for m in graph["meshes"]]
            candidate={"id":aid,"label":asset["label"],"graph":graph,"presentation":view}
            compile_project(Forge,world,gallery+[candidate])
            trial=Path(tempfile.mkdtemp(prefix=f"attempt-{attempt}-",dir=storage))
            Forge.atomic_json(trial/"candidate.json",{**candidate,"parts":parts})
            images=[]
            print("[Agent] Stage 3: actual Godot views and motion exercise",flush=True)
            try:
                render,images=render_lab(Forge,root,world,asset,graph,trial,frames)
            except (RuntimeError,ValueError,OSError,subprocess.TimeoutExpired) as exc:
                tail=""
                for file in (trial/"render.log",trial/"godot-import.log"):
                    if file.is_file():
                        with file.open("rb") as stream:
                            stream.seek(max(0,file.stat().st_size-7000))
                            tail+=stream.read().decode(errors="replace")[-7000:]
                render={"ok":False,"error":str(exc)[:1500],"diagnostics":tail[-10000:],"images":[]}
                Forge.atomic_json(trial/"render-receipt.json",render)
            print("[Agent] Stage 4: Muse visual/technical QA",flush=True)
            try:
                proposal=review_asset(Forge,root,engine,asset,graph,view,render,images,trial)
            except (RuntimeError,ValueError,OSError) as exc:
                proposal={"action":"needs_review","observation":"Muse review did not complete: "+str(exc)[:800],
                          "remaining":"Inspect the actual frames and diagnostics manually."}
            Forge.atomic_json(trial/"review.json",proposal)
            action=proposal["action"]
            if action=="accept" and render["ok"]:
                status="accepted" if graph["strategy"] not in ("skeletal_required","deformation_required") else "reference_only"
                break
            if action not in ("regenerate_part","adjust_component","change_presentation") or attempt>=MAX_REPAIRS or journal.get("repair_calls",0)>=MAX_REPAIRS:
                status="needs_review"
                break
            try:
                next_graph,next_view=contract.apply_repair(graph,asset,view,proposal)
                engine.check_schema(next_graph,graph_schema)
                if next_graph==graph and next_view==view:raise ValueError("No-op repair")
                if action=="regenerate_part" and journal.get("generation_calls",0)>=budget+MAX_REPAIRS:
                    raise ValueError("Generation budget exhausted")
            except ValueError as exc:
                Forge.atomic_json(trial/"repair-rejected.json",{"error":str(exc)})
                status="needs_review"
                break
            reserve(Forge,journal,journal_path,"repair_calls",MAX_REPAIRS)
            graph,view=next_graph,next_view
            attempt+=1
            Forge.atomic_json(work_path,{"graph":graph,"presentation":view,"attempt":attempt})
            print("[Agent] Applying reviewed "+action+"; unaffected visual checkpoints reused",flush=True)
        result={**candidate,"category":asset["category"],"status":status,"parts":parts,
                "preview_ok":len(images)==3,"render":render,"review":proposal,"attempts":attempt+1,
                "limitations":graph["limitations"]}
        Forge.atomic_json(result_path,result)
        finished.append(result)
        if result["preview_ok"]:gallery.append(result)
        print(f"[Agent] {aid}: {status}",flush=True)
    compile_project(Forge,world,gallery)
    summary={"schema":contract.VERSION,"job":job,"status":"accepted" if all(x["status"]=="accepted" for x in finished) else "needs_review",
        "planned_objects":len(manifest["objects"]),"rendered_objects":len(gallery),
        "accepted_objects":sum(x["status"]=="accepted" for x in finished),"budget":budget,
        "generation_calls":journal["generation_calls"],"repair_calls":journal["repair_calls"],
        "results":[{"id":x["id"],"status":x["status"],"preview_ok":x["preview_ok"]} for x in finished],
        "deferred":manifest["deferred"],"project":"godot/project.godot",
        "limitation":"Interactive rigid-component asset lab and typed compiler; not unrestricted source authoring, full-world integration, skeletal skinning, cloth or autonomous gameplay implementation"}
    Forge.atomic_json(folder/"summary.json",summary)
    if gallery:
        validate_lab(Forge,root,world/"godot",folder/"final-import.log")
        package=Forge.package_project(root,world)
        print("[Agent] Verified asset package: "+str(package["zip"]),flush=True)
    if not gallery:raise RuntimeError("No valid rendered assets; inspect retained diagnostics")
    return summary
