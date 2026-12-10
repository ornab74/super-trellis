# Dynamic prompt architecture — PromptForge v3

## Model-authored nested prompts (v3.0)

Studio and Deep now run a genuine prompt-authoring workflow before each substantive registered Muse task, rather than merely combining predefined prompt fragments. The base policies remain fixed execution and validation contracts.

1. **Prompt architect:** receives the exact downstream stage, user/project input, response schema, available capabilities, image evidence metadata and context budget. Muse invents its own hierarchy of layer IDs, parent IDs, actions, roles, model types, objectives and handoff goals. No predefined specialist department list is imposed.
2. **Independent layer authors:** Muse receives the assigned node, its ancestors' actual authored text, the rest of the hierarchy and completed handoffs. Each layer generates a substantive instruction body, two to four custom-named bracket sections with original contents, exclusions, acceptance criteria and a handoff. The child layer depends on the authored parent; this is more than a flat template selection.
3. **Integration editor:** reconciles all authored layers, ordering, dependencies, interface conflicts and acceptance requirements.
4. **Final worker:** receives the complete actual generated bracket tree, original reviewed execution policy, original input, and the unchanged response schema. The generated tree is subordinate task guidance; it cannot grant permissions or change the compiler's inventory or runtime capabilities. Image QA still receives the actual screenshots; the prompt-authoring passes receive only text and image digests/metadata.

A generated hierarchy is rendered structurally. For example, the model might invent a wheel's axle-interface layer, a child bearing-fit layer, and a section named axle_centerline. These are illustrative names, not predetermined choices:

    [generated_prompt_tree]
      [subject]
      "Exact allocated wheel"
      [/subject]
      [root_layers]
        [layer]
          [action]
          "Evaluate tire and rim construction"
          [/action]
          [model_type]
          "Rigid mechanical vehicle component"
          [/model_type]
          [instruction_sections]
            [tire_bead_geometry]
            "Task-specific instructions authored by Muse"
            [/tire_bead_geometry]
          [/instruction_sections]
          [child_layers]
            [layer]
              [action]
              "Specify the axle interface"
              [/action]
              [instruction_sections]
                [axle_centerline]
                "Original interface and measurement requirements"
                [/axle_centerline]
              [/instruction_sections]
            [/layer]
          [/child_layers]
        [/layer]
      [/root_layers]
      [integration]
      ...model-authored execution order and acceptance...
      [/integration]
    [/generated_prompt_tree]

Studio allows up to six layers; Deep up to nine, normally at least five in text-only Deep tasks. Every tree has at least one child, a maximum depth of three, and two to four model-authored section tags per layer. Context limits may reduce the maximum layer count; image-review trees are capped at four. If the task cannot fit a minimum hierarchy, planning stops with an explicit context error. Distinct actions/objectives and nonduplicate section content are checked. Names must be valid snake_case identifiers and may not spoof reserved protocol tags. All generated field values are escaped as literal data, while the compiler emits the actual structural delimiters. Instructions have enforced combined minimum/maximum character bounds; Deep normally allows up to 4,400 instruction characters per layer. No exact quality or fivefold token-length claim is made.

This adds an architect pass, one authoring pass per generated layer, and an integration pass before the existing final planning/review call. The extra reasoning can be substantially more expensive. Fast uses only the existing template compiler; the simple vision qualification probe and repeated live-cell microplanning remain lean. Previously accepted plans and graphs are not silently rewritten. New Agent Studio material work now plans each visual individually, with its own parent assembly context and authored tree. Existing completed material dossiers and interrupted legacy four-visual batches retain their identities.

For audited requests, a directory ending in .nested contains one content-addressed subdirectory per exact task identity. Inside it are plan.json, layer-ID.json checkpoints, composition.json and tree.json (the actual compiled bracket tree). The neighboring .prompt.json retains the actual generated_tree and its metadata, including layer/section counts, character length and SHA-256. Reuse checks the original task, schema, profile, relevant image hashes and prompt authoring version. Generated text may repeat project details; keep these artifacts private if the input is private. Unaudited requests can generate a tree in memory without a persisted tree directory.

Use Deep for extensive new world, environment, asset and component planning. In A, select Deep when prompted; G already exposes the profile choice. Existing cached models remain reusable and are not retroactively re-prompted. The final FLUX input remains a compact image-conditioning brief; lengthy nested instructions are for Muse, not unsupported text conditioning of TRELLIS.

