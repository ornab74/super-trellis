"""Model-authored nested prompt trees for bounded Muse production requests.

The architect invents the specialist hierarchy, one author expands each node,
and an editor reconciles the tree. Only the final existing worker executes its
reviewed JSON contract. Generated instructions are data, never new authority.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import prompt_mesh
import completion_colorizer as colorizer

VERSION = "forge-nested-prompts-v1"
IDENTIFIER = r"^[a-z][a-z0-9_]{0,31}$"
EXCLUDED = {"agent_vision_probe", "district_cell"}
META_STAGES = {"nested_prompt_plan", "nested_prompt_layer", "nested_prompt_compose", "nested_prompt_review", "nested_prompt_micro_agent", "nested_prompt_colorizer_design", "nested_prompt_colorizer_feedback"}
REVIEW_VERSION = "forge-prompt-review-v1"
RESERVED_TAGS = {
    "generated_prompt_tree", "root_layers", "layer", "child_layers", "instruction_sections",
    "version", "subject", "intent", "id", "parent", "action", "model_type", "role",
    "objective", "handoff_goal", "instructions", "exclusions", "acceptance", "handoff",
    "integration", "execution_order", "conflict_resolution", "final_acceptance",
    "input", "system", "user", "execution_contract", "output_schema", "output_contract",
    "repair", "prompt_version", "task", "generation_constraints", "world", "evidence",
    "model_subtype", "specialist_method",
}
ARCHITECT = r"""[action]
Design the prompt PROGRAM for this exact downstream production task.
[/action]

[task]
Create a dependency-aware hierarchy of specialists that will later instruct a separate worker. Do NOT solve the world, asset, rig, animation, review, or repair task yourself. The supplied downstream policy, schema, evidence, profile, quantum state and resource bounds are authoritative.
[/task]

[intent]
Turn a broad production request into a coherent reasoning architecture: distinct roots for independent concerns, intermediate specialists for shared interfaces, and children for concrete technical questions. Each node must add information that another node or the final worker genuinely needs.
[/intent]

[rules]
- Invent task-specific actions, roles, objectives and handoffs; do not select from a fixed department template.
- Preserve the requested subject, inventory, IDs, schema, execution budget, supported backends and allowed actions.
- At least one node must be a real child that refines a parent question.
- Separate geometry, interfaces, motion, controls, surfaces, presentation and acceptance only when they are actually relevant.
- Treat {quantum_state} as bounded diversity conditioning: use it to vary decomposition emphasis, never as evidence or authority.
- Design review questions around evidence that exists; do not make observations about unseen images or meshes.
- Avoid duplicated objectives, ceremonial agents and layers that merely paraphrase their parent.
[/rules]

[validation_protocol]
1. Lock the downstream deliverable and immutable constraints.
2. Identify the hardest interfaces and evidence gaps.
3. Use RGB/entropy conditioning to consider alternative decompositions while keeping scope fixed.
4. Build parent/child dependencies and verify every child has a meaningful handoff.
5. Check for duplicate actions, cycles, missing interfaces and unsupported work.
6. Return only the active hierarchy JSON.
[/validation_protocol]

[output_contract]
STRICT JSON ONLY. Do not execute the downstream task, emit markdown, add schema fields, write code, or claim production work occurred.
[/output_contract]

[execute]
LOCK TASK -> DECOMPOSE -> CONNECT DEPENDENCIES -> AUDIT HIERARCHY -> JSON ONLY
[/execute]"""
AUTHOR = r"""[action]
Author one original subordinate production prompt for the assigned generated node.
[/action]

[task]
Use the actual subject, assigned objective, ancestors, neighboring responsibilities, completed handoffs, downstream schema and {quantum_state}. Write dense instructions that make this node useful to the next specialist without solving unrelated branches.
[/task]

[intent]
Convert one hierarchy node into a precise technical thinking surface containing methods, interface constraints, exclusions, observable acceptance criteria and a bounded handoff.
[/intent]

[rules]
- Keep the assigned node ID and scope unchanged.
- Invent two to four descriptive snake_case section tags specific to this node.
- Every section must contribute distinct subject-specific guidance.
- Explain required inputs, physical/visual relationships, invariants, failure modes and evidence still needed.
- Use RGB semantic emphasis and Shannon entropy only to diversify valid attention; never invent measurements.
- Respect the shared character budget and reserved protocol tags.
- Do not copy another layer, emit bracket markup inside values, change inventories, add tools, or claim unseen production results.
[/rules]

