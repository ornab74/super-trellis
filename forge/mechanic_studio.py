"""Bounded mechanic loop for an existing completed neural vehicle world.

The source hero and existing world remain untouched. Only independently
connected source geometry is eligible for a rigid wheel reconstruction.
"""
from __future__ import annotations
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import advanced_studio
import agent_studio
import mesh_workshop
import world_qa

SCHEMA="forge-mechanic-v1"
MAX_ROUNDS=2
SELECT_POLICY="""You are a mechanical technical artist inspecting a color-coded orthographic
projection of the actual source mesh's connected components and their measured
bounds. The projection is a diagnostic of geometry, not a textured render.
Choose one plausible wheel pair from the provided candidates, or none if
the wheel geometry is fused, misidentified, incomplete, or ambiguous.
The front must be the actual forward end of the motorcycle; the compiler
rotates its orientation into -Z forward. Preserve the original chassis,
materials, scale and rest-pose geometry. Select optional independent fork
or handlebar components only if they are unambiguously local to the front
steering assembly. Never select chassis fragments, lights or rear parts as
front steering geometry. The wheel pair must represent complete wheel
geometry; separate concentric pieces which cannot be grouped safely are
a reason to request review. Do not propose cutting fused geometry with
unverified planes, regenerating a new bike, or arbitrary executable code.
Return only the specified JSON, grounded in the diagnostic and measured
component bounds. Admit uncertainty instead of guessing."""
REVIEW_POLICY="""You are a game vehicle and animation QA lead. Inspect the actual rendered
gameplay screenshots of a source-preserving rigid reconstruction, together
with the source component projection and measured joint, frame and light
receipts. Check whether both wheels belong to the correct motorcycle,
are centered, aligned with the road, and visually connected to the chassis.
Check front steering, fork/handlebars where separated, visible headlight
and braking state, proportions, clipping and silhouette. A transform
moving is not proof of correct geometry. Do not infer invisible parts,
suspension physics or perfect animation from a few frames. If the
candidate has an obvious wrong front/rear assignment or component choice,
select another provided pair (not tried before) and optionally independent
steering components; otherwise return needs_review. Accept only a usable
prototype, not a promise of a perfect motorcycle. No arbitrary scripts,
shell, paths, new files, network actions or geometry generation. Return
only schema-valid JSON."""

def slug_for(source):
    if not re.fullmatch(r"[a-z0-9-]{1,59}",source) or source.endswith("-mech"):
        raise ValueError("Choose an original advanced world slug, at most 59 characters")
    return source+"-mech"

def copy_source(Forge,root,source,frames):
    src=root/"worlds"/source
    dest=root/"worlds"/slug_for(source)
    Forge.recovery_project(root,src)
    doc=Forge.read_json(src/"world.json",ceiling=8*1024*1024)
    if doc.get("advanced_environment",{}).get("status")!="ready":
        raise ValueError("Mechanic driving validation requires a completed advanced world")
    if not any(e["id"]=="rigged_bike" for e in doc["blueprint"]["entities"]):
        raise ValueError("Source has no modular motorcycle actor to replace in a separate copy")
    advanced_studio.audit(Forge,src)
    hero=src/"godot/assets/player_asset.glb"
    identity={"schema":SCHEMA,"source":source,"hero_sha256":Forge.sha256(hero),
              "source_world_sha256":Forge.sha256(src/"world.json"),"frames":frames}
    if dest.exists():
        if dest.is_symlink() or Forge.read_json(dest/"mechanic/identity.json")!=identity:
            raise RuntimeError("Existing mechanic copy belongs to another source state or frame count")
    else:
        for parent,dirs,files in __import__("os").walk(src):
            dirs[:]=[d for d in dirs if d not in {".godot","__pycache__","cache"}]
            for name in dirs+files:
                if (Path(parent)/name).is_symlink():raise ValueError("Source project contains symlink")
        with tempfile.TemporaryDirectory(prefix=".mechanic-",dir=root/"worlds") as tmp:
            stage=Path(tmp)/"world"
            def ignore(folder,names):
                skipped={".godot","__pycache__"}
                if Path(folder)==src/"advanced":skipped.add("cache")
                return skipped.intersection(names)
            shutil.copytree(src,stage,ignore=ignore)
            Forge.atomic_json(stage/"mechanic/identity.json",identity)
            stage.rename(dest)
    if Forge.sha256(dest/"godot/assets/player_asset.glb")!=identity["hero_sha256"]:
        raise RuntimeError("Original hero was modified in mechanic copy")
    Forge.refresh_generated_scripts(root,dest)
    return dest,identity