## Overview

The production Muse request path compiles a fresh, versioned prompt packet for every stage. The compiler selects the task profile, the asset category and (where recognizable) a more specific subtype, and combines them with the existing reviewed execution policy, project data, schema, runtime limits and applicable production/acceptance methods.

Example envelope (illustrative; the actual packet is assembled from the request):

    [prompt_version]
    forge-prompt-v2.0
    [/prompt_version]
    [action]
    agent_technical
    [/action]
    [model_type]
    vehicle
    [/model_type]
    [category_vehicle]
    ... category-specific geometry and rig requirements ...
    [/category_vehicle]
    [subtype_motorcycle]
    ... motorcycle-specific axle, steering and assembly requirements ...
    [/subtype_motorcycle]
    [execution_contract]
    ... existing reviewed policy ...
    [/execution_contract]
    [output_contract]
    ... exact validated JSON contract ...
    [/output_contract]

The user packet contains the actual stage, model type, subtype, subject, world context, generation constraints, input and evidence metadata. Input remains data, not executable instructions. Delimiter-like text inside user data is JSON-escaped. The bracket sections do not grant permissions or replace the actual JSON response schema.

## Prompt stages

| Existing stage | Dynamic role |
|---|---|
| world_layout | World architecture director |
| gameplay_blueprint | Gameplay and interaction architect |
| district_cell | District layout and continuity |
| advanced_art_direction | Environment art and presentation |
| advanced_asset_director | Neural environment asset briefs |
| advanced_animation_director | Reviewed motion preset and camera director |
| advanced_technical_qa | Independent structural QA |
| agent_vision_probe | Image input qualification |
| agent_production_director | Asset-library production allocation |
| agent_technical_* | Component graph design |
| agent_qa_* | Visual and functional acceptance |
| mechanic_component_selection | Source-component selection |
| mechanic_visual_review | Reconstruction and motion review |
| world_visual_review | Presentation review |
| production_supervisor | Evidence-led production supervision |
| godot_repair | Reviewed diagnostic recovery |

The shared retry packet adds the actual validation failure and a targeted correction instruction. No free-form executable patching is authorized by this change.

The category library covers all 21 current Agent Studio categories. Subtype routing distinguishes, for example, motorcycle versus automobile, marine mammal versus fish versus quadruped versus bird, high-rise versus accessible interior, and storage furniture versus other furniture. An allocated asset's category takes precedence over unrelated words in the overall game brief.

## Five additional planning agents

In Agent Studio (G), Studio and Deep profiles invoke these checkpointed specialist stages before newly planned graphs are finalized:

| Agent | Scope | Output and downstream use |
|---|---|---|
| Requirements architect | Once per new library | Project identity, desired experience, world needs, asset priorities, deferred systems; feeds allocation |
| Assembly architect | Per asset | Rest pose, part decomposition, attachment requirements, reuse, risks; feeds graph and motion planning |
| Motion and interaction engineer | Per asset | Rig strategy, movement and state plans, dependencies, verification; feeds graph planning |
| Material and conditioning director | Per individual visual (legacy interrupted batches preserved) | Long per-visual production specifications (up to 6,500 characters), compact FLUX briefs, review focus; replaces only graph visual prompts, preserving IDs, kinds and hierarchy |
| Acceptance architect | Per asset | Planned checks, required evidence and availability (lab/manual/future backend); feeds the existing visual QA reviewer |

Each dossier is schema-validated, tied to an input identity, saved separately and reused when the same job resumes. Existing final graphs are not rewritten. Fast uses the expanded shared compiler but skips these extra dossier passes. This is a multi-agent planning pipeline using the same local Muse model, not five separately loaded language models.

## Long planning versus compact generation

The original Muse policy stages and subsequent specialist stages are routed through the compiler. Version 3 adds the model-authored architect, layer-author and integration-editor stages. The compiler adds meaningful category, task and QA sections within the active context allowance. A complex Deep task receives more detail than a tiny qualification probe or a context-constrained Fast request. There is no fixed fivefold padding or token-count guarantee. Input and the reviewed contract are preserved; optional elaboration is reduced when necessary, and oversized packets fail closed.

