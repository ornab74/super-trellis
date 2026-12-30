# Creation Lab: 40 concrete engineering directions

This is an ambitious development catalogue for a small-team 3D/game pipeline.
It is not a claim that these ideas are unprecedented, that all 40 are
implemented, or that a benchmark makes the system production-ready. The
immediate design constraint is a 16 GB NVIDIA T4 with hosted Astra planning
and hosted GPT Image reference generation. CPU work, reusable artifacts and
bounded jobs are preferable to keeping more models resident on that GPU.

## What exists in this build

The code now connects four useful loops:

1. **Create:** hosted asset brief and reference → staged 512 TRELLIS inference
   → mesh. The new stage loader has CPU lifecycle/equivalence tests; a real T4
   neural generation/export peak remains unmeasured.
2. **Animate:** original procedural character or a supplied upright humanoid
   → real armature/weights → synthetic clip or mapped BVH → animated GLB.
3. **Evaluate:** 2,048 deterministic gait candidates → disclosed contact,
   reach, smoothness and speed metrics → a selected synthetic BVH → Blender
   retarget and silent video. These are candidate evaluations, not 2,048
   software revisions or human mocap recordings.
4. **Play:** animated GLB → Godot capsule controller, ground/obstacle collision,
   jumping, camera and animation playback → portable project ZIP.

Every idea below has a measurable acceptance condition. **Built** means its
specified core is implemented; the hardware-specific limitations still apply.
**Prototype** means a bounded implementation or usable foundation exists.
**Proposed** and **Research** are deliberately unimplemented directions.

## A. Memory, cost and reproducibility

### 01. A compiler that schedules 3D model residency — Built

**Problem:** CPU offloading can solve a GPU peak while keeping every inactive
network in host RAM. **Mechanism:** treat conditioning, sparse sampling,
shape/texture sampling and decoding as stages with explicit input/output
lifetimes; release one model before loading the next. The new
[`model_memory.py`](../forge/model_memory.py) implements this for the 512
path. **Measure:** per-stage resident parameter bytes, process RSS, GPU peak,
identical sampler/RNG behavior and successful export on an actual T4.
**Hardware:** one GPU; lower host residency costs extra checkpoint reads.

### 02. Quality that negotiates with the actual machine — Proposed

**Problem:** a fixed “low VRAM” preset cannot predict all geometry complexity.
**Mechanism:** profile each stage, reserve export headroom, and choose among
explicitly supported quality tiers before starting expensive work. Keep a
visible quality contract so a requested feature is never silently removed.
**Measure:** completed assets per GPU-hour and quality loss at equal budgets,
including export peaks. **Hardware:** target T4; empirical calibration is
required before making automatic admission decisions.

### 03. Paid-stage lineage with verified reuse — Built

**Problem:** notebook reruns can create duplicate bills or mix an old image
with a new prompt. **Mechanism:** hash public inputs and output artifacts,
retain distinct attempts, and reuse only matching completed stages. An
interrupted paid request needs explicit retry intent because the service may
already have charged it. See [`colab_jobs.py`](../forge/colab_jobs.py).
**Measure:** zero paid calls on an unchanged valid rerun; corruption or input
changes must be visible. **Hardware:** CPU and small persistent storage.

### 04. An image-to-memory forecaster — Research

**Problem:** two 512 reference images can produce very different sparse 3D
workloads. **Mechanism:** collect consented run telemetry and fit a calibrated
predictor using silhouette complexity, foreground area, stage token counts
and requested output. Report prediction intervals, not one optimistic number.
**Measure:** held-out peak-memory error and the rate of underprediction near
the card limit. **Hardware:** small CPU predictor after a substantial real
GPU measurement dataset exists.

### 05. Portable scene capsules — Prototype

**Problem:** an asset alone loses the decisions needed to recreate it.
**Mechanism:** package the mesh, motion, source hashes, public settings,
stage receipts and a runnable small scene together. Current Motion Studio
and game ZIPs provide the core; a shared versioned interchange schema is the
next step. **Measure:** reproduce the scene in a fresh runtime without hidden
paths or credentials. **Hardware:** CPU packaging; caches stay outside the
portable capsule.

## B. Rigging and deformation

### 06. A spatial map of rig uncertainty — Research

