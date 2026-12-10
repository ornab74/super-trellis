"""Independently checkpointed design dossiers for the fixed advanced city pack.

No model inference beyond Muse planning is performed here. The existing
advanced worker retains responsibility for generation, fit and assembly.
"""
from __future__ import annotations
import hashlib
import json

VERSION = "forge-advanced-dossiers-v1"

ROLE_TYPES = {
    "tower": ("building", "Commercial high-rise tower"),
    "midrise": ("building", "Mid-rise commercial and residential building"),
    "corner_shop": ("building", "Corner shop building"),
    "stop_sign": ("sign", "Roadside octagonal stop sign"),
    "streetlamp": ("lighting", "Urban cantilevered streetlamp"),
    "signal_housing": ("sign", "Three-aspect traffic signal housing"),
    "bike_body": ("vehicle", "Motorcycle chassis without wheels or steering parts"),
    "bike_wheel": ("vehicle", "Independent motorcycle tire and wheel assembly"),
    "bike_fork": ("vehicle", "Independent motorcycle front suspension fork"),
    "bike_handlebar": ("vehicle", "Independent motorcycle handlebar assembly"),
    "asphalt": ("road", "Orthographic asphalt diffuse material tile"),
    "sidewalk": ("road", "Orthographic concrete sidewalk diffuse material tile"),
}

POLICY = """Act as the production artist and technical architect of exactly one
allocated advanced-demo visual. The fixed role requirement is authoritative:
never turn a wheel, fork, handlebar or empty signal housing into the complete
vehicle or fixture. Use the original world brief, approved art direction,
neighboring role contracts, quality profile and current assembly capabilities.
Develop a coherent design specification with material vocabulary, silhouette,
physical construction, fitting and orientation requirements, neighboring part
interfaces, generation exclusions, and realistic acceptance checks. Keep the
motorcycle's visual identity consistent across its four roles. Independent
meshes may have imperfect attachment fit; do not assert an untested rig. A
surface role is a flat diffuse material, not a model or a street photograph.
The detailed specification is separate from the compact image-conditioning
prompt. The compiler prefixes the unchanged fixed geometry requirement to the
conditioning prompt; respect the supplied remaining character allowance. Put
recognizable geometry, design details and material constraints first. Avoid
unrelated scenery, baked lighting, logos, labels and contradictory descriptions.
Do not add roles, modify assembly code, alter generation budgets or claim that
planning alone proves the mesh, physics, animation or visual quality. Return
only the specified JSON object."""


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
        separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def compose_prompt(requirement, brief):
    """Keep the historical cache key formula, including its truncation rule."""
    return (requirement + " " + brief)[:1400]


def prepare(Forge, engine, world, source, art, roles, surfaces, *, quality,
            profile, generation_profiles):
    if profile not in ("studio", "deep"):
        raise ValueError("Advanced role dossiers require Studio or Deep")
    if set(roles) & set(surfaces) or set(roles) | set(surfaces) != set(ROLE_TYPES):
        raise ValueError("Advanced dossier role inventory differs from the reviewed compiler")
    if set(generation_profiles) != set(roles):
        raise ValueError("Missing fixed mesh generation profile")
    folder = world / "advanced" / "role-dossiers"
    # Pin the actual inputs for interrupted planning. Do not silently switch
    # profile, source design or generation contracts halfway through a pack.
    context = {"version": VERSION, "source": source, "art": art,
        "quality": quality, "profile": profile, "mesh_roles": roles,
        "surface_roles": surfaces, "generation_profiles": generation_profiles}
    key = digest({"context": context, "policy": POLICY})
    identity = folder / "identity.json"
    if identity.is_file():
        if Forge.read_json(identity).get("identity") != key:
            raise RuntimeError("Advanced role planning inputs changed; resume with the original planning profile and source")
    else:
        Forge.atomic_json(identity, {"version": VERSION, "identity": key, "profile": profile})
    output = []
    requirements = {**roles, **surfaces}
    for role, requirement in requirements.items():
        category, label = ROLE_TYPES[role]
        surface = role in surfaces
        cap = min(1250, 1400 - len(requirement) - 1)
        if cap < 100:
            raise ValueError("Fixed requirement leaves insufficient conditioning space")
        row = {"id": role, "label": label, "category": category,
               "kind": "surface" if surface else "mesh",
               "purpose": "Fixed advanced-demo role; independently generated visual",
               "fixed_requirement": requirement}
        details = {**context, "asset": row,
            "generation_profile": generation_profiles.get(role),
            "conditioning_character_limit": cap,
            "assembly_contract": "Use the existing deterministic fitting, pivots, collision and emitter logic. Do not change component count or placement."}
        schema = engine.obj({"role": engine.enum([role]),
            "production_spec": engine.string(8000, 150),
            "prompt": engine.string(cap, 100), "review": engine.string(600, 20),
            "interfaces": engine.array(engine.string(500, 10), 1, 10),
            "acceptance_checks": engine.array(engine.string(500, 10), 3, 12),
            "deferred_requirements": engine.array(engine.string(500, 10), 0, 10)})
        path = folder / (role + ".json")
        role_key = digest({"pack": key, "role": role, "schema": schema})
        if path.is_file():
            saved = Forge.read_json(path, ceiling=2 * 1024 * 1024)
            if saved.get("identity") != role_key:
                raise RuntimeError("Advanced role checkpoint identity changed: " + role)
            value = saved["result"]
            print("[advanced prompts] Reusing " + role, flush=True)
        else:
            print("[advanced prompts] Designing " + role, flush=True)
            stage = ("advanced_surface_visual_" if surface else "advanced_role_visual_") + role
            value = engine.request_json(POLICY, json.dumps(details, ensure_ascii=False), schema,
                stage=stage, profile=profile, budget=8192, timeout=1200,
                audit_path=folder / (role + "-audit.json"))
        engine.check_schema(value, schema)
        if value["role"] != role or len(value["prompt"]) > cap:
            raise ValueError("Role or conditioning budget mismatch: " + role)
        if not path.is_file():
            Forge.atomic_json(path, {"version": VERSION, "identity": role_key, "result": value})
        output.append({"role": role, "prompt": value["prompt"], "review": value["review"]})
    Forge.atomic_json(folder / "index.json", {"version": VERSION, "identity": key,
        "profile": profile, "roles": [x["role"] for x in output],
        "limitation": "Planned specifications, not executed generation or acceptance tests."})
    return {"assets": output}