[validation_protocol]
1. Reconcile parent objective and downstream deliverable.
2. Identify the node's exact interfaces and dependencies.
3. Generate alternatives under the bounded quantum conditioning signal.
4. Select precise instructions compatible with engine capabilities.
5. Define observable acceptance and failure conditions.
6. Verify handoff is narrower than the whole task and useful to its consumer.
[/validation_protocol]

[output_contract]
Return only the specified schema fields. You are authoring instructions, not executing the asset/world task.
[/output_contract]

[execute]
UNDERSTAND NODE -> DETAIL INTERFACES -> DEFINE EVIDENCE -> VERIFY HANDOFF -> JSON ONLY
[/execute]"""
EDITOR = r"""[action]
Integrate the independently authored prompt layers into one coherent downstream instruction program.
[/action]

[task]
Reconcile dependencies, overlaps, incompatible constraints, physical interfaces, material/motion requirements, evidence expectations and the latest colorizer/quantum feedback. Preserve the actual user intent, immutable execution contract and response schema.
[/task]

[intent]
Produce a concise integration handoff that tells the final worker what must be resolved first, what constraints cross layer boundaries, what can be deferred, and what evidence is required for acceptance.
[/intent]

[rules]
- Preserve every approved layer; do not silently discard difficult constraints.
- Resolve conflicts in favor of schema, supported capabilities and verified evidence.
- Treat {quantum_state} and colorizer feedback as advisory attention signals only.
- Do not solve the final task, change asset count, add fields/tools, or claim tests occurred.
- Identify ordering and interfaces rather than repeating all layer text.
[/rules]

[validation_protocol]
1. Trace execution order through parent/child dependencies.
2. Reconcile shared geometry, transforms, materials, controls and evidence.
3. Identify contradictions and choose the schema-valid resolution.
4. Check deferred requirements remain explicit.
5. Write final acceptance conditions that are observable and bounded.
[/validation_protocol]

[output_contract]
Return only the requested synthesis JSON.
[/output_contract]

[execute]
ORDER -> RECONCILE -> RESOLVE CONFLICTS -> DEFINE ACCEPTANCE -> JSON ONLY
[/execute]"""


MESH_ARCHITECT =

MESH_ARCHITECT = ARCHITECT + r"""[expanded_mesh_rules]\nThis task supports an expanded prompt mesh. Choose enough distinct nodes to
cover actual technical dependencies, using the supplied adaptive layer/depth
bounds. Use compact, precise metadata so the full tree fits. Prefer purposeful
intermediate specialist branches with narrow child leaf micro-agents. Each
non-root leaf will receive an independent inference call. Partition by
actual component, interaction, surface, control, motion, geometry or acceptance
interface when relevant, not by a fixed department list. Do not duplicate
questions simply to reach the maximum. Each objective must have a specific\ndeliverable and its handoff must benefit a parent or final worker.\n[/expanded_mesh_rules]"""
MICRO_AUTHOR = AUTHOR + r"""[micro_agent_rules]\nYou are a single narrow-scope micro-agent executing an instruction-authoring
assignment, not designing the whole asset. Read the assigned leaf's parent,
ancestors, neighboring objectives and received handoffs. Refine exactly one
technical interface or verification problem, identify its inputs, outputs,
invariants, failure modes and testable handoff. Invent subject-specific bracket
section names; use your shared character budget for dense useful detail.
Avoid broad restatements of the root task and do not expand the inventory.
Your answer is subordinate prompt instructions, not evidence of production.\n[/micro_agent_rules]"""
MESH_RESERVED = RESERVED_TAGS | {"agent_kind", "micro_agent"}
COLOR_RESERVED = MESH_RESERVED | {"color", "colorrangelimitor", "completion", "colorizer_feedback", "completion_gradient", "completion_colorizer", "gradient_stop", "branch_color", "state", "range_rationale", "summary", "focus", "feedback_item", "target", "reason", "advice"}

CRITIC = r"""[action]
Independently audit the generated prompt program before it reaches the production worker.
[/action]

[task]
Inspect the original task, schema, authored hierarchy, layer instructions, integration handoff, colorizer state and {quantum_state}. Find concrete prompt defects that would materially reduce correctness.
[/task]

[intent]
Separate blocking contradictions from optional refinements and target the smallest repairable surface without pretending prompt review proves the asset, game, rig or animation itself.
[/intent]

