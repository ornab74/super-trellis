"""Five additional bounded planning agents for a new Agent Studio job.

These specialists author typed production dossiers, not arbitrary code. Their
outputs are immutable checkpoints with input identities. Existing finalized
graphs remain untouched on resume. All calls share the enclosing Muse server.
"""
from __future__ import annotations
import copy
import hashlib
import json

VERSION="forge-specialists-v1"

def identity(stage,context,schema):
    return hashlib.sha256(json.dumps({"version":VERSION,"stage":stage,"context":context,
        "schema":schema},sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def packet(Forge,engine,folder,name,policy,context,schema,*,stage,profile,semantic=None):
    path=folder/(name+".json")
    key=identity(stage,context,schema)
    def validate(value):
        engine.check_schema(value,schema)
        if semantic:semantic(value)
        return value
    if path.exists():
        saved=Forge.read_json(path,ceiling=2*1024*1024)
        if saved.get("version")!=VERSION or saved.get("identity")!=key:
            raise RuntimeError("Specialist checkpoint does not match current inputs: "+name)
        print("[Specialist] Reusing "+name,flush=True)
        return validate(saved["result"])
    print("[Specialist] Planning "+stage,flush=True)
    value=engine.request_json(policy,json.dumps(context,ensure_ascii=False),schema,stage=stage,
        profile=profile,budget=8192,timeout=1200,semantic=semantic,
        audit_path=folder/(name+"-audit.json"))
    validate(value)
    Forge.atomic_json(path,{"version":VERSION,"identity":key,"stage":stage,"result":value})
    return value

def requirements(Forge,engine,folder,context,profile):
    schema=engine.obj({
        "game_identity":engine.string(1800,40),"player_experience":engine.string(2200,40),
        "world_requirements":engine.array(engine.string(500,10),2,10),
        "asset_priorities":engine.array(engine.string(500,10),1,10),
        "deferred_systems":engine.array(engine.string(500,10),0,12)})
    return packet(Forge,engine,folder,"requirements",
        "Create a game-specific requirements dossier for the approved visual budget and available engine. Preserve user intent. No extra work or actions are authorized. Return the requested JSON.",
        context,schema,stage="specialist_requirements",profile=profile)

def assembly(Forge,engine,folder,context,asset,profile):
    schema=engine.obj({
        "rest_pose":engine.string(1400,40),"decomposition":engine.string(2800,80),
        "attachment_requirements":engine.array(engine.string(500,10),1,12),
        "reuse_plan":engine.string(1600,30),
        "risks":engine.array(engine.string(500,10),1,10)})
    return packet(Forge,engine,folder,"assembly",
        "Design the allocated object's geometry breakdown, rest pose and assembly relationships. Distinguish source-preserving decomposition, separate part generation and unsupported segmentation. Do not change allocation. Return only JSON.",
        context,schema,stage="specialist_assembly_"+asset["id"],profile=profile)

def motion(Forge,engine,folder,context,asset,profile):
    schema=engine.obj({
        "rig_strategy":engine.string(1800,30),
        "motion_plan":engine.array(engine.string(550,10),1,12),
        "interaction_states":engine.array(engine.string(500,10),1,12),
        "runtime_dependencies":engine.array(engine.string(500,10),0,12),
        "verification":engine.string(1800,40)})
    return packet(Forge,engine,folder,"motion",
        "Design the asset's motion and controls according to the available drivers and allocated geometry. Static assets may require no motion. Unsupported physics, skinning and gameplay must remain dependencies. Return only JSON.",
        context,schema,stage="specialist_motion_"+asset["id"],profile=profile)

def material_schema(engine,graph):
    ids=[m["id"] for m in graph["meshes"]]
    return engine.obj({"visuals":engine.array(engine.obj({
        "id":engine.enum(ids),"kind":engine.enum(("mesh","surface")),
        "production_spec":engine.string(6500,150),
        "prompt":engine.string(1250,100),
        "review_focus":engine.string(1000,30)}),len(ids),len(ids))})

def validate_visuals(value,graph):
    expected={m["id"]:m["kind"] for m in graph["meshes"]}
    found={}
    for row in value["visuals"]:
        if row["id"] in found:raise ValueError("Duplicate material specialist visual ID")
        found[row["id"]]=row["kind"]
    if found!=expected:raise ValueError("Material specialist changed the approved visual inventory or kind")
    return value

def materials(Forge,engine,folder,context,asset,graph,profile):
    # Each new visual receives its own material/reference design and generated
    # prompt hierarchy, with the parent assembly retained as context.
    visuals=graph["meshes"]
    schema=material_schema(engine,graph)
    stage="specialist_material_"+asset["id"]
    key=identity(stage,context,schema)
    final_path=folder/"materials.json"
    if final_path.exists():
        saved=Forge.read_json(final_path,ceiling=2*1024*1024)
        if saved.get("version")!=VERSION or saved.get("identity")!=key:
            raise RuntimeError("Material dossier does not match current graph")
        result=saved["result"];engine.check_schema(result,schema);validate_visuals(result,graph)
        return result
    # New work gives every visual its own authored prompt tree and final
    # material specification. Old interrupted four-visual batches retain
    # their original input identities instead of being silently invalidated.
    layout_path=folder/"material-layout.json"
    if layout_path.is_file():
        layout=Forge.read_json(layout_path)
        if layout.get("identity")!=key or layout.get("batch_size") not in (1,4):
            raise RuntimeError("Material planning layout differs from approved graph")
        batch_size=layout["batch_size"]
    else:
        batch_size=4 if any(folder.glob("materials-[0-9][0-9].json")) else 1
        Forge.atomic_json(layout_path,{"identity":key,"batch_size":batch_size})
    rows=[]
    for offset in range(0,len(visuals),batch_size):
        group=visuals[offset:offset+batch_size]
        ids={m["id"] for m in group}
        batch_graph={**graph,"meshes":group}
        batch_schema=material_schema(engine,batch_graph)
        batch_context={**context,"graph":batch_graph,
            "other_visuals":[{k:m[k] for k in ("id","label","kind","detail")} for m in visuals if m["id"] not in ids],
            "batch_number":offset//batch_size+1,"batch_count":(len(visuals)+batch_size-1)//batch_size}
        batch_stage=stage
        if batch_size==1:
            visual=group[0]
            batch_stage=stage+"_"+visual["id"]
            batch_context["parent_asset"]=asset
            batch_context["asset"]={**asset,"id":visual["id"],"label":asset["label"]+" / "+visual["label"],
                                    "kind":visual["kind"],"purpose":"Design exactly this individual visual of the parent asset; keep the approved graph."}
            batch_context["selected_visual"]=visual
        value=packet(Forge,engine,folder,f"materials-{offset//batch_size+1:02d}",
            "For each existing visual in this batch produce a long production specification and a compact FLUX conditioning prompt. The other visual IDs are context only. Preserve every selected ID and kind and the full component hierarchy. Do not change visual count. Return only JSON.",
            batch_context,batch_schema,stage=batch_stage,profile=profile,
            semantic=lambda value,g=batch_graph:validate_visuals(value,g))
        rows.extend(value["visuals"])
    result={"visuals":rows}
    engine.check_schema(result,schema);validate_visuals(result,graph)
    Forge.atomic_json(final_path,{"version":VERSION,"identity":key,"stage":stage,"result":result})
    return result

def apply_materials(graph,value):
    validate_visuals(value,graph)
    result=copy.deepcopy(graph)
    prompts={m["id"]:m["prompt"] for m in value["visuals"]}
    for row in result["meshes"]:row["prompt"]=prompts[row["id"]]
    return result

def acceptance(Forge,engine,folder,context,asset,profile):
    schema=engine.obj({
        "checks":engine.array(engine.obj({
            "scope":engine.enum(("geometry","materials","assembly","motion","lights","controls","presentation","provenance")),
            "expected":engine.string(600,10),"evidence":engine.string(600,10),
            "availability":engine.enum(("lab","manual","future_backend"))}),3,18),
        "blocking_requirements":engine.array(engine.string(500,10),0,12),
        "review_protocol":engine.string(2400,60)})
    return packet(Forge,engine,folder,"acceptance",
        "Plan concrete acceptance checks for the actual approved asset graph. Classify checks as lab, manual or future backend. This is a plan, not a test result. Do not claim success. Return only JSON.",
        context,schema,stage="specialist_acceptance_"+asset["id"],profile=profile)