World and Agent Studio user briefs allow up to 12,000 characters. Standard Muse blueprint asset fields now allow up to 1,250 characters, rather than 300. New deterministic fallback asset briefs, asset-pack variations and neural menu briefs are category/world-aware compact templates. Previously bound assets and existing advanced/agent cached prompts are not silently rewritten. The original advanced demo still has its fixed role schema; the generic Agent Studio allocates arbitrary supported categories.

The long technical dossier is not sent wholesale to FLUX. The current image runner retains its existing 1,400-character compatibility cap and framing suffix. New compact briefs are limited to 1,250 characters. These are repository-level character limits, not claims about a particular tokenizer's maximum sequence length. TRELLIS reconstructs the resulting image; longer Muse instructions do not themselves add a new rig, segmentation, physics or deformation backend.

## Inspecting exact prompt decisions

Where a Muse audit path is available, a neighboring file ending in .prompt.json stores the exact compiled system text, prompt version, stage, selected categories/subtypes, included sections, lengths and hashes. Every attempt also records prompt metadata and the existing validation outcome. By default raw user/log context is not duplicated in the prompt sidecar. Set TRELLIS_SAVE_PROMPT_INPUT=1 in a trusted node environment only when you intentionally want the exact input packet saved locally. Do not include credentials in prompts or publish private production receipts.

Agent Studio specialist dossiers live at agent/specialists/ and agent/assets/ASSET_ID/specialists/. The material dossier contains both long specifications and actual compact conditioning text. For asset packs the compiled conditioning text is exported beside each PNG/GLB as asset-NN.prompt.txt.

## Usage

Update the local repository, choose G, describe the desired assets, set an approved visual-part budget and choose Deep for the full specialist pipeline. Existing A, V, M and C workflows use the dynamic shared Muse compiler without changing their reviewed worker permissions. New world generation (4) accepts longer briefs. Existing checkpointed artifacts remain valid.

A CPU-only regression fixture is available:

    python3 tests/test_prompt_compiler.py

The additional calls increase planning cost. Use Fast for short/simple jobs and Studio/Deep for complex component designs. Live model inference and visual/runtime acceptance still require the configured node. The historical research notebook is unchanged.


## World Prompt Studio (v2.1)

Studio and Deep now prepare a separate production dossier for every selected ordinary world entity and planned 3D interface role, before releasing Muse and running FLUX/TRELLIS. The validated world plan, entity ID, controller, dimensions, capabilities and game brief are supplied to the relevant category-aware stage. A dossier can contain an 8,000-character production specification, component and interaction requirements, acceptance checks and deferred features, as well as a compact conditioning prompt (up to 1,250 characters). Explicitly supplied reference images bypass redundant image-prompt planning. The launcher uses the pinned Hayabusa image only for demo mode, not custom worlds.

Dossiers are saved under `prompt-dossiers/<identity>/`; actual reference inputs and effective FLUX prompts are recorded under `prompt-dossiers/inputs/`. Ordinary world references and per-entity TRELLIS generation receipts are retained under `prompt-dossiers/references/`. Planning remains separate from implemented rigs and runtime acceptance. Repeated identical dossier requests can reuse validated checkpoints; no blanket claim of resumable world inference is made.

Preview the prompt compiler locally without a GPU:

```bash
python3 forge/prompt_compiler.py --list-stages
python3 forge/prompt_compiler.py --preview-stage world_entity_visual_player_asset --category animal --subject "adult orca" --game-brief "Underwater exploration" --profile deep
```

The preview is illustrative unless the actual stage policy and schema are supplied through `--policy-file` and `--schema-file`. Actual requests retain their exact compiled system prompt and schema in prompt audit sidecars. When constrained JSON decoding is unavailable, the reviewed schema is included in the textual fallback request and still validated locally.


## Advanced environment role dossiers (v2.2)

New Advanced Neural Demo jobs using Studio or Deep planning produce an independent dossier for each of the fixed ten mesh roles and two diffuse surfaces. Each dossier can contain up to 8,000 characters of production design plus fitting interfaces, acceptance tests, deferred requirements and a compact image brief. The compiler reserves space for the unchanged role requirement before FLUX conditioning. Source art direction, original world brief, neighboring role contracts and the selected generation settings are shared across the pack. Surface planning is explicitly separate from mesh planning.