def choice_schema(engine,report,available,review=False):
    ids=["none"]+[p["id"] for p in available]
    fields={"action":engine.enum(("accept","retry","needs_review") if review else ("choose","needs_review")),
            "pair":engine.enum(ids),"steering_parts":engine.array(engine.enum([s["id"] for s in report["components"]]),0,4),
            "observation":engine.string(2400,40),"limitations":engine.string(1800,0)}
    return engine.obj(fields)

def ask(Forge,root,engine,report,available,images,folder,receipt=None):
    schema=choice_schema(engine,report,available,review=receipt is not None)
    context=json.dumps({"components":report["components"],"bounds":report["bounds"],
        "candidate_pairs":available,"runtime_receipt":receipt},ensure_ascii=False)
    def semantic(value):
        if value["action"] in ("choose","retry") and value["pair"]=="none":
            raise ValueError("A repair must select an available measured pair")
        if value["action"] in ("accept","needs_review") and value["pair"]!="none":
            raise ValueError("Terminal review must select none")
    with agent_studio.server(Forge,root,"studio",vision=True):
        return engine.request_json(REVIEW_POLICY if receipt is not None else SELECT_POLICY,
            context,schema,stage="mechanic_visual_review" if receipt is not None else "mechanic_component_selection",
            profile="studio",budget=4096,timeout=900,images=tuple(images),semantic=semantic,
            audit_path=folder/"muse-audit.json")

def set_actor(Forge,world,glb,selection):
    path=world/"godot/assets/rigged_bike.glb"
    tmp=path.with_suffix(".partial")
    shutil.copy2(glb,tmp)
    if Forge.sha256(tmp)!=Forge.sha256(glb):raise RuntimeError("Rigged source copy mismatch")
    tmp.replace(path)
    doc=Forge.read_json(world/"world.json",ceiling=8*1024*1024)
    original=next(e for e in doc["blueprint"]["entities"] if e["id"]=="player_asset")
    actor=next(e for e in doc["blueprint"]["entities"] if e["id"]=="rigged_bike")
    actor["size"]=list(original["size"])
    actor["label"]="Source-preserving reconstructed motorcycle"
    doc["mechanic"]={"status":"candidate","rigged_actor":"rigged_bike","glb_sha256":Forge.sha256(path),
                     "selection":selection,"original_sha256":Forge.sha256(world/"godot/assets/player_asset.glb")}
    Forge.atomic_json(world/"world.json",doc)
    Forge.atomic_json(world/"blueprint.json",doc["blueprint"])
    Forge.atomic_json(world/"godot/world/world.json",doc)
    manifest=Forge.read_json(world/"godot/forge_manifest.json")
    manifest["world_sha256"]=Forge.sha256(world/"world.json")
    Forge.atomic_json(world/"godot/forge_manifest.json",manifest)

