# Dynamic prompt architecture — Forge Prompt v2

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
| Material and conditioning director | Per asset, batches up to four visuals | Long per-visual production specifications (up to 6,500 characters), compact FLUX briefs, review focus; replaces only graph visual prompts, preserving IDs, kinds and hierarchy |
| Acceptance architect | Per asset | Planned checks, required evidence and availability (lab/manual/future backend); feeds the existing visual QA reviewer |

Each dossier is schema-validated, tied to an input identity, saved separately and reused when the same job resumes. Existing final graphs are not rewritten. Fast uses the expanded shared compiler but skips these extra dossier passes. This is a multi-agent planning pipeline using the same local Muse model, not five separately loaded language models.

## Long planning versus compact generation

All 16 existing Muse policy stages are routed through the compiler and five new stage families are registered. The compiler adds meaningful category, task and QA sections within the active context allowance. A complex Deep task receives more detail than a tiny qualification probe or a context-constrained Fast request. There is no fixed fivefold padding or token-count guarantee. Input and the reviewed contract are preserved; optional elaboration is reduced when necessary, and oversized packets fail closed.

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