**Problem:** a successful rig export says nothing about whether elbows,
shoulders or clothing will deform well. **Mechanism:** attach confidence
values to landmark placement and skin weights; show uncertain regions in a
deformation preview and request focused corrections. **Measure:** confidence
must predict visible deformation failures on held-out meshes. **Hardware:**
start with CPU geometry heuristics; a learned estimator is optional future
work, not part of the current rig.

### 07. Guided rigging in a few deliberate clicks — Proposed

**Problem:** a bounding-box humanoid rig cannot infer every anatomy or pose.
**Mechanism:** let an artist mark hips, shoulders, elbows, knees and feet;
fit the canonical skeleton with symmetry and limb-length constraints before
computing weights. Current heuristic rigging supplies an initial guess.
**Measure:** time to an acceptable deformation on a diverse character set,
with expert corrections recorded. **Hardware:** CPU geometry and a small
interactive viewer; no additional local generative model.

### 08. A skeleton compatibility passport — Prototype

**Problem:** “BVH supported” hides missing bones, axis conventions and unit
differences. **Mechanism:** publish names, parent hierarchy, rest matrices,
units and mapping coverage as a machine-readable contract. Motion Studio
already validates/maps the input bones; expand this into a portable passport.
**Measure:** explain each unsupported mapping before rendering, then verify
known poses after conversion. **Hardware:** CPU metadata and matrix math.

### 09. A deformation stress test before export — Prototype

**Problem:** bad weights often appear only after an animator starts work.
**Mechanism:** the new [rig audit](RIG_AUDIT.md) checks original weight accessors,
then poses a character through bounded bends and twists in CPU Blender. It
measures rest-relative edge stretch and triangle-area collapse, identifies
affected vertices and renders a pose sheet. A rotated normal is not treated
as proof of an inverted triangle. **Measure:** a normalized wrong-joint skin
must be distinguished from an analytically rigid fixture; unsupported anatomy
must report limited coverage. Broader anatomy and volume tests remain future
work. **Hardware:** CPU Blender; report-only by default.

### 10. A bone-space debugger that explains retarget errors — Prototype

**Problem:** a plausible-looking first frame can conceal a wrong rest-basis
conversion. **Mechanism:** compare mapped joint trajectories, overlay source
and destination skeletons, and separate scale, root offset and angular error.
The current retarget validation establishes a starting point. **Measure:**
identity-rig retargeting must match known trajectories within numerical
tolerance; changed proportions must be reported separately. **Hardware:** CPU.

## C. Motion synthesis and editing

### 11. A searchable laboratory for synthetic mocap — Built

**Problem:** a single hand-tuned sine gait has no evidence that it is better
than alternatives. **Mechanism:** author a constrained walking family with
two-link IK and smooth foot trajectories; evaluate thousands of candidates,
then export the best BVH and all scores. See
[`motion_search.py`](../forge/motion_search.py). **Measure:** reach residual,
stance sliding, contact height, joint limits, speed error and smoothness.
**Hardware:** CPU only. It generates synthetic motion, not recorded mocap.

### 12. Contact-first retarget repair — Prototype

**Problem:** retargeting onto different proportions reintroduces foot sliding.
**Mechanism:** [contact repair](CONTACT_REPAIR.md) now freezes inferred stance
intervals from the unedited destination and uses bounded pelvis/two-link leg
corrections. It preserves the source and reports omitted contacts, clamp events,
unreachable targets and residuals. **Measure:** the same destination stance
frames before/after, including an actual changed-proportion Blender fixture;
transition displacement and all-frame speed remain separate tradeoffs. Semantic
contact inference, stairs and dynamic balance remain future work.
**Hardware:** CPU kinematics and Blender pose evaluation.

### 13. Motion editing through explicit intent constraints — Proposed

**Problem:** “walk more confidently” is difficult to test or reproduce.
**Mechanism:** Astra converts an instruction into a reviewable set of bounded
controls—cadence, stride, posture, hand target and contact constraints—then a
deterministic solver edits the clip. Keep the original and edited clip side by
side. **Measure:** constraint satisfaction plus user preference, tracked
separately. **Hardware:** hosted planning and CPU animation editing.

### 14. A transition compiler for action libraries — Research

**Problem:** good individual walk, stop and turn clips can still snap when
combined. **Mechanism:** find compatible contact phases and optimize short
transition windows under velocity, joint and balance constraints; cache the
approved transitions as a graph. **Measure:** seam velocity/acceleration,
contact continuity and controller responsiveness. **Hardware:** CPU for small
libraries; a learned transition model would need its own evaluation plan.