def finalize(Forge,root,world,summary):
    folder=world/"mechanic"
    selected=summary.get("selected_round")
    if selected is not None:
        trial=folder/("round-"+str(selected))
        candidate=trial/"rigged.glb"
        selection=Forge.read_json(trial/"selection.json")
        receipt=Forge.read_json(trial/"assembly.json")
        if Forge.sha256(candidate)!=receipt["sha256"]:raise RuntimeError("Retained candidate changed")
        set_actor(Forge,world,candidate,selection)
        source=root/"captures"/world.name/("mechanic-round-"+str(selected))
        recorded=Forge.read_json(source/"capture_receipt.json")
        if recorded["world_manifest_sha256"]!=Forge.sha256(world/"world.json"):
            raise RuntimeError("Retained candidate does not match its captured manifest")
        world_qa.copy_capture(Forge,source,root/"captures"/world.name/"rigged-preview")
    else:
        # No technically valid reconstructed candidate. Restore the original
        # modular actor in the copied project, not the source world.
        original=Forge.read_json(folder/"source-world.json",ceiling=8*1024*1024)
        target=world/"godot/assets/rigged_bike.glb"
        # Previous modular actor did not have a single imported GLB.
        target.unlink(missing_ok=True)
        Forge.atomic_json(world/"world.json",original)
        Forge.atomic_json(world/"blueprint.json",original["blueprint"])
        Forge.atomic_json(world/"godot/world/world.json",original)
        manifest=Forge.read_json(world/"godot/forge_manifest.json")
        manifest["world_sha256"]=Forge.sha256(world/"world.json")
        Forge.atomic_json(world/"godot/forge_manifest.json",manifest)
    advanced_studio.audit(Forge,world)
    Forge.package_project(root,world)
    return summary