The existing fixed-role advanced runtime remains unchanged. This is not an arbitrary-world environment generator or new semantic mesh segmentation backend. Existing finalized `advanced/plan.json` and accepted legacy asset-planning audits take precedence and are reused; no existing neural generation keys are changed. New per-role plans are stored in `advanced/role-dossiers/` with immutable input identities. If interrupted, use the same Muse profile. Fast retains the single-pack planning stage.

`advanced/reference-inputs/` records per-role requested prompts, reference image hashes and seeds. For new generation it also records the effective FLUX input; for older caches it explicitly labels the prompt as reconstructed from the verified key and does not invent a historical effective-prompt record. The advanced environment receipt includes the new dossier and input receipt hashes. CPU fixtures cover role routing, interruption recovery, inventory limits and unchanged cache prompt composition.

The read-only Production Control Board (P) now displays separate planning gates for each role in a new advanced dossier pack. An accepted dossier does not increment mesh-generation or runtime-animation gates; those still require their own evidence. For historical plans with no per-role dossiers, the existing pack-level planning gate remains unchanged.


## PromptForge v3.1 — bounded independent prompt review

New Studio and Deep nested tasks now run an independent Muse prompt-quality
review before the final production worker. The critic sees the original
request and schema, the full generated tree, every authored layer and the
integration instructions. It returns typed blocking or advisory findings,
each with a concrete repair target and revision objective. These are model
judgments about prompt quality, not runtime measurements.

If no blocking issue exists, one extra review call is sufficient. Otherwise,
Studio may revise one existing leaf and Deep may revise up to two. If more distinct leaves need repair than the profile allows, the request stops rather than pretending every blocker was fixed. The
original hierarchy and parent instructions remain unchanged, so previously
authored descendants cannot become stale. The integration editor then
reconciles the entire revised program and an independent final review checks
it again. A structural blocker or remaining blocking finding stops the
downstream request with a clear error. Advisory findings do not trigger
unbounded retries. All normal schema, identifier, duplication and byte
limits still apply. The final asset worker has no new permissions.

The existing nested audit directory stores review-layout.json,
review-00.json, optional repair-<id>.json and composition-revised.json,
and optional review-01.json. The tree.json metadata includes the review
version, counts, revised IDs, final review hash and additional logical
calls. An unresolved review does not publish tree.json; inspect the
blocking findings and revise/split the input or choose Fast for a simpler
production workflow. Completed legacy trees remain unchanged and new
reviewed tasks resume their existing checkpoints. Fast is unchanged.
The feature adds 1 to 5 logical model calls per new task (individual
request retries remain bounded by the existing runtime). It does not prove
mesh, rig, animation, or game acceptance. Offline tests simulate Muse;
live GPU validation is required.


## PromptMesh v3.2 — expanded specialist and micro-agent trees

For new Studio/Deep tasks the prompt architect receives adaptive capacity
rather than the previous six/nine-layer ceiling. Studio has a configured
ceiling of 16 layers and default depth 5; Deep has a configured ceiling of
40 layers and default depth 7. The effective cap is lower when the full
input, schema, output reservation, images and authored text consume the
available context. For example a 36,500-byte tree budget permits 13 layers;
an 85,000-byte tree budget permits 34 layers. The model chooses the actual
hierarchy within the supplied bounds (normally at least 8/12 when feasible).
After architecture selection, the actual count determines the per-node detail allocation, so choosing fewer agents allows longer instructions. Nothing is silently cut from the final tree. The conservative compiler
still rejects requests that cannot fit. Existing legacy checkpoints are
reused, including interrupted trees.

A non-root leaf is an independent micro-agent: its own Muse call and
checkpoint, narrow technical role, original bracket sections, parent and
ancestor guidance, measurable handoff, and final composition. The rendered
tree includes [agent_kind] to distinguish micro-agents from specialist
branches. They are sequential roles on the same local Muse process, not
extra loaded models or independent execution permissions. The critic may
request up to two leaf repairs in Studio or four in Deep for new meshes,
with one final review; structural or excessive blockers stop the job.

Each expanded task writes a live progress.json beside its existing
checkpoints. The ledger derives node and branch percentages from validated
authoring receipts and whole-tree review (not subjective AI estimates).
Before a plan exists the denominator is unknown. In reviewed jobs an
authored node is 50%, and global review without blockers credits the
second gate. The complete task also requires a plan, composition and
publication. Repairs can reduce displayed progress. Runtime acceptance
is separate. Resume revalidates saved checkpoints and restores progress
without issuing new model calls for accepted work.