The [four-action library](ANIMATION_LIBRARY.md) and actual Godot state graph
now provide a measured foundation: whole-cycle clips, loop endpoint and
sampled-velocity checks, state selection and bounded crossfades. They do not
yet optimize contact phases or balance across action changes; this compiler
remains a research direction.

### 15. Motion regressions with visible failure frames — Prototype

**Problem:** animation bugs can pass file-format and syntax tests.
**Mechanism:** keep canonical clips, mapped poses and numerical contact tests;
add a small rendered contact sheet only when a motion-affecting change occurs.
Existing IK/BVH tests, the rendered rig stress sheet, altered-proportion
contact evidence and actual Godot state/bone checks now provide that first layer.
**Measure:** intentionally introduced axis, unit and root-offset mistakes are
detected. **Hardware:** fast CPU math plus a bounded render job.

## D. Physics and embodied interaction

### 16. Colliders derived from what an asset does — Proposed

**Problem:** one convex hull is poor for both character locomotion and precise
hand interactions. **Mechanism:** generate separate locomotion, interaction
and damage proxies from semantic parts and motion envelopes, with a visible
budget for each. **Measure:** collision accuracy and frame cost on explicit
interaction tasks. **Hardware:** CPU geometry; current game starter has only
a capsule proxy and simple static obstacles.

### 17. Active ragdoll recovery into authored motion — Research

**Problem:** a character hit by an object often snaps between animation and
physics. **Mechanism:** use joint drives and a recovery-state graph to blend
from a disturbed physical pose into a compatible get-up clip. **Measure:**
recovery rate under a stated perturbation distribution, joint torque limits
and animation continuity. **Hardware:** first implement a small CPU physics
testbed; the current Bullet prop demo is not an active ragdoll.

### 18. Physics evidence receipts — Prototype

**Problem:** a video of falling props does not show whether physics actually
ran or keyframes merely mimicked it. **Mechanism:** save initial conditions,
solver settings, sampled body transforms and the simulated displacement
alongside the render. Motion Studio already runs and records a bounded Bullet
prop scene. **Measure:** repeatability within declared solver tolerances and
successful collision/settling checks. **Hardware:** CPU rigid-body simulation.

### 19. Material behavior fitted from a small physical test — Research

**Problem:** visual material generation does not determine friction, bounce
or density. **Mechanism:** fit a simple physical parameter range from a user
supplied drop/slide recording, retaining uncertainty and scale assumptions.
Attach the result to the asset separately from its PBR material. **Measure:**
predict a second held-out experiment. **Hardware:** CPU fitting plus a video
measurement pipeline that remains to be implemented.

### 20. A reproducible interaction stress arena — Proposed

**Problem:** one successful scene hides collisions that fail at another speed
or angle. **Mechanism:** systematically vary object mass, approach speed,
surface angle and timestep, and retain the smallest failing case. **Measure:**
tunnelling, penetration, unstable energy and completion rates over the stated
parameter range. **Hardware:** headless CPU physics; bounded cases prevent
an indefinite unattended simulation workload.

## E. Cinematics and video engineering

### 21. Gameplay events compiled into editable shots — Proposed

**Problem:** a fixed showcase camera misses the interesting action.
**Mechanism:** turn a timeline of game events into an editable shot list with
targets, safe framing, cut points and duration. Render the same source scene,
so video and gameplay share asset identity. **Measure:** subject visibility,
camera collision and human shot-selection preference. **Hardware:** hosted
planning if desired; CPU Blender or the game engine renders the frames.

### 22. Asset identity locked across cinematics — Prototype

**Problem:** independent image/video generations can change a character or
prop between shots. **Mechanism:** reuse the same mesh, rig, material and
motion hashes across camera changes. The current GLB/Blend/video package
provides this core; multi-shot authoring is still future work. **Measure:** all
shots resolve to the same declared asset revision. **Hardware:** ordinary 3D
rendering, with no local video diffusion model required.

### 23. Camera repair driven by occlusion evidence — Proposed

