# Muse Agent Studio (experimental)

The G workflow generalizes asset generation beyond the fixed Hayabusa demo.
It creates an independent editable Godot asset laboratory, not a replacement
for a running game world. Existing model weights and original projects are
preserved. Use only after previous GPU jobs have completed.

## Workflow
1. Select SSH target in the local TUI. Choose G and describe the desired
   objects and game interactions. Choose an initial unique visual-part budget
   of 1–18; Muse chooses names, object count, priorities and how to split the
   visual budget. Approve the GPU work and perception encoder download.
2. A production-director pass uses the category catalog (vehicles, people,
   animals, vegetation, roads, buildings, furniture, lighting, signs,
   aircraft, watercraft, machinery, electronics, balloons, fabric,
   containers, tools, food, toys, terrain and other).
3. A per-object technical-artist pass produces typed component graphs:
   normalized dimensions, unique mesh/material prompts, parent-local pivot
   compilation, repeated mesh instances, independent motion drivers,
   real light emitters, intended interactions and acceptance conditions.
4. Existing pinned FLUX and TRELLIS workers produce visuals with receipts.
   Content-addressed checkpoints include the source-model lock identities,
   generation settings and prompt. Corrupt cached artifacts fail closed.
5. Reviewed Godot templates assemble the parts, collision envelope,
   motion controls and lights. Three real viewport frames exercise the
   same runtime used by the manual lab. Separate rigid wheel/steering
   transforms and changing light states are checked numerically.
6. Muse receives actual screenshot pixels only after a visual-input
   probe passes. It may propose regenerating one visual part, adjusting a
   component, changing presentation, accepting the declared prototype,
   or stopping for review. Repairs are finite: at most two across the
   whole job, including at most two extra generation attempts. Counters
   persist before work, including failed generation calls.
7. A ZIP, source plans, preview PNGs, model receipts and review history are
   exported and hash-verified. An unresolved asset is labeled needs_review
   or reference_only; the launcher returns a nonzero code for incomplete
   acceptance instead of claiming a finished game.

## Planning profiles
| Profile | Context | Reasoning cap | Completion ceiling |
|---|---:|---:|---:|
| fast | 32768 | 2048 | 16000 |
| studio | 65536 | 8192 | 32768 |
| deep | 131072 | 24576 | 49152 |

Deep is the default for agent planning. Per-request limits are adjusted for
context occupancy. These are configured ceilings, not guaranteed token counts.
Vision review uses the Studio profile and the official SHA-256-pinned
Muse perception encoder. DFlash is retained for text-only planning but
disabled for vision until that combination is qualified on the actual node.
Model card: https://huggingface.co/meta-models/Muse-Glimmer-30B-GGUF

## Run
Use the local TUI (bash start.sh), or:

    bash scripts/run-everything.sh --ssh USER@HOST --mode agent \
      --prompt 'Build an articulated sport motorcycle with independently rolling wheels, front steering, handlebar and fork, headlight and brake light, plus an interactive streetlamp and storefront door.' \
      --quality ultra --assets 8 --muse-profile deep --frames 90 --skip-setup

The job directory is derived from the exact brief, quality, budget, profile and
frame count. Repeat those values to resume. Accepted plans and completed
visual parts are reused. The persistent repair and generation budgets are
not reset on restart. Do not delete checkpoints to bypass those limits.
If a hash check, model/runtime startup or generation fails, the job stops
with retained diagnostics. An unaccepted final review requires operator
inspection, not an infinite retry.

Open the exported worlds/agent-.../godot/project.godot in Godot.
W supplies simulated roll input, S brakes, A/D steer, E toggles hinge/slide
drivers, L toggles headlights, Tab selects the next object.
In this lab the vehicle remains in place; wheel motion is driven by
simulated distance input rather than actual vehicle travel.

## What is real and what is not
Neural visual parts come from the existing inference pipeline. The assembly
graph, emitters, collision proxies, motion drivers and Godot scripts are
compiler-authored engine infrastructure, not neural geometry. Repeated
objects share a visual. Roads may use generated diffuse textures over an
authored substrate. Wheels have distinct pivots and a separate steering
parent. Light state is driven by actual Light3D nodes. The compiler cannot
prove visual quality solely from hashes, joint motion or Muse's opinion.

Humans/animals requiring skeletons, weighted skinning, IK, muscle deformation,
facial animation, fluid motion or cloth are classified with explicit missing
capabilities. A reference mesh does not become a rigged animal or person.
The current first agent stage does not autonomously execute arbitrary
source code, integrate its assets into every gameplay system, repair any
engine bug, or evaluate an entire moving game video. It evaluates three
rendered samples of each asset in the lab. It does not have unrestricted
shell, network or root-level actions. Existing compatibility rendering may
still be software-rendered. Live GPU, image input, new Godot scripts and
visual fidelity must be validated before calling this production-ready.

## Tests
The offline fixtures exercise hierarchy cycles, visual budget, distinct
chassis/wheel contracts, bounded repairs and persisted spending counters.
Run python3 tests/test_agent_studio.py. The real agent additionally runs
Godot parser/import checks before neural generation and real frame gates
during production. Those checks require the configured remote runtime.


## Reusable component scenes

The compiler exports each assembled, previewable object in `godot/scenes/agent/<id>.tscn` with its validated graph JSON. The lab instantiates these exact PackedScenes, so its preview checks exercise the exported assembly. Move the scene, its graph, referenced neural assets and required scripts together into another Godot project. The exported rig exposes `advance(delta, elapsed, distance, steer, throttle, brake, opened, headlights)` for a reviewed game controller. It does not create full driving physics or humanoid skinning automatically.


## Visual world refinement (V)

After the A workflow has finished neural generation, V creates an independent `-qa` copy of that advanced world. It verifies existing meshes and menus, qualifies the pinned vision encoder, and reviews three actual gameplay frames plus a separately captured articulated motorcycle frame and wheel/steering receipts. It may select a reviewed lighting or camera preset and re-render, at most two changes across three rounds. It never regenerates the neural meshes or changes the source world. A later failed render falls back to the last technically valid capture. Review decisions and sample hashes are retained in `qa/`. Unresolved defects return a nonzero status rather than being presented as success. Raw per-role inference checkpoints remain in the original advanced world, rather than being duplicated in the QA copy.

Use V in the TUI with the completed advanced slug, or `bash scripts/run-everything.sh --ssh USER@HOST --mode review --prompt neon-burnout-midnight-times-square-adv-ultra --frames 90 --skip-setup`. Vision review uses Studio regardless of the selected text profile. This loop changes presentation only; arbitrary script repair, collision fixes, neural geometry repair within a city, and full video understanding are not implemented by V.


## Dynamic prompt compiler and five specialist agents

Studio/Deep profiles now run five additional checkpointed planning stages for new graphs: project requirements, assembly decomposition, motion and interaction design, material/ref conditioning, and acceptance planning. See [Dynamic prompt architecture](DYNAMIC_PROMPTS.md). Existing completed graphs and generated assets are reused; Fast keeps the expanded shared prompt compiler without extra specialist dossier passes.
