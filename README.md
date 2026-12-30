# super-trellis

Open-source research and prototype tooling for AI-guided 3D game assets, streamed Godot worlds, and cinematic neural user interfaces.

## Colab Creation Lab — December 29, 2026

**[Open the T4 Colab notebook](https://colab.research.google.com/github/ornab74/super-trellis/blob/codex/16gb-vram-profile/notebooks/super_trellis_colab_t4.ipynb)**
· [Colab guide](docs/COLAB_T4.md)
· [40 engineering ideas](docs/CREATION_LAB_ROADMAP.md)
· [New action reel](examples/motion_lab/animation_library_v2/action_reel.mp4)
· [Original motion video](examples/motion_lab/validated_walk/preview.mp4)
· [Four-action playable ZIP](examples/motion_lab/playable_actions_v2/playable_character.zip)
· [Four-action library](docs/ANIMATION_LIBRARY.md)
· [Rig stress audit](docs/RIG_AUDIT.md)
· [Measured improvements and tradeoffs](examples/motion_lab/contact_repair_v2/README.md)

The smaller workflow now has a complete animation and game-export path.
GPT-6.3 Astra plans the asset and GPT Image creates its reference in the cloud;
the T4 handles 512-resolution TRELLIS generation. The 16gb worker loads and
releases **one generation checkpoint at a time**, reducing the inactive models
kept in host RAM. Project/variation folders preserve stage receipts and verify
cached artifacts before reusing paid work.

| Capability | Implemented behavior and evidence |
|---|---|
| [Staged TRELLIS memory](docs/16GB_VRAM.md) | DINO conditioning, then six model stages with explicit release. Actual CPU Torch lifecycle/equivalence tests pass; a complete T4 generation/export peak is still unmeasured. |
| [Motion Studio](docs/MOTION_STUDIO.md) | Real 17-bone skinned character, experimental upright-humanoid GLB rigging, BVH mapping/retargeting, synthetic idle/walk/run/jump, and actual Bullet prop simulation. |
| [Synthetic motion search](docs/MOTION_SEARCH.md) | 2,048 distinct gait candidates, saved baseline and full scores, finite cinematic BVH and a separately validated whole-cycle loop. |
| [Video export](examples/motion_lab/validated_walk/README.md) | Actual four-second silent Blender render, 640×480, with editable `.blend`, animated GLB, settings and hashes. |
| [Playable Godot export](docs/GAME_STARTER.md) | Movement, jumping, collisions, camera and skeletal playback. The included package passed actual headless Godot import, bone-motion and controller-physics checks. |
| [Four-action character](docs/ANIMATION_LIBRARY.md) | Separate idle/walk/run/jump animations, exported loop/seam measurements, and actual Godot clip selection and crossfades. In-place motion and authored controller speed hints are identified separately. |
| [Contact repair](docs/CONTACT_REPAIR.md) | Opt-in bounded pelvis/leg correction after retargeting, with fixed contact intervals, before/after measurements and explicit residuals on changed proportions. |
| [Rig stress report](docs/RIG_AUDIT.md) | Original GLB weight checks plus CPU Blender bend/twist samples, rest-relative stretch/area metrics, limited-coverage status and a rendered inspection sheet. |
| [Memory telemetry](docs/RESOURCE_MONITOR.md) | Process-tree host memory and whole-device GPU samples around actual commands, preserved with failure status and bounded raw samples. Missing GPU measurements remain unavailable. |
| [Resumable notebook](docs/COLAB_T4.md) | Optional Drive persistence, hash-checked paid-stage reuse, live logs, resource/download checks, previews and portable exports. |

[![Original procedural character with synthetic motion and simulated props](examples/motion_lab/validated_walk/poster.png)](examples/motion_lab/validated_walk/preview.mp4)

**Try animation before downloading neural weights:** choose
`WORKFLOW="motion-demo"` in the notebook. Enable `RUN_MOTION_SEARCH` for the
candidate search, `BUILD_ACTION_LIBRARY` for four gameplay clips,
`RUN_RIG_AUDIT` for deformation inspection and `EXPORT_PLAYABLE_GAME` for the
Godot ZIP. `REPAIR_FOOT_CONTACTS` optionally repairs the retargeted BVH clip;
the separate action library authors new motion. This route needs
Blender/FFmpeg but no paid model call or TRELLIS checkpoint. The original robot
and its clip are procedural/synthetic fixtures; they are not neural outputs or
captured human mocap. BVH import is implemented; human video-to-mocap recovery,
learned auto-rigging and active ragdolls remain research directions.

The 16 GB path remains experimental. Moving reference images to the API removes
local FLUX weights, but TRELLIS activations and mesh export can still exceed a
budget. CPU/Blender/Godot evidence does not prove a T4 neural run fits.

<img width="1600" height="900" alt="Earlier project screenshot" src="https://github.com/user-attachments/assets/3457ae4b-68e2-4467-a59f-430ddcb58c16" />

## First successful end-to-end GPU demo — December 9, 2026

**Neon Burnout Midnight Times Square** ran on one H200, generating three textured world meshes and three neural 3D interface meshes (including a rotating selector), a 25-cell Godot prototype, two 180-frame captures and a 102-file project archive. The launcher verified 138 transferred artifacts and returned code 0.

| Measured result | First run |
|---|---:|
| Peak Muse + DFlash throughput | 201.12 tokens/s |
| Neural GLBs | 6 |
| Mean TRELLIS generation time | 155.79 s / asset |
| Rendered frames | 360 |

**[View the actual gameplay preview, demo evidence, measured timings and capture hashes →](docs/demo-evidence/neon-burnout-midnight-times-square/README.md)**

This is a technical prototype, not a polished game: the first gameplay capture is too dark, the bike appears too small, and buildings are still procedural. The neural menu is animated, with original media publication pending. The evidence page preserves these limitations rather than presenting concept art as actual output.

## New interactive GPU control center

From your local Linux or Chromebook terminal:

```bash
git clone https://github.com/ornab74/super-trellis.git
cd super-trellis
bash start.sh
```

The TUI keeps GPU SSH targets in memory by default. **H — Encrypted history** optionally saves targets, past prompts and settings in a passphrase-protected local SQLite vault outside the checkout. **U — Update** reviews GitHub commits and applies a confirmed fast-forward only. Choose the Hayabusa demo, a custom playable world,
or an asset-only neural GLB collection. Inspect GPU status/logs, manage
Hugging Face login/logout, and recover results over SSH without local rsync.
The server remains headless and does not install a system boot daemon.

See [GPU TUI and private node setup](docs/REMOTE_ONE_COMMAND.md) and
[terminal menu code](scripts/trellis_tui.py).

### 16 GB NVIDIA GPUs

**Colab + NVIDIA T4 + GPT-6.3 Astra + GPT Image:**
[Open the notebook](https://colab.research.google.com/github/ornab74/super-trellis/blob/codex/16gb-vram-profile/notebooks/super_trellis_colab_t4.ipynb)
or read the [Colab guide](docs/COLAB_T4.md). OpenAI handles planning through
`gpt-6.3-astra` and reference-image generation through `gpt-image-2.6-flare`;
the T4 runs the reduced TRELLIS pipeline. Image upload is also available. The
default workflow loads neither local FLUX nor Glimmer weights. Hosted images
remove FLUX's memory load; TRELLIS's own GPU and host-RAM needs still apply.

Select the experimental smaller profile with `bash start.sh --memory-profile 16gb`
or add `--memory-profile 16gb` to `scripts/run-everything.sh`. It uses 512 geometry,
1K textures, one-checkpoint-at-a-time TRELLIS loading, optional sequential CPU
offloading for FLUX, CPU background removal, and
hosted OpenAI or deterministic planning without the large Muse model. Start with one asset;
64 GB system RAM is recommended for FLUX offloading. This profile has offline
regression coverage but still needs an actual 16 GB GPU generation/export run.
See [the 16 GB guide](docs/16GB_VRAM.md) for commands, tradeoffs, and measurement.

## Muse Agent Studio (experimental)

Choose **G** for a separate, checkpointed interactive asset laboratory. Muse allocates the visual-part budget, designs category-specific component graphs, generates neural meshes and diffuse surfaces, and reviews actual Godot frames using the pinned perception encoder. Reviewed rigid joints and real light emitters are supported; skeletal skinning, deformable creatures and full-world integration remain future work. Fast / Studio / Deep planning profiles are configurable, up to 131,072 context tokens. This workflow requires live GPU/vision/renderer validation. [Agent guide](docs/MUSE_AGENT_STUDIO.md).

## Main entry point

**[Trellis Forge v18](forge/README.md)** — a single-file Python TUI/CLI for official TRELLIS.2 inference integration, optional Muse Glimmer planning, block-by-block world generation, Godot scene compilation, custom 3D menu artifacts, and actual-engine screenshot/video capture.

```bash
python3 forge/trellis_forge.py --help
python3 forge/trellis_forge.py --home ~/trellis-forge tui
python3 forge/trellis_forge.py --home /tmp/trellis-forge-check test
```

### Included in the repository

- [Forge TUI source](forge/trellis_forge.py) and [setup guide](forge/README.md).
- [Original Hayabusa reference image](forge/hayabusa_reference.png) (full PNG, byte-for-byte preserved).
- [Times Square burnout Godot example](forge/examples/times-square-midnight-burnout/godot/project.godot), including gameplay controllers, a 3D cinematic menu, streamed cells, and world metadata.
- [Neural menu specification](forge/examples/times-square-midnight-burnout/menus/neural_interface.json), [implementation status](forge/IMPLEMENTATION_STATUS.md), and [offline tests](forge/validation/test_results.json).
- [Trellis-X10 historical research notebook](forge/research/TrellisX10_Research_Notebook.ipynb).

### Status

The code and assets are an **engineering prototype**. Historical offline tests alone did not establish neural inference or runtime playback. The December 9 H200 run provides operator-reported successful TRELLIS.2 inference, Godot rendering and verified transfer. The included example remains a procedural stand-in; the generated demo still requires scale, lighting, detailed world geometry and gameplay improvements.

No pretrained weights or credentials are committed. Operator-approved downloads use content hashes; keep tokens private and review third-party installers before running them.

The existing repository-root GPL-3.0 license remains intact. The standalone Forge source and related artifacts also include [their original MIT license](forge/LICENSE).

## Production control and mesh mechanic

The TUI now includes **P** (read-only evidence board), **M** (source topology inspection and bounded reconstruction), and **C** (Muse-supervised production refinement). G adds per-driver and per-light evidence and generated-surface UV/emission animation. See [Production control](docs/PRODUCTION_CONTROL.md) for supported mesh formats, explicit approval, workflow commands, limits and regression fixtures. The original generated world and source hero remain unchanged by mechanic/refinement derivatives.

## Dynamic Muse prompt compiler

Every live Muse request passes through a versioned, task-aware prompt compiler with 21 category profiles and subject-specific subtypes. In Studio/Deep, substantive stages now invoke a model-authored nested prompt program: Muse invents specialist actions, parent/child layers and custom bracket section names, authors each layer separately, and composes the full tree for the final worker. New Agent Studio visuals receive individual material-planning trees; accepted checkpoints are preserved. See [Dynamic prompt architecture](docs/DYNAMIC_PROMPTS.md) for stage routing, prompt audits, compatibility and limits.


### PromptForge v4 quantum-conditioned prompt protocol

Studio/Deep Muse requests now use an explicit bracket protocol
([action]/[intent]/[task]/[rules]/[validation_protocol]/[output_contract]) and
a separately generated PennyLane RGB {quantum_state}. The quantum circuit is a
bounded diversity conditioner: Muse authors only a typed circuit spec, trusted
Python executes it, and Shannon entropy plus a counterfactual
Jensen-Shannon-divergence probe tune creative sampling within conservative
limits. It does not provide factual evidence or a claim of quantum advantage.
See docs/DYNAMIC_PROMPTS.md.
