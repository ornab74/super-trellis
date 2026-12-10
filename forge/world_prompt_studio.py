"""World-specific production dossiers before image/mesh inference.

A whole-mesh world entity is not a component rig. These plans describe
requirements and generate compact image briefs without changing gameplay,
geometry budgets, controllers or existing approved asset definitions.
"""
from __future__ import annotations
import hashlib
import json
import re

VERSION = "forge-world-dossiers-v1"
ID = re.compile(r"^[a-z][a-z0-9_]{0,47}$")

POLICY = """Design ONE selected world visual, not the entire scene. Develop a long,
coherent production specification for this exact subject in the requested game's
visual language. Cover silhouette, physical proportions, materials, construction,
orientation, intended use, relevant moving components, assembly interfaces and
acceptance evidence. Separate the single complete reference mesh from future
component decomposition, rigging, skinning, physics and game-specific control
requirements. The ordinary world compiler binds a whole visual GLB; do not claim
that its parts are independently animated. For a menu object use the requested
portal, selector or emblem role, design it around the actual game identity and
preserve engine-authored labels and motion. Do not add assets, change IDs,
controllers, dimensions, objectives or allocation. The compact conditioning
prompt describes the isolated complete visual, not the full gameplay environment,
with geometry and exclusions first, neutral reference illumination and no unrelated
objects, backdrop, text or watermark. Return the exact JSON. Requirements and
acceptance checks are plans, never claims of executed tests."""


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
        separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def category_for(entity, compiler):
    # Route from this entity's own label before considering its controller or
    # the richer brief. Never classify a vendor from a nearby motorcycle.
    label = str(entity.get("label", ""))
    controller = entity.get("controller", "static")
    hits = [key for key, pattern in compiler.KEYWORDS.items()
            if re.search(pattern, label, re.I)]
    if hits:
        return hits[0]
    if controller in ("vehicle", "aircraft", "watercraft"):
        return controller
    subject = str(entity.get("asset_prompt", ""))
    if controller == "character":
        return "animal" if re.search(compiler.KEYWORDS["animal"], subject, re.I) else "person"
    return next((key for key, pattern in compiler.KEYWORDS.items()
                 if re.search(pattern, subject, re.I)), "other")


def requests(entities, menu, compiler, first_reference=False):
    rows = []
    seen = set()
    for index, entity in enumerate(entities):
        eid = entity["id"]
        if not ID.fullmatch(eid) or "entity_" + eid in seen:
            raise ValueError("Invalid or duplicate selected world entity ID")
        seen.add("entity_" + eid)
        rows.append({"id": "entity_" + eid, "binding": eid, "kind": "entity",
            "label": entity["label"], "category": category_for(entity, compiler),
            "controller": entity["controller"], "dimensions_m": entity["size"],
            "capabilities": entity["capabilities"], "initial_prompt": entity["asset_prompt"],
            "reference_override": bool(first_reference and index == 0)})
    for role in menu:
        name = role["role"]
        if name not in ("portal", "selector", "emblem") or "menu_" + name in seen:
            raise ValueError("Invalid or duplicate menu role")
        seen.add("menu_" + name)
        rows.append({"id": "menu_" + name, "binding": name, "kind": "menu",
            "label": name, "category": "other", "initial_prompt": role["asset_prompt"],
            "reference_override": False})
    return rows


def response_schema(engine, row):
    return engine.obj({"id": engine.enum([row["id"]]),
        "production_spec": engine.string(8000, 150),
        "conditioning_prompt": engine.string(1250, 100),
        "component_requirements": engine.array(engine.string(650, 10), 1, 12),
        "interaction_requirements": engine.array(engine.string(650, 10), 0, 12),
        "acceptance_checks": engine.array(engine.string(650, 10), 3, 12),
        "deferred_requirements": engine.array(engine.string(650, 10), 0, 12)})


def prepare(Forge, engine, compiler, world, brief, plan, entities, menu, *,
            quality, profile, first_reference=False, port=8000):
    """Plan only the already selected visuals, using the existing local server."""
    if profile not in ("studio", "deep"):
        raise ValueError("World dossiers require Studio or Deep planning")
    rows = requests(entities, menu, compiler, first_reference)
    context = {"version": VERSION, "compiler_version": compiler.VERSION,
        "brief": brief, "plan": plan, "quality": quality, "profile": profile,
        "selected_visuals": rows, "whole_mesh_only": True}
    key = digest({"context": context, "policy": POLICY})[:24]
    folder = world / "prompt-dossiers" / key
    results = {"entity_prompts": {}, "menu_prompts": {}, "dossiers": []}
    for number, row in enumerate(rows, 1):
        print(f"[World prompt studio] {number}/{len(rows)} {row['id']}", flush=True)
        # A supplied image is the actual reference; never fabricate a FLUX prompt
        # or spend an extra model call for an image that will not be generated.
        if row["reference_override"]:
            results["dossiers"].append({"id": row["id"], "source": "provided_image", "state": "planned"})
            continue
        schema = response_schema(engine, row)
        prompt_context = {"brief": brief, "plan": plan, "asset": row,
            "quality": quality, "selected_visual_count": len(rows),
            "runtime_scope": "whole visual GLB with reviewed engine controls; no automatic rigging"}
        identity = digest({"context": prompt_context, "schema": schema, "version": VERSION,
                           "compiler_version": compiler.VERSION, "profile": profile, "policy": POLICY})
        path = folder / (row["id"] + ".json")
        if path.is_file():
            saved = Forge.read_json(path, ceiling=2 * 1024 * 1024)
            if saved.get("identity") != identity:
                raise RuntimeError("World visual dossier identity mismatch: " + row["id"])
            value = saved["result"]
        else:
            stage = ("world_menu_visual_" if row["kind"] == "menu" else "world_entity_visual_") + row["binding"]
            value = engine.request_json(POLICY, json.dumps(prompt_context, ensure_ascii=False), schema,
                stage=stage, profile=profile, port=port, budget=8192, timeout=1200,
                audit_path=path.with_name(path.stem + "-audit.json"))
        engine.check_schema(value, schema)
        if value["id"] != row["id"]:
            raise ValueError("World visual dossier changed its assigned ID")
        if not path.is_file():
            Forge.atomic_json(path, {"version": VERSION, "identity": identity, "result": value})
        target = results["menu_prompts" if row["kind"] == "menu" else "entity_prompts"]
        target[row["binding"]] = value["conditioning_prompt"]
        results["dossiers"].append({"id": row["id"], "source": "muse_design_dossier",
            "state": "planned", "path": path.relative_to(world).as_posix(),
            "conditioning_sha256": hashlib.sha256(value["conditioning_prompt"].encode()).hexdigest()})
    Forge.atomic_json(folder / "index.json", {"version": VERSION, "identity": key,
        "selected_visual_count": len(rows), "dossiers": results["dossiers"],
        "limitation": "Planning only; actual mesh generation, binding and runtime checks are separate."})
    results["index"] = (folder / "index.json").relative_to(world).as_posix()
    return results