Use Production Control (P), scope prompts, and YES to watch the tree,
including per-node bars, aggregate branch completion, active step and
micro-agent counts. Production modules also display a red/amber/green
gradient; explicit failed, blocked and running states have distinct
colors. Plain output remains available with NO_COLOR or TRELLIS_COLOR=never
when running the Python tools directly.

In the TUI, Settings (6), then 7 sets the layer ceiling and 8 sets the depth. The launcher also accepts --prompt-layers and --prompt-depth; both are validated again on the GPU node. For direct GPU-node invocation, TRELLIS_PROMPT_MAX_LAYERS accepts auto or
3..40 (subject to the active profile and context); TRELLIS_PROMPT_MAX_DEPTH
accepts auto or 2..8. These are ceilings, not a promise to fit every task.
A change in bounds changes the new task identity. Keep settings constant
when resuming an expanded job. Fast remains unchanged. Additional calls
increase planning time; micro-agents are not parallel GPU jobs.


## PromptMesh v3.3 — agent-authored completion colorizer and feedback surfaces

New Studio/Deep trees allocate context for a dedicated colorizer architect.
Muse authors an actual gradient (3–6 strictly increasing integer stops,
including 0 and 100), original range labels, rationale, action, role,
objective and a task-specific feedback prompt. The range limiter is immutable: percentages come from passed
applicable gates, 0..100; unknown denominators remain unknown. Completion
green and explicit failure/blocking colors are reserved. Invalid gradients
or feedback targets fail schema/semantic validation; no model supplies a
completion percentage.

Every subsequent specialist receives its actual node, parent and branch completion,
color, range limiter, palette, and latest advisory feedback in its input.
The colorizer feedback micro-agent executes after half of the layers, after
authoring, after the independent critic, and after a revised review when
needed. It sees the actual handoffs and review findings. Its advice reaches
later specialists, the editor, critic, repair authors and final worker.
The generated bracket tree now includes [completion_colorizer],
[colorrangelimitor], [completion_gradient], [gradient_stop], [color],
[completion], [branch_color] and [colorizer_feedback]. These fields are
structured subordinate data, not executable tags or new output fields.
The final packet records coverage before publication; the live ledger
reaches 100 only after publication. Colorizer milestones are tracked
separately in progress.json; they do not inflate production gate counts.

P / prompts displays the authored palette and latest focus feedback.
Studio/Deep production-supervisor cycles also generate a separate workflow
palette and gate-specific feedback from the actual production board. The
supervisor receives this and bounded prior prompt feedback; it can still
dispatch only reviewed existing workers. A production-colorizer.json receipt
is bound to a hash of current production gates. If the evidence changes,
the board ignores the stale palette. Fast is unchanged.

The feature reserves 10,500 conservative bytes for the extra bracket
surfaces and feedback. If the task cannot fit that reserve it logs a
fallback to the uncolored expanded workflow. Existing v3.2 checkpoints
remain reusable; new colored checkpoints are independently keyed and
resume with the same settings. Normal new trees use four extra logical
Muse calls, or five with a revised review. No additional model is loaded.
Offline tests use fixtures; live GPU inference and terminal colors
require validation.

Review findings propagate evidence-backed attention states to targeted nodes and ancestor branches. A child marked failed, blocked, running or awaiting review can override its branch gradient; numeric completion remains unchanged. The final feedback is rendered as individual bracketed target, reason and advice sections rather than an opaque JSON array.


## PromptForge v4 — structured intent protocol + PennyLane RGB entropy conditioning

Every Muse request is now compiled into the same explicit RoadScanner-style
contract. The final system packet contains [action], [intent], [role], [task],
[rules], [specialist_method], [quantum_state], [entropy_augmentation],
[validation_protocol], [handoff_protocol], [output_contract] and [execute].
The full active JSON schema is also placed in the user packet. Existing
stage-specific policies are retained inside [rules] rather than floating as
unstructured prose, so old capability constraints remain authoritative while
the actual model-facing prompt is substantially clearer.