def run(Forge,root,source,frames,*,approve=False,inspect_only=False):
    if not approve:raise PermissionError("Mechanic workflow needs explicit approval")
    if not 30<=frames<=180:raise ValueError("Mechanic preview requires 30..180 frames")
    world,identity=copy_source(Forge,root,source,frames)
    folder=world/"mechanic";summary_path=folder/"summary.json"
    baseline=folder/"source-world.json"
    if not baseline.exists():
        shutil.copy2(world/"world.json",baseline)
    hero=world/"godot/assets/player_asset.glb"
    # Never replace an already reconstructed source world with a second attempt.
    if Forge.read_json(baseline,ceiling=8*1024*1024).get("mechanic") or (root/"worlds"/source/"godot/assets/rigged_bike.glb").exists():
        raise ValueError("Choose the original advanced world, not a reconstructed derivative")
    if summary_path.exists():
        summary=Forge.read_json(summary_path)
        if not inspect_only and summary["status"]=="inspected":
            pass
        else:return finalize(Forge,root,world,summary)
    print("[Mechanic] Measure original geometry and preserve connected islands",flush=True)
    mesh=mesh_workshop.Mesh(hero)
    report=mesh.report()
    Forge.atomic_json(folder/"components.json",report)
    mesh.projection(folder/"component-map.png")
    partition=mesh.export(folder/"components.glb")
    Forge.atomic_json(folder/"partition.json",partition)
    if partition["triangles"]!=report["source_triangles"]:
        raise RuntimeError("Source triangle partition failed")
    available=report["wheel_pairs"]
    if inspect_only or not available:
        status="inspected" if available else "needs_segmentation"
        summary={"schema":SCHEMA,"status":status,"source":source,"variant":world.name,
            "components":len(report["components"]),"islands":report["islands"],"wheel_pairs":len(available),
            "source_sha256":identity["hero_sha256"],"selected_round":None,
            "limitation":"No safe independent wheel pair was found; use semantic segmentation or separately generated parts" if not available else "Topology inspected; rig and actual motion not yet validated"}
        Forge.atomic_json(summary_path,summary)
        return finalize(Forge,root,world,summary)
    engine=Forge._muse_engine()
    agent_studio.verify_vision(Forge,root,world,engine,evidence_dir=folder)
    journal_path=folder/"journal.json"
    journal=Forge.read_json(journal_path) if journal_path.exists() else {"rounds_started":0,"tried":[],"next":None,"last_good":None}
    if journal["next"] is None and journal["rounds_started"]==0:
        proposal=ask(Forge,root,engine,report,available,[folder/"component-map.png"],folder)
        Forge.atomic_json(folder/"initial-selection.json",proposal)
        if proposal["action"]=="choose":
            journal["next"]=proposal
            Forge.atomic_json(journal_path,journal)
    status="needs_review";reason="No visually confirmed independent reconstruction"
    while journal["rounds_started"]<MAX_ROUNDS and journal.get("next"):
        proposal=journal["next"]
        pair=next((x for x in available if x["id"]==proposal["pair"] and x["id"] not in journal["tried"]),None)
        if pair is None:break
        number=journal["rounds_started"];journal["rounds_started"]+=1
        journal["tried"].append(pair["id"]);journal["next"]=None
        Forge.atomic_json(journal_path,journal)
        trial=folder/("round-"+str(number));trial.mkdir(exist_ok=False)
        Forge.atomic_json(trial/"selection.json",proposal)
        print(f"[Mechanic] Reconstruct and exercise candidate {number+1}/{MAX_ROUNDS}: {pair['id']}",flush=True)
        try:
            receipt=mesh.export(trial/"rigged.glb",pair,proposal["steering_parts"])
            Forge.atomic_json(trial/"assembly.json",receipt)
            set_actor(Forge,world,trial/"rigged.glb",proposal)
            validation=Forge.godot_validate(root,world)
            Forge.atomic_json(trial/"validation.json",validation)
            if validation.get("status")!="passed":raise RuntimeError("Godot import/parse failed")
            output=root/"captures"/world.name/("mechanic-round-"+str(number))
            capture=Forge.capture_demo(root,world,frames=frames,fps=30,width=1920,height=1080,output=output,actor_id="rigged_bike")
            if not capture.get("video_sha256"):raise RuntimeError("FFmpeg output missing")
            samples=capture.get("hero_framing_samples",[])
            if not samples or not samples[-1].get("headlight_ever_on") or not samples[-1].get("brake_light_ever_on"):
                raise RuntimeError("Actual headlight and brake emitter exercise not proven")
            images=[folder/"component-map.png"]
            for index in (0,frames//2,frames-1):
                image=trial/("frame-%d.png"%index)
                shutil.copy2(output/"frames"/("frame_%05d.png"%index),image);images.append(image)
            Forge.atomic_json(trial/"capture.json",capture)
            journal["last_good"]=number
            Forge.atomic_json(journal_path,journal)
        except (RuntimeError,ValueError,OSError,subprocess.TimeoutExpired) as exc:
            reason=str(exc)[:1200]
            Forge.atomic_json(trial/"failure.json",{"error":reason})
            break
        remaining=[x for x in available if x["id"] not in journal["tried"]]
        try:
            review=ask(Forge,root,engine,report,remaining,images,trial,receipt=capture)
        except (RuntimeError,ValueError,OSError) as exc:
            reason="Vision review failed: "+str(exc)[:900]
            Forge.atomic_json(trial/"review-failed.json",{"error":reason})
            break
        Forge.atomic_json(trial/"review.json",review)
        reason=review["observation"]
        if review["action"]=="accept":
            status="accepted";break
        if review["action"]!="retry" or not remaining:break
        journal["next"]=review
        Forge.atomic_json(journal_path,journal)
    summary={"schema":SCHEMA,"status":status,"source":source,"variant":world.name,
        "source_sha256":identity["hero_sha256"],"components":len(report["components"]),"islands":report["islands"],
        "rounds_started":journal["rounds_started"],"selected_round":journal["last_good"],"observation":reason,
        "limitation":"Only rigidly separable source geometry. Pivots and light locations approximate; no automatic fused segmentation, true suspension or universal skeletal skinning."}
    Forge.atomic_json(summary_path,summary)
    return finalize(Forge,root,world,summary)