**Problem:** a technically valid shot can hide a face, hand or interaction.
**Mechanism:** sample a bounded set of camera positions, test visibility of
declared subject landmarks and choose a smooth collision-free path. Show the
coverage score and rejected views. **Measure:** landmark visibility over time,
motion smoothness and scene-boundary compliance. **Hardware:** low-resolution
CPU render/raycast probes before the final render.

### 24. A render budget that follows motion importance — Proposed

**Problem:** rendering every frame at the maximum quality wastes time during
iteration. **Mechanism:** allocate preview samples and resolution by shot
importance, image noise and motion, then rerender selected sections at a fixed
final quality. **Measure:** preview latency at equal inspection accuracy and
final consistency. **Hardware:** CPU-first previews; optional GPU rendering
only after TRELLIS workers have released their memory.

### 25. A video that retains editable scene evidence — Proposed

**Problem:** a flat MP4 is difficult to debug or revise.
**Mechanism:** optionally export depth, object IDs, normals, camera matrices
and event timestamps alongside the video and source scene. Use these passes
to isolate lighting, motion and composition defects. **Measure:** reconstruct
the intended composite and locate a deliberate defect from the package alone.
**Hardware:** extra render passes and storage; disabled in the small T4 preset.

## F. Playable systems and world engineering

### 26. Prompt-to-mechanic contracts — Prototype

**Problem:** “make a game” can produce a scene without a playable rule.
**Mechanism:** express the smallest requested mechanic as inputs, observable
state transitions and a bounded success condition. The new game starter
implements movement, jumping and collision checks; a general mechanic
compiler remains to be built. **Measure:** an actual engine run satisfies the
contract. **Hardware:** CPU headless checks and ordinary local game rendering.

### 27. NPC policies built from validated motion skills — Research

**Problem:** free-form AI decisions can request actions that a rig or world
cannot execute. **Mechanism:** expose only verified motion/interaction skills
with explicit preconditions; plan over that skill graph and fall back when
conditions fail. **Measure:** completion, invalid-action and recovery rates in
held-out scenes. **Hardware:** hosted reasoning or a lightweight local policy;
motion execution remains deterministic and bounded.

### 28. Semantic interaction sockets — Proposed

**Problem:** a generated chair, tool or door has geometry but no interaction
contract. **Mechanism:** annotate seat planes, handles, hinge axes and grasp
targets with uncertainty; align animation targets to these sockets. **Measure:**
sitting, reaching and opening tests across multiple asset variants. **Hardware:**
CPU geometry with optional hosted visual proposals, followed by user review.

### 29. Animation quality that scales with gameplay importance — Proposed

**Problem:** skeletal updates for distant NPCs can consume a game frame budget.
**Mechanism:** vary animation update rate, bone detail and contact solving by
distance, visibility and interaction relevance, preserving exact state when
a character becomes important. **Measure:** frame time versus transition
artifacts in a crowded scene. **Hardware:** game-engine runtime; independent
of the neural asset-generation VRAM limit.

### 30. Reversible world edits with dependent rebuilds — Proposed

**Problem:** moving a building can invalidate navigation, cameras and quests.
**Mechanism:** represent an edit as a reversible operation with explicit
dependents; rebuild only affected navigation/collision/shot data and retain
the previous working revision. **Measure:** correctness and rebuild time after
controlled edits. **Hardware:** CPU world tooling; current per-job preservation
is a foundation, not a complete world dependency graph.

## G. Motion capture and multimodal creation

### 31. A video-to-BVH intake with visible uncertainty — Research

**Problem:** a monocular recording hides depth, contact and occluded limbs.
**Mechanism:** estimate landmarks, solve a temporally consistent skeleton,
infer contact candidates and expose uncertain frames for correction before
exporting BVH. **Measure:** joint/foot error on consented ground-truth clips and
failure reporting for occlusion. **Hardware:** a separate pose model or hosted
service would need evaluation. This build imports BVH; it does not recover
human mocap from video.

### 32. Multi-view temporal identity for captured performances — Research

**Problem:** frame-by-frame reconstruction can swap limbs or people.
**Mechanism:** jointly track identity, camera calibration and anatomical
constraints across synchronized views; retain rejected observations rather
than filling them with confident guesses. **Measure:** identity switches,
reprojection error and recovery after occlusion. **Hardware:** CPU/GPU research
pipeline with licensed, consented capture data; outside the current T4 promise.

### 33. Phone and controller sensors aligned to a rig — Proposed