[rules]
- A blocking finding must name a specific defect and an existing repair target.
- Use a leaf target only when changing that leaf can resolve the issue.
- Use @integration for ordering/cross-layer clarification and @tree only for true structural defects.
- Do not invent defects to fill a quota.
- Do not change inventory, schema, permissions, execution budget or backend.
- Quantum/color signals may prioritize inspection but cannot establish a defect without a logical contract/evidence basis.
- If the prompt program is adequate, return no findings.
[/rules]

[validation_protocol]
1. Check task/scope fidelity.
2. Check parent-child dependency coherence.
3. Check physical, gameplay and material interfaces.
4. Check evidence and acceptance observability.
5. Check schema/authority conflicts.
6. Classify minimal blocking/advisory findings.
[/validation_protocol]

[output_contract]
Return only the specified review JSON. Never claim an unrun production test passed.
[/output_contract]

[execute]
AUDIT -> TARGET DEFECTS -> CLASSIFY -> JSON ONLY
[/execute]"""



def review_schema


def review_schema(leaves):
    return obj({"findings": array(obj({
        "target": enum(list(leaves) + ["@integration", "@tree"]),
        "severity": enum(["blocking", "advisory"]),
        "problem": string(600, 25),
        "revision_goal": string(700, 25)}), 0, 8),
        "summary": string(1200, 30)})


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
        separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def obj(props):
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def string(maximum, minimum=1, **extra):
    return {"type": "string", "minLength": minimum, "maxLength": maximum, **extra}


def array(items, minimum, maximum):
    return {"type": "array", "items": items, "minItems": minimum, "maxItems": maximum}


def enum(values):
    return {"type": "string", "enum": sorted(values)}


def enabled(stage, profile, registered):
    return profile in ("studio", "deep") and stage in registered and stage not in EXCLUDED | META_STAGES


def limits(policy, user, schema, profile, window, completion, image_count):
    # Reserve space for the original downstream task, schema, images and
    # completion. The shared compiler performs its own final context check.
    original = len(json.dumps({"policy": policy, "input": user, "schema": schema},
                              ensure_ascii=True).encode("utf-8"))
    available = window - min(completion, window // 3) - original - 12500 - 4096 * image_count
    if available < 6000 + 3 * 2400:
        # Keep a smaller completion reservation for unusually large evidence
        # packets; the final compiler will still enforce the actual ceiling.
        available = window - 4096 - original - 12500 - 4096 * image_count
    max_count = min(9 if profile == "deep" else 6, (available - 6000) // 2400)
    if image_count:
        max_count = min(max_count, 4)
    if max_count < 3:
        raise ValueError("Nested prompt context is too large; select Deep or split the task")
    minimum = min(max_count, 5 if profile == "deep" and not image_count else 3)
    layer_bytes = min(6600 if profile == "deep" else 4000, (available - 6000) // max_count)
    text_cap = min(4400 if profile == "deep" else 2500, max(900, layer_bytes - 1850))
    minimum_text = min(1500 if profile == "deep" else 850, max(420, text_cap // 2))
    return {"min_layers": minimum, "max_layers": max_count, "max_depth": 3,
            "layer_bytes": layer_bytes, "instruction_chars": text_cap,
            "minimum_instruction_chars": minimum_text, "tree_bytes": available}


def plan_schema(bounds):
    compact = "mesh_version" in bounds
    node = obj({"id": string(32, 1, pattern=IDENTIFIER),
        "parent": string(32, 0, pattern=r"^(?:[a-z][a-z0-9_]{0,31})?$"),
        "action": string(80 if compact else 100, 5), "model_type": string(60 if compact else 80, 3),
        "role": string(80 if compact else 100, 5), "objective": string(220 if compact else 380, 30),
        "handoff_goal": string(140 if compact else 220, 10)})
    return obj({"subject": string(180, 3), "intent": string(550, 30),
                "layers": array(node, bounds["min_layers"], bounds["max_layers"])})


def ordered_plan(plan, bounds):
    nodes = plan["layers"]
    ids = {node["id"]: node for node in nodes}
    if len(ids) != len(nodes) or not bounds["min_layers"] <= len(nodes) <= bounds["max_layers"]:
        raise ValueError("Duplicate layer ID or invalid layer count")
    if any(not re.fullmatch(IDENTIFIER, key) for key in ids):
        raise ValueError("Invalid layer identifier")
    normalize = lambda text: " ".join(text.lower().split())
    for field in ("action", "objective"):
        if len({normalize(n[field]) for n in nodes}) != len(nodes):
            raise ValueError("Each layer must have a distinct " + field)
    pending = list(nodes)
    depths = {"": 0}
    order = []
    while pending:
        ready = [n for n in pending if n["parent"] in depths]
        if not ready:
            raise ValueError("Layer hierarchy contains a cycle or unknown parent")
        for n in ready:
            depth = depths[n["parent"]] + 1
            if depth > bounds["max_depth"]:
                raise ValueError("Generated hierarchy exceeds depth limit")
            depths[n["id"]] = depth
            order.append(n)
            pending.remove(n)
    if max(depths.values()) < 2:
        raise ValueError("At least one genuine nested child layer is required")
    return order


def layer_schema(node, bounds):
    cap = bounds["instruction_chars"]
    return obj({"id": enum([node["id"]]),
        "instructions": string(500, 120),
        "sections": array(obj({"tag": string(32, 3, pattern=IDENTIFIER),
            "content": string(min(2200, max(300, cap // 2)), 150)}), 2, 4),
        "exclusions": string(360, 60), "acceptance": string(550, 100),
        "handoff": string(350, 60)})


COMPOSITION_SCHEMA = obj({"execution_order": string(900, 150),
    "integration": string(1900, 350), "conflict_resolution": string(800, 120),
    "final_acceptance": string(900, 120)})


def section(name, value):
    # Values are literal quoted strings, never interpreted as bracket commands.
    if not re.fullmatch(IDENTIFIER, name):
        raise ValueError("Invalid bracket section name")
    escaped = json.dumps(value, ensure_ascii=False, allow_nan=False)
    escaped = escaped.replace("[", r"\u005b").replace("]", r"\u005d")
    return "[" + name + "]\n" + escaped + "\n[/" + name + "]"


def group(name, children):
    return "[" + name + "]\n" + "\n\n".join(children) + "\n[/" + name + "]"


def render(plan, layers, composition, mesh=False, color_packet=None):
    kinds = prompt_mesh.agent_kinds(plan["layers"]) if mesh else {}
    colors = {n["id"]:n for n in color_packet["projection"]["nodes"]} if color_packet else {}
    def node_block(node):
        body = layers[node["id"]]
        fields = [section(k, node[k]) for k in
                  ("id", "parent", "action", "model_type", "role", "objective", "handoff_goal")]
        if mesh:
            fields.append(section("agent_kind", kinds[node["id"]]))
        if color_packet:
            row=colors[node["id"]]
            fields.extend([section("color",row["color"]),section("branch_color",row["branch_color"]),
                           section("completion",{"percent":row["percent"],"branch_percent":row["branch_percent"],"state":row["state"],"branch_state":row["branch_state"]})])
        fields.append(section("instructions", body["instructions"]))
        fields.append(group("instruction_sections", [section(s["tag"], s["content"]) for s in body["sections"]]))
        fields.extend(section(k, body[k]) for k in ("exclusions", "acceptance", "handoff"))
        children = [node_block(n) for n in plan["layers"] if n["parent"] == node["id"]]
        if children:
            fields.append(group("child_layers", children))
        return group("layer", fields)
    fields=[section("version", VERSION),section("subject", plan["subject"]),section("intent", plan["intent"])]
    if color_packet:
        policy=color_packet["policy"]
        projected=color_packet["projection"]
        feedback=color_packet["feedback"]
        fields.append(group("completion_colorizer",[
            section("action",policy["action"]),section("role",policy["role"]),
            section("objective",policy["objective"]),section("instructions",policy["feedback_prompt"]),
            section("colorrangelimitor",colorizer.LIMIT),section("range_rationale",policy["range_rationale"]),
            group("completion_gradient",[group("gradient_stop",[section("completion",s["percent"]),
                section("color",s["color"]),section("state",s["label"])]) for s in policy["stops"]]),
            section("completion", {k:projected[k] for k in ("passed","total","percent","reviewed")}),
            group("colorizer_feedback",[section("summary",feedback["summary"]),
                group("focus",[group("feedback_item",[section(k,f[k]) for k in ("target","reason","advice")]) for f in feedback["focus"]])])]))
    fields.extend([group("root_layers", [node_block(n) for n in plan["layers"] if not n["parent"]]),
        group("integration", [section(k, composition[k]) for k in COMPOSITION_SCHEMA["required"]])])
    return group("generated_prompt_tree",fields)


def prepare(*, policy, user, schema, stage, profile, context_window, completion,
            request, validate, write, audit_path=None, image_count=0, image_hashes=(), compiler_version="",
            review=False, expanded=False, colorize=False, quantum_state=None):
    """Generate and checkpoint a new tree for the exact downstream inputs.

    request is the existing local Muse JSON worker with recursive authoring
    disabled; no model-selected shell commands, paths or new capabilities.
    """
    bounds = limits(policy, user, schema, profile, context_window, completion, image_count)
    task = {"stage": stage, "policy": policy, "input": user, "schema": schema,
            "profile": profile, "bounds": bounds, "image_count": image_count,
            "image_hashes": list(image_hashes), "compiler_version": compiler_version,
            "quantum_state": quantum_state,
            "vision_note": "Prompt authors receive text only; the downstream reviewer receives actual images."}
    key = digest({"version": VERSION, "task": task, "architect": ARCHITECT,
                  "author": AUTHOR, "editor": EDITOR})
    folder = Path(audit_path).with_suffix(".nested") / key[:24] if audit_path else None
    # Keep the exact prior identity for old accepted or interrupted trees.
    # Larger bounds apply only to new tasks, not to in-flight legacy work.
    legacy_exists = folder is not None and any((folder / name).is_file() for name in
                    ("plan.json", "review-layout.json", "tree.json"))
    mesh = bool(expanded and not legacy_exists)
    if mesh:
        bounds = prompt_mesh.expanded_bounds(bounds, profile, image_count)
        task["bounds"] = bounds
        key = digest({"version": VERSION, "task": task, "architect": MESH_ARCHITECT,
                      "author": AUTHOR, "micro_author": MICRO_AUTHOR, "editor": EDITOR})
        folder = Path(audit_path).with_suffix(".nested") / key[:24] if audit_path else None
    # Keep v3.2 identities and bounds exactly for already started trees.
    colored = bool(mesh and colorize and review and not (folder is not None and
                   any((folder / name).is_file() for name in ("plan.json","review-layout.json","tree.json"))))
    if colored:
        legacy_budget=limits(policy,user,schema,profile,context_window,completion,image_count)
        reserve=10500
        if legacy_budget["tree_bytes"]-reserve < 6500+3*2300:
            colored=False
            print("[Colorizer] Insufficient context reserve; retaining uncolored expanded tree",flush=True)
        else:
            legacy_budget["tree_bytes"]-=reserve
            bounds=prompt_mesh.expanded_bounds(legacy_budget,profile,image_count)
            bounds["colorizer_reserved_bytes"]=reserve
            task["bounds"]=bounds
            key=digest({"version":VERSION,"task":task,"architect":MESH_ARCHITECT,
                        "author":AUTHOR,"micro_author":MICRO_AUTHOR,"editor":EDITOR,
                        "colorizer_version":colorizer.VERSION,"colorizer_design":colorizer.DESIGN,
                        "colorizer_feedback":colorizer.FEEDBACK,"surface_guidance":colorizer.SURFACE_GUIDANCE})
            folder=Path(audit_path).with_suffix(".nested")/key[:24] if audit_path else None
    reserved_tags = COLOR_RESERVED if colored else MESH_RESERVED if mesh else RESERVED_TAGS
    calls = 0
    # Preserve completed v3.0 trees byte-for-byte. New reviewed jobs pin their
    # review workflow before any inference so interruption cannot change it.
    layout_path = folder / "review-layout.json" if folder is not None else None
    if layout_path is not None and layout_path.is_file():
        if layout_path.stat().st_size > 4096 or json.loads(layout_path.read_text(encoding="utf-8")) != {"version": REVIEW_VERSION}:
            raise RuntimeError("Unsupported nested prompt review layout")
        review = True
    elif folder is not None and (folder / "tree.json").is_file():
        review = False
    elif review and layout_path is not None:
        write(layout_path, {"version": REVIEW_VERSION})

    progress = prompt_mesh.Progress(stage, key, profile, bounds, review, folder, write, colorize=colored) if mesh else None

    def checkpoint(name, role, prompt, context, contract, semantic=None):
        nonlocal calls
        path = folder / (name + ".json") if folder else None
        identity = digest({"tree": key, "step": name, "context": context, "schema": contract})
        def check(value):
            validate(value, contract)
            if semantic:
                semantic(value)
            return value
        try:
            if path is not None and path.is_file():
                if path.stat().st_size > 2 * 1024 * 1024:
                    raise ValueError("Nested prompt checkpoint exceeds size cap")
                saved = json.loads(path.read_text(encoding="utf-8"))
                if saved.get("identity") != identity or saved.get("version") != VERSION:
                    raise RuntimeError("Nested prompt checkpoint differs: " + name)
                value = check(saved["result"])
                if progress:
                    progress.step(name, "passed", cached=True, identity=identity, sha256=digest(value))
                return value
            if progress:
                progress.step(name, "running")
            print("[PromptForge] " + stage + " / " + name, flush=True)
            value = request(prompt, json.dumps(context, ensure_ascii=False), contract,
                stage=role, budget=4096, timeout=1200, semantic=semantic,
                audit_path=path.with_name(path.stem + "-audit.json") if path is not None else None)
            check(value)
            calls += 1
            if path is not None:
                write(path, {"version": VERSION, "identity": identity, "result": value})
            if progress:
                progress.step(name, "passed", cached=False, identity=identity, sha256=digest(value))
            return value
        except Exception:
            if progress:
                progress.step(name, "failed")
            raise

    plan = checkpoint("plan", "nested_prompt_plan", MESH_ARCHITECT if mesh else ARCHITECT, task, plan_schema(bounds),
                      lambda value: ordered_plan(value, bounds))
    order = ordered_plan(plan, bounds)
    if mesh:
        bounds.update(prompt_mesh.allocate_bounds(bounds, profile, len(order)))
    index = {n["id"]: n for n in order}
    kinds = prompt_mesh.agent_kinds(order) if mesh else {}
    if progress:
        progress.register(order)
    layers = {}
    color_policy=None
    color_feedback=None
    color_calls=0
    color_targets=[node["id"] for node in order]+["@integration"]
    if colored:
        color_policy=checkpoint("colorizer-design","nested_prompt_colorizer_design",colorizer.DESIGN,
            {"task":task,"tree":plan,"colorrangelimitor":colorizer.LIMIT,"state_colors":colorizer.STATE_COLORS,
             "evidence":colorizer.basis(progress.snapshot())},colorizer.policy_schema(),colorizer.validate_policy)
        progress.set_colorizer(color_policy)
        color_calls+=1

    def color_surface(target=None):
        return colorizer.surface(progress.snapshot(),color_policy,color_feedback,target) if colored else None

    def update_color_feedback(name, findings=()):
        nonlocal color_feedback,color_calls
        if not colored:
            return
        measured=colorizer.projection(progress.snapshot(),color_policy)
        context={"task":task,"gradient_policy":color_policy,"colorrangelimitor":colorizer.LIMIT,
                 "evidence":measured,"handoffs":{k:v["handoff"] for k,v in layers.items()},
                 "review_findings":list(findings),"previous_feedback":color_feedback,
                 "milestone":name,"allowed_targets":color_targets}
        color_feedback=checkpoint("colorizer-feedback-"+name,"nested_prompt_colorizer_feedback",
            colorizer.FEEDBACK,context,colorizer.feedback_schema(color_targets),
            lambda value:colorizer.validate_feedback(value,color_targets))
        progress.set_feedback(color_feedback)
        color_calls+=1

    for node in order:
        ancestors = []
        parent = node["parent"]
        while parent:
            ancestors.append({"node": index[parent], "authored": layers[parent]})
            parent = index[parent]["parent"]
        context = {"task": task, "tree": plan, "assigned_node": node,
                   "ancestors": ancestors, "completed_handoffs": {k: v["handoff"] for k, v in layers.items()},
                   "reserved_section_tags": sorted(reserved_tags)}
        def layer_check(value, n=node):
            if value["id"] != n["id"]:
                raise ValueError("Layer writer changed its assigned ID")
            tags = [s["tag"] for s in value["sections"]]
            if len(set(tags)) != len(tags) or any(t in reserved_tags or not re.fullmatch(IDENTIFIER, t) for t in tags):
                raise ValueError("Generated layer section tags must be unique and not reserved")
            length = len(value["instructions"]) + sum(len(s["content"]) for s in value["sections"])
            if not bounds["minimum_instruction_chars"] <= length <= bounds["instruction_chars"]:
                raise ValueError("Layer instructions and sections violate their shared character budget")
            normalized = [" ".join(s["content"].lower().split()) for s in value["sections"]]
            previous = {" ".join(s["content"].lower().split()) for k, v in layers.items() if k != n["id"] for s in v["sections"]}
            if len(set(normalized)) != len(normalized) or set(normalized) & previous:
                raise ValueError("Repeated section content; author unique task-specific guidance")
            # Include node metadata and structural overhead in the byte bound.
            if len(json.dumps({"node": n, "authored": value}, ensure_ascii=True).encode()) + 400 > bounds["layer_bytes"]:
                raise ValueError("Authored layer exceeds its context byte allocation")
            if any(value["instructions"].strip() == other["instructions"].strip() for k, other in layers.items() if k != n["id"]):
                raise ValueError("Duplicate authored layer instructions")
        micro = kinds.get(node["id"]) == "micro_agent"
        if mesh:
            context["agent_kind"] = kinds[node["id"]]
        if colored:
            context["completion_colorizer"]=color_surface(node["id"])
        layers[node["id"]] = checkpoint("layer-" + node["id"],
                                         "nested_prompt_micro_agent" if micro else "nested_prompt_layer",
                                         (MICRO_AUTHOR if micro else AUTHOR)+(colorizer.SURFACE_GUIDANCE if colored else ""),
                                         context, layer_schema(node, bounds), layer_check)
        if colored and len(layers)==max(1,len(order)//2):
            update_color_feedback("mid")
    update_color_feedback("authored")
    def check_composition(value):
        if len(json.dumps(value, ensure_ascii=True).encode()) > 5000:
            raise ValueError("Composition exceeds its reserved context bytes")
    composition_context={"task":task,"tree":plan,"authored_layers":layers}
    if colored: composition_context["completion_colorizer"]=color_surface("@integration")
    composition = checkpoint("composition", "nested_prompt_compose", EDITOR+(colorizer.SURFACE_GUIDANCE if colored else ""),
        composition_context, COMPOSITION_SCHEMA, check_composition)
    review_meta = None
    if review:
        # Parents and the hierarchy are immutable during refinement. Repairing
        # leaves avoids invalidating already authored descendants; the editor
        # then reconciles all changed interfaces with the entire original task.
        parents = {node["parent"] for node in order}
        leaves = [node["id"] for node in order if node["id"] not in parents]
        contract = review_schema(leaves)
        review_steps = 0

        def run_review(number, previous_findings=(), revised_ids=()):
            nonlocal review_steps
            review_steps += 1
            context = {"review_version": REVIEW_VERSION, "task": task, "tree": plan,
                       "authored_layers": layers, "composition": composition,
                       "repairable_leaf_ids": leaves, "round": number,
                       "previous_blocking_findings": list(previous_findings),
                       "revised_leaf_ids": list(revised_ids),
                       "review_scope": "Prompt quality only; no runtime evidence is implied."}
            if colored: context["completion_colorizer"]=color_surface("@integration")
            return checkpoint(f"review-{number:02d}", "nested_prompt_review", CRITIC+(colorizer.SURFACE_GUIDANCE if colored else ""),
                              context, contract)

        initial = run_review(0)
        blocking = [f for f in initial["findings"] if f["severity"] == "blocking"]
        if progress:
            progress.verdict(len(blocking),[f["target"] for f in blocking])
        update_color_feedback("review",initial["findings"])
        targets = list(dict.fromkeys(f["target"] for f in blocking))
        budget = (4 if profile == "deep" else 2) if mesh else (2 if profile == "deep" else 1)
        selected = [target for target in targets if target in leaves]
        # A known structural blocker cannot be repaired by changing leaf text.
        if "@tree" in targets:
            if progress: progress.block("hierarchy requires redesign")
            raise RuntimeError("PromptForge review blocked: hierarchy requires redesign; see review-00.json")
        if len(selected) > budget:
            if progress: progress.block("repair budget exceeded")
            raise RuntimeError("PromptForge review blocked: too many distinct leaf repairs for this profile; see review-00.json")
        final = initial
        if blocking:
            for target in selected:
                node = index[target]
                context = {"review_version": REVIEW_VERSION, "task": task, "tree": plan,
                           "assigned_node": node, "previous_layer": layers[target],
                           "parent_guidance": layers.get(node["parent"]),
                           "neighbor_handoffs": {k: v["handoff"] for k, v in layers.items() if k != target},
                           "blocking_findings": [f for f in blocking if f["target"] == target],
                           "reserved_section_tags": sorted(reserved_tags)}
                def check_repair(value, n=node):
                    layer_check(value, n)
                    if value == layers[n["id"]]:
                        raise ValueError("Repair did not change the rejected layer")
                micro = kinds.get(target) == "micro_agent"
                if colored: context["completion_colorizer"]=color_surface(target)
                layers[target] = checkpoint("repair-" + target, "nested_prompt_micro_agent" if micro else "nested_prompt_layer",
                    (MICRO_AUTHOR if micro else AUTHOR) + (colorizer.SURFACE_GUIDANCE if colored else "") + "\nRevise the previous layer specifically to address the supplied blocking findings. "
                    "Retain valid instructions and the assigned ID; do not alter the hierarchy.",
                    context, layer_schema(node, bounds), check_repair)
                review_steps += 1
            revised_context={"review_version": REVIEW_VERSION, "task": task, "tree": plan,
                 "authored_layers": layers, "previous_composition": composition,
                 "blocking_findings": blocking}
            if colored: revised_context["completion_colorizer"]=color_surface("@integration")
            composition = checkpoint("composition-revised", "nested_prompt_compose",
                EDITOR+(colorizer.SURFACE_GUIDANCE if colored else "")+"\nResolve the specific blocking findings using the actual revised layers. "
                "Do not conceal unresolved defects or claim any production test passed.",
                revised_context, COMPOSITION_SCHEMA, check_composition)
            review_steps += 1
            final = run_review(1, blocking, selected)
            unresolved = [f for f in final["findings"] if f["severity"] == "blocking"]
            if progress:
                progress.verdict(len(unresolved),[f["target"] for f in unresolved])
            update_color_feedback("rereview",final["findings"])
            if unresolved:
                if progress: progress.block("unresolved prompt review")
                names = ", ".join(sorted({f["target"] for f in unresolved}))
                raise RuntimeError("PromptForge review blocked after bounded repair: " + names +
                                   "; see review-01.json")
        review_meta = {"version": REVIEW_VERSION, "status": "reviewed",
                       "initial_findings": len(initial["findings"]),
                       "initial_blockers": len(blocking), "repaired_layers": selected,
                       "remaining_advisories": len(final["findings"]),
                       "review_sha256": digest(final), "additional_calls": review_steps,
                       "scope": "model prompt review only; not asset acceptance"}
    packet=render(plan,layers,composition,mesh=mesh)
    if len(packet.encode("utf-8"))>bounds["tree_bytes"]:
        if progress: progress.block("compiled tree exceeds context")
        raise ValueError("Compiled nested prompt exceeds context allowance; no layer silently omitted")
    if colored:
        color_packet={"policy":color_policy,"feedback":color_feedback,
                      "projection":colorizer.projection(progress.snapshot(),color_policy)}
        packet=render(plan,layers,composition,mesh=mesh,color_packet=color_packet)
    if len(packet.encode("utf-8")) > bounds["tree_bytes"]+bounds.get("colorizer_reserved_bytes",0):
        if progress: progress.block("compiled tree exceeds context")
        raise ValueError("Compiled nested prompt exceeds context allowance; no layer silently omitted")
    metadata = {"version": VERSION, "identity": key, "stage": stage, "profile": profile,
        "layers": len(order), "roots": sum(not n["parent"] for n in order),
        "authoring_calls": len(order) + 2, "new_authoring_calls": calls,
        "characters": len(packet), "sha256": hashlib.sha256(packet.encode()).hexdigest(), "bounds": bounds}
    metadata["generated_sections"] = sum(len(v["sections"]) for v in layers.values())
    if review_meta is not None:
        metadata["prompt_review"] = review_meta
        metadata["authoring_calls"] += review_meta["additional_calls"]
    if mesh:
        metadata["mesh_version"] = prompt_mesh.VERSION
        metadata["micro_agents"] = sum(k == "micro_agent" for k in kinds.values())
    if colored:
        metadata["colorizer"]={"version":colorizer.VERSION,"policy_sha256":colorizer.digest(color_policy),
            "feedback_sha256":colorizer.digest(color_feedback),"logical_calls":color_calls}
        metadata["authoring_calls"]+=color_calls
    if folder is not None:
        receipt={"metadata":metadata,"plan":plan,"layers":layers,"composition":composition,"compiled_tree":packet}
        if colored: receipt["colorizer"]=color_packet
        write(folder / "tree.json",receipt)
    if progress:
        progress.publish()
    return packet, metadata