Studio and Deep GPU workflows enable a separate quantum_state_generator before
a top-level Muse request. That agent receives the original user game/model
request and authors a typed three-wire RGB circuit specification only. Red
represents geometry/construction, green motion/interaction, and blue
presentation/material/world readability. The agent chooses 2–6 layers,
bounded RX/RY/RZ rotations, a whitelisted entangler topology, channel weights,
an entropy target and a phase-probe delta. It never writes executable Python.
Trusted quantum_entropy.py compiles that specification into PennyLane
default.qubit, measures qml.probs, computes Shannon entropy, RGB marginals and
a counterfactual Jensen-Shannon divergence, and emits a signed {quantum_state}
conditioning packet. The exact circuit specification and a trusted rendered
PennyLane script are saved beside the planning audit when an audit path exists.

The same quantum state is propagated into all nested architect, specialist,
micro-agent, colorizer, editor, critic and repair calls belonging to that root
request. The prompt protocol explicitly states that this signal is a diversity
prior, not factual evidence. Creative stages receive a small bounded sampling
uplift based on normalized Shannon entropy and phase stability. QA/review/
acceptance stages use a precision governor instead. Retried completions reduce
the uplift. Trusted runtime code keeps temperature <=0.34 and never permits the
model to set its own sampling controls.

Additional v4 mechanisms:
1. RGB semantic multiplexing — channel weights tell downstream agents whether
   this generation emphasizes geometry, motion or presentation.
2. Counterfactual phase probe — a small phase perturbation produces a second
   probability distribution; Jensen-Shannon divergence measures conditioning
   fragility and reduces augmentation when unstable.
3. Entropy governor — stage-aware sampling uses Shannon entropy for bounded
   exploration while keeping validation agents conservative.
4. Quantum provenance/replay — prompt hash, circuit hash, PennyLane version,
   entropy, basis probabilities, circuit seed and quantum_state_sig make the
   augmentation auditable and reproducible.
5. Six-phase coherence validation — intent lock, dependency/interface pass,
   evidence separation, entropy/coherence pass, counterfactual check and final
   schema gate are present in every Studio/Deep prompt.

The project remains on Python 3.10, so the GPU setup pins PennyLane 0.42.3.
Newer current PennyLane releases require newer Python versions; the circuit
uses long-established default.qubit/QNode/probability operations available in
the compatible line. Quantum conditioning is enabled automatically by the
remote launcher for Studio and Deep and is disabled for Fast. Set
TRELLIS_QUANTUM_PROMPTS=0 to disable it explicitly in a direct node session.

The audit-only rendered PennyLane script now mirrors every trusted rotation, phase-probe term and whitelisted entangler from the accepted circuit specification, so the receipt can be replayed or inspected directly. Cached quantum receipts are revalidated against both the original-request digest and circuit-spec digest before reuse.

Quantum-state JSON is delimiter-escaped before it enters the bracket protocol. Cached receipts are replayed on default.qubit and must reproduce exactly on the pinned PennyLane runtime before reuse, so a locally modified receipt cannot silently steer later agents.


### PromptForge v4.1 — exact model-authored PennyLane execution

This revision supersedes the earlier typed-circuit compilation path. The
quantum_state_generator now returns the ACTUAL Python/PennyLane source for each
generation. A request/run signature supplies deterministic angle anchors, and
the validator requires at least two of those anchors to appear in real gate
expressions so changing the generation identity changes executable circuit
content rather than metadata alone.

Accepted source is not rewritten. It is AST-validated against a narrow program
shape, saved beside the audit, and executed verbatim on a separate Python 3.11
environment pinned to PennyLane 0.45.1 / default.qubit. Every invocation
re-executes the accepted model-written source; within one run the accepted
program may be checkpoint-reused for deterministic resume. A new run ID creates
a new circuit identity.

The source sandbox permits only bounded analytic RGB circuits: one device, one
circuit(phase) QNode, 3–6 wires, 6–72 whitelisted gates, explicit entanglement,
all RGB wires participating, no shots, one base evaluation, one counterfactual
phase evaluation, and one JSON print. Files, network, environment access,
subprocesses, dynamic imports, reflection, loops, branching, arbitrary plugins,
hardware/cloud devices and training/optimization are rejected before execution.

The common prompt protocol now gives every Muse stage the same clear long-form
surface: [action], [task], [intent], [role], [rules], [inputs], [stage_policy],
[quantum_state], [entropy_augmentation], [validation_protocol],
[coherence_protocol], [handoff_protocol], [output_contract] and [execute].
Only a stage whose active schema explicitly requests source code may return it.
Quantum conditioning remains subordinate to evidence and schema truth.