**Problem:** inexpensive IMUs provide useful orientation but drifting position.
**Mechanism:** calibrate sensor frames against a short known pose sequence,
combine orientations with foot/contact constraints and retain drift diagnostics.
**Measure:** orientation error and positional drift over a defined session.
**Hardware:** CPU filtering plus user-supplied sensor streams; no always-on
recording or personal data collection is implied.

### 34. Motion retrieval by constraints instead of tags — Proposed

**Problem:** “walk” is too broad when a game needs a left-foot lead, a specific
speed and a free hand. **Mechanism:** index clips by contact sequences, root
velocity, occupied hands, heading change and rig compatibility. **Measure:**
retrieval success on explicit animation tasks and the reduction in manual
cleanup. **Hardware:** CPU metadata search; only authorized motion libraries.

### 35. A gesture composer with object-aware hand targets — Research

**Problem:** generic gestures pass through nearby objects or miss their target.
**Mechanism:** combine a gesture phrase with reachable hand goals, gaze and
contact constraints, then solve the upper body while preserving locomotion.
**Measure:** endpoint accuracy, collision avoidance and naturalness ratings
evaluated separately. **Hardware:** CPU constraint solver first; expressive
learned synthesis would be an independent future component.

## H. Evidence, iteration and collaboration

### 36. An artifact provenance ledger — Built core

**Problem:** a polished preview can be mistaken for a neural output or a
captured performance. **Mechanism:** label source type, input hashes, model
settings, seeds, stage times and validation scope next to every output. Current
image, search, motion and game receipts implement the core. **Measure:** an
independent reviewer can distinguish procedural fixtures, synthetic motion,
user files and measured execution without reading hidden logs. **Hardware:** CPU.

### 37. A reproducible failure capsule — Prototype

**Problem:** a Colab disconnect or out-of-memory report lacks enough context
to reproduce. **Mechanism:** package public settings, stage status, bounded
redacted logs and hardware readings without credentials or weights. Current
job manifests and log handling supply a foundation. The new
[resource monitor](RESOURCE_MONITOR.md) preserves a bounded host/device timeline,
summary and failed-command status, with explicit unavailable GPU readings.
**Measure:** reproduce a
known failure from the capsule and verify secrets are absent. **Hardware:**
CPU packaging and small persistent storage.

### 38. Counterfactual quality boards — Prototype

**Problem:** “improved” can mean only that parameters changed.
**Mechanism:** preserve the baseline and selected output, show the same
measurements and camera views, and expose regressions beside gains. The motion
search already preserves baseline/winner BVHs and full candidate scores.
**Measure:** a reviewer can trace each claimed gain to an unchanged comparison
procedure. **Hardware:** CPU metrics; bounded comparison renders as needed.

### 39. Human preference layered over measurable constraints — Research

**Problem:** low foot sliding does not guarantee appealing animation.
**Mechanism:** first reject physically invalid candidates, then learn small
preference models from explicit artist comparisons within the remaining set.
Keep stylistic preference separate from contact correctness. **Measure:**
held-out preference agreement without increasing constraint violations.
**Hardware:** a small CPU ranker and a deliberate feedback interface.

### 40. A public budget/quality benchmark for modest hardware — Proposed

**Problem:** hardware feasibility claims often omit loading, export and host
RAM. **Mechanism:** publish fixed assets, software pins, whole-process memory,
stage timings, output quality checks and failure cases across T4/16 GB systems.
Include CPU-only motion and render results separately. **Measure:** independent
reruns agree within stated tolerances. **Hardware:** actual participating GPUs;
the current CPU evidence is useful but cannot substitute for a T4 run.

## What should be built next

The highest-value next gates are an actual T4 end-to-end generation/export
measurement using the new telemetry, guided rig landmarks, a broader rig
deformation benchmark, stride/contact synchronization in the game controller,
and phase-aware transition optimization. The new contact repair, stress audit
and four-action library make these gaps concrete; they do not establish
arbitrary anatomy support, dynamic balance or a universal memory guarantee.

The machine-readable index is [`creation_lab_ideas.json`](creation_lab_ideas.json).
The runnable motion workflow is documented in [`MOTION_STUDIO.md`](MOTION_STUDIO.md),
the synthetic search in [`MOTION_SEARCH.md`](MOTION_SEARCH.md), and game export
in [`GAME_STARTER.md`](GAME_STARTER.md).
