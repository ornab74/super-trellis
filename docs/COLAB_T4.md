# Google Colab: resumable T4 projects with Astra and GPT Image

[Open super_trellis_colab_t4.ipynb in Colab](https://colab.research.google.com/github/ornab74/super-trellis/blob/codex/16gb-vram-profile/notebooks/super_trellis_colab_t4.ipynb)

The notebook uses **GPT-6.3 Astra** for an asset brief, **GPT-Image-2.6 Flare**
for its reference PNG, and a reduced TRELLIS.2 pipeline for the mesh. The model
IDs are `gpt-6.3-astra` and `gpt-image-2.6-flare`. Its default asset workflow
loads neither Muse Glimmer nor local FLUX weights. You can also upload a
reference, restore a completed project, or run a procedural Motion Studio demo
without OpenAI or TRELLIS.

**Validation status:** integration and resume tests cover the notebook's
orchestration, request validation, artifact reuse and T4 configuration. The
staged TRELLIS loader has also passed lifecycle/equivalence tests with real
CPU PyTorch modules and small safetensors checkpoints. A complete Colab/T4
neural generation **and GLB export** has not been run in the development
environment. Neither the CPU tests nor the notebook's small CUDA compatibility
checks establish a full-model memory peak or guarantee that an asset fits.

## Start with one asset

1. Select **Runtime → Change runtime type → T4 GPU**. Keep `WORKFLOW = "asset"`
   for the first neural test. The optional `"motion-demo"` workflow can run on
   a CPU runtime.
2. Set `PROJECT_NAME`, `VARIATION` and `ASSET_PROMPT`. Names use letters,
   digits, hyphens or underscores. Enable `USE_GOOGLE_DRIVE` if you want project
   artifacts to survive a runtime reset; otherwise download the ZIP before
   disconnecting. Leave `SOURCE_REF` on the branch containing these changes.
3. Keep `REFERENCE_MODE = "openai"` for a hosted reference, or select
   `"upload"` for one PNG, JPEG or WebP. `"flux"` explicitly opts into local
   FLUX downloads and inference. Keep the hosted or upload path for a constrained
   runtime.
4. Add `OPENAI_API_KEY` to Colab Secrets and allow notebook access when using a
   new hosted stage. A hidden `getpass` prompt is available if needed. Model
   access is checked only when a new paid stage needs it; reused outputs do not
   require a key or make access-check calls. For an uploaded-image asset with
   no OpenAI calls, also set `USE_ASTRA_BRIEF = False`.
5. Run the cells in order. Review the brief and reference before the CUDA setup
   and neural downloads. The resource report shows GPU, host RAM and disk;
   a later preflight estimates the downloads still needed.
6. Review the mesh preview and receipt, then use **Review and download the
   project**. This cell is also useful after a later stage fails: earlier saved
   outputs and recorded failure evidence remain available.

The default reference request is one **1024 × 1024 PNG**, medium quality, with a
transparent background requested. `OPENAI_IMAGE_QUALITY` can be `low`, `medium`
or `high`; changing it changes the paid request. The returned image is validated
and preserved. Opaque images remain usable through CPU background removal;
fully transparent images are rejected. An Astra brief does not edit an uploaded
image: TRELLIS conditions on the actual saved reference.

`SEED` controls TRELLIS and optional FLUX generation. The hosted image endpoint
has no seed field. Preserve the original reference and image receipt when
comparing mesh generations.

## Projects, variations and paid-stage reuse

The implementation is in [`forge/colab_jobs.py`](../forge/colab_jobs.py).
Each project variation has its own `project.json`, stage attempts, receipts and
artifacts under:

```text
/content/trellis-forge/projects/<PROJECT_NAME>/<VARIATION>/
```

A stage is reused when its recorded inputs match and every declared artifact
still passes its size and SHA-256 checks. A matching completed mesh or world
skips CUDA installation, model downloads and inference. A cached preview can
also be restored; making a new preview requires its installed Python
dependencies. Downloading an existing mesh requires neither a GPU nor a new
TRELLIS installation.

OpenAI API usage is billed separately from a ChatGPT subscription. The default
first asset uses one Responses request for its Astra brief and one Images API
request for its reference. `WORKFLOW = "world"` adds a layout request and a
gameplay-blueprint request. Routine reruns of verified completed stages do not
repeat these calls.

| Control | Behavior |
| --- | --- |
| Same project, variation and matching inputs | Reuse verified completed stages |
| New `VARIATION` | Start a separate history; configured hosted stages make new billed requests |
| `FORCE_BRIEF = True` | Create another Astra-brief attempt |
| `FORCE_REFERENCE = True` | Create another hosted or local FLUX reference attempt |
| `UPLOAD_NEW_REFERENCE = True` | Save another uploaded reference attempt |
| `FORCE_GENERATION = True` | Generate another mesh, or explicitly retry the paid world stage |
| Changed mesh seed, reference hash or generation source commit | Create a new local mesh attempt; retain earlier attempts |

For an existing completed or possibly billed stage, changed request settings,
missing/modified artifacts, or an interrupted request stop before another paid
call. Review the saved status and logs, then choose a new variation or enable
that stage's force control if you want another attempt. A failed request may
already have been billed; the notebook cannot infer the provider's billing
outcome. It does not automatically retry or substitute another model.

Force controls reset after the attempted stage. Rerunning the settings cell
restores the checkbox values shown in that cell, so leave force controls off
for normal resume. Earlier attempts are retained rather than overwritten.

### Drive persistence

With `USE_GOOGLE_DRIVE = True`, the project mirrors to:

```text
/content/drive/MyDrive/SuperTrellisProjects/<PROJECT_NAME>/<VARIATION>/
```

Use the same names and enable Drive again in a fresh session to restore saved
artifacts. The mirror contains project data, receipts, redacted logs and
completed ZIPs. Conda environments, model weights and Hugging Face caches stay
on local disk. Completed motion jobs omit intermediate animation frames;
inspect the inventory for partial files retained after a failed attempt.
If new neural work is needed after a reset, those local dependencies must be
prepared again.

A failed Drive sync after successful paid work leaves that local stage complete
and reusable, with a pending-sync warning. Preserve or download the local
results before resetting the runtime. Do not run the same Drive project in two
sessions at once: conflicting histories stop rather than silently overwrite
each other. Drive mirroring is a convenience; keep the downloaded project ZIP.

## What runs where

| Component | Execution | Purpose |
| --- | --- | --- |
| Astra brief and optional world plans | OpenAI Responses API | Structured text planning |
| GPT Image reference | OpenAI Images API | Creates the conditioning PNG without local image-model weights |
| Uploaded reference | Colab | Supplies a conditioning image without an image-generation API call |
| Optional FLUX | Colab CPU + T4 | Local reference generation, only when explicitly selected |
| Background removal | Colab CPU | Prepares usable alpha when needed |
| DINO | T4, released after conditioning | Computes the 512 image features |
| Six TRELLIS generation stages | CPU loading + T4 execution, one model at a time | Sparse structure, shape/texture sampling and decoding |
| GLB export | CPU + native CUDA extensions | Textured mesh export after the pipeline is released |
| Optional Motion Studio | CPU Blender + ffmpeg | Rigging, animation, Bullet prop simulation and silent video |
| Optional game export | Python packaging | Godot character-controller project; engine execution is separate |

`WORKFLOW = "world"` creates an editable Godot project with one requested neural
asset and hosted layout/gameplay planning. It uses the supplied reference and
sets capture to zero. Start with asset mode to isolate one mesh/export test.
Interactive Godot playback belongs on a machine with a working graphics
environment. Agent Studio, advanced builds, visual repair and production
refinement are outside this notebook's reduced workflow.

## T4 configuration and preflight

The notebook keeps the `16gb` profile's output settings fixed at **512 geometry,
1024 textures, one sample and at most 100,000 target triangles**. It uses CPU
masking and disables the extra remeshing pass. The triangle target applies to
the simplified output; it does not bound the full mesh and acceleration
structures held during native export.

For the T4's Turing architecture, the installer and inference workers select:

- **xFormers for both dense and sparse TRELLIS attention.** The pinned sparse
  implementation does not support an SDPA environment setting.
- **FP16 flow computation**, using each model's native conversion method to
  preserve its FP32 boundary layers. Supported newer GPUs keep native BF16.
- **Triton 3.2.0 and PyTorch 2.6.0/CUDA 12.4**, with extension builds targeting
  the T4's SM 7.5 architecture.
- **14,500 MiB visible total VRAM and 14,000 MiB free** before new inference.
  This accepts T4 cards reporting roughly 15,109 MiB. It does not reserve that
  memory or change ECC settings.

[`scripts/setup-colab.sh`](../scripts/setup-colab.sh) prepares an isolated
Python 3.10/Conda environment and native dependencies. The notebook invokes
that environment; it does not replace the running notebook kernel's PyTorch.
System packages may also be installed. Use this notebook installer for T4;
the legacy `install-trellis` CLI retains its original installer.

Before large neural downloads, the setup runs small CUDA tests for the selected
attention and native geometry kernels. Passing them proves those tested
operations execute, not that a full decoder/export workload fits.

Disk preflight queries Hugging Face file-size metadata for the selected model
families and counts files still missing. It adds **12 GiB of disk allowance**
for auxiliary caches/outputs and **20 GiB more for a fresh package/compiler
environment**. These are disk-planning allowances, not RAM estimates or quotas.
Existing files reduce the estimate by size; Forge still verifies model hashes
before inference. DINO, the sparse-structure dependency and background-removal
weights may be fetched when needed. A smaller inference resolution does not
mean a smaller downloaded TRELLIS snapshot.

## Staged loading and system RAM

GPU VRAM and host RAM are separate limits. Hosted or uploaded references avoid
loading local FLUX text encoders, denoiser and VAE weights. The later TRELLIS
stage still needs both host memory and GPU memory.

The new [`model_memory.py`](../forge/model_memory.py) path reduces host residency
beyond ordinary CPU offloading. Native TRELLIS low-VRAM mode retains inactive
models on the CPU. In this notebook's `16gb` path, DINO is released after image
conditioning; each of the six generation models is then loaded, used and
discarded before the next model loads. Conditioning and intermediate latents
are dropped after their final use. Unused high-resolution flow models never
load, and the pipeline is released before GLB postprocessing.

The original upstream constructors, checkpoint loader, samplers, normalization
and decoder calls are retained. This does not introduce quantized weights or a
new tiled decoder. A checkpoint's construction/loading allocations, decoder
activations and native export work still contribute to the peak.

The [loader test suite](../tests/test_model_memory.py) passed with real
`torch==2.6.0+cpu` and `safetensors==0.8.0`. Small checkpoint fixtures give exactly
matching staged/eager output tensors and CPU RNG states under the tested BF16
and T4 FP16 policies. Tests also check model/parameter lifetimes, constructor
buffers and failure cleanup. This is evidence for the scheduling change; it
does not validate full TRELLIS outputs, T4 kernels or neural peak memory.

Loading one model at a time makes **low-RAM Colab more plausible**, but it is
still experimental. **High-RAM is recommended; no successful minimum host-RAM
configuration or full T4 peak has been measured here.** Current free RAM and
geometry complexity can still cause an out-of-memory failure.

The notebook warns below **16 GiB total RAM or 8 GiB available RAM**. These are
warning thresholds, not measured pass/fail limits. The
`ACKNOWLEDGE_LOW_RAM_EXPERIMENT` checkbox records your choice in resource
receipts; it does not suppress allocation failures or enforce a memory cap.
GPU and disk shortages block new neural work, while the RAM guidance remains
advisory.

Optional FLUX retains its **64 GB host-RAM recommendation** and produces an
additional warning below 64 GiB total or 48 GiB available. It uses sequential
CPU offload, FP32 text encoding on CPU for T4, then FP16 denoising and tiled VAE
decoding. That is not a measured minimum for the hosted/upload path. FLUX may
also require accepted Hugging Face model terms and `HF_TOKEN`; no terms are
accepted automatically.

## Optional Motion Studio and playable game

Use `WORKFLOW = "motion-demo"` to skip planning, reference generation, CUDA
setup and neural downloads. Alternatively, finish an asset and enable
`RUN_MOTION_STUDIO = True`. The notebook's initial motion settings are a
four-second `walk`, 12 FPS, 640 × 480, with prop physics enabled.

| Setting | Purpose |
| --- | --- |
| `MOTION_CHARACTER = "demo"` | Use the known procedural humanoid and rig |
| `MOTION_CHARACTER = "generated"` or `"upload"` | Use a suitable upright humanoid GLB; requires `ACKNOWLEDGE_HEURISTIC_HUMANOID` |
| `MOTION_ACTION` | Choose the synthetic `idle`, `walk`, `run` or `jump` clip |
| `MOTION_RENDER_PREVIEW` | Defaults to true; disable to export rig/scene without rendering video frames while iterating |
| `USE_UPLOADED_BVH` | Upload authorized BVH motion instead of the synthetic clip |
| `UPLOAD_BONE_MAP` | Provide an explicit target-to-source bone map for BVH retargeting |
| `UPLOAD_NEW_MOTION_INPUT` | Save new uploaded motion inputs instead of restoring the previous ones |
| `RUN_MOTION_SEARCH` | Search a bounded synthetic walking family; mutually exclusive with uploaded BVH |
| `MOTION_CANDIDATES` | Defaults to 2,048 actual candidate evaluations |
| `REPAIR_FOOT_CONTACTS` | Apply bounded destination-foot repair after BVH retargeting; default off |
| `FORCE_MOTION` | Make another Motion Studio attempt instead of reusing a matching result |
| `BUILD_ACTION_LIBRARY` | Preserve the canonical character and author separate idle/walk/run/jump clips |
| `ACTION_LIBRARY_FPS` | Sampling rate for the action library; defaults to 24 FPS |
| `RUN_RIG_AUDIT` | Inspect original skin weights and sample bend/twist deformation; default off |
| `RIG_AUDIT_RENDER` | Include a CPU-rendered pose sheet in the optional audit |
| `RIG_AUDIT_GATE` | Optionally stop an audit stage when review is required; default off |
| `EXPORT_PLAYABLE_GAME` | Package the animated character in a Godot controller arena |

The heuristic rig assumes an upright humanoid in a suitable rest pose. It does
not infer anatomy for arbitrary objects: a generated treasure chest should
remain an object. Inspect deformation and retargeting on your own character.
BVH import does not infer whether a file came from captured or synthetic motion.

The optional search produces a CSV of candidates, a disclosed kinematic score,
a report, a finite cinematic BVH and a separate complete-cycle loop BVH. The
notebook uses the loop version and its recorded duration, retaining the final
endpoint for animation playback. Its contact measurements describe sampled
analytic IK trajectories before interpolation, retargeting and gameplay. The
2,048 evaluations are not software development iterations, captured performances
or proof of dynamic balance.

The optional [contact repair](CONTACT_REPAIR.md) operates after retargeting.
It infers and freezes a contact timeline from the unedited destination motion,
then solves bounded pelvis and leg adjustments. Its report compares the same
stance frames before and after, records omitted/uncertain frames and preserves
unreachable targets and clamp residuals. It is a kinematic floor-contact tool;
it does not add balance, stair negotiation or reliable contact semantics for
arbitrary mocap. Review noncontact motion as well as stance gains.
Contact cleanup can break cyclic endpoint agreement; inspect its loop-seam
diagnostics before using the repaired clip for looping playback. It remains
default-off and is not applied to the separately authored action library.

Only a new motion attempt prepares Blender 4.3+ and ffmpeg. If portable Blender
4.3.2 is needed, its archive is checked against the publisher's SHA-256 list.
Rendering uses the CPU and adds time and disk use, without loading TRELLIS or
local image models. Outputs include `character.glb`, `scene.blend`, a poster,
simulation/retarget receipts and an actual **silent MP4**. See the
[Motion Studio guide](MOTION_STUDIO.md) for input conventions and limits.

The optional [action library](ANIMATION_LIBRARY.md) creates a separate animated
GLB and editable scene while preserving the source character. It requires the
known Motion Studio rest skeleton and checks its axes, hierarchy and proportions.
Idle, walk and run contain complete loop cycles; jump is a one-shot pose clip.
The exported manifest measures endpoint and adjacent-sample velocity seams.
The clips are authored in-place, with zero forward root speed. Controller
speed hints are explicit authored settings; the collider owns travel and
ballistic jump height. This library does not retain the cinematic clip's
contact repair, because it authors new motion on the preserved rig.

The optional [rig audit](RIG_AUDIT.md) reads original GLB weight accessors before
importer normalization and independently samples deformation in Blender. Its
rest-relative stretch and area metrics are inspection thresholds, with the
tested poses and vertex namespaces stated. Limited anatomy coverage cannot
produce a universal pass. The default report does not block export; enable
`RIG_AUDIT_GATE` only when you intend its review decision to stop the stage.

Game export selects the action-library character when available, otherwise the
original Motion Studio character. A stale library whose source character changed
requires rebuilding or disabling the library cell. With all four clips, the
controller selects idle/walk/run/jump and blends action changes, with an explicit
landing state. A single-clip character keeps the earlier playback behavior.
Controls are WASD/arrows to move, Shift to run, Space to jump and R to reset.
The starter does not add per-limb foot IK, dynamic balance or a ragdoll.

The notebook packages the Godot 4 arena without downloading or running Godot:
its runtime-validation status is `not_run`. Download the ZIP, open
`project.godot` in Godot 4.3+ and test your asset. Successful packaging remains
separate from actual engine validation of that particular package.

## Receipts, failure recovery and export

The status table shows the latest state, attempt count, elapsed time and error
for every stage. Generation and installation logs stream with a heartbeat;
interrupting a cell stops the subprocess group it started and preserves a
failure receipt. A later failure does not erase an earlier paid brief or image.

The planning adapter uses the Responses API, strict JSON schemas and local
validation. It sends text briefs/plans, not uploaded reference images, and
requests `store=false`, low reasoning effort and a bounded completion budget.
That request setting is not a statement about all account retention policies.
An incomplete response, refusal, invalid plan, missing model or quota error
stops the stage. Provider receipts retain validated output, model information,
response ID, available usage and input hashes, without reasoning content.

The image adapter makes one `POST /v1/images/generations` request and accepts
exactly one bounded, validated PNG. Its receipt records requested settings,
prompt/output hashes and available usage. It includes neither base64 data nor
credentials. The Images request has no seed, `store` or reasoning parameter,
and failure does not fall back to local FLUX. Keys are kept in child process
environments and known keys are redacted from logs. Prompts, generated content
and receipts are project data included in the archive; do not place secrets in
prompts. The final cleanup cell clears in-memory credential dictionaries and
redaction values, without deleting Colab Secrets or project files.

Mesh receipts include geometry/texture settings, GPU capability, attention
backend, precision conversions, output hash, PyTorch peak allocated/reserved
memory and `model_memory.strategy = "staged_512"`. The stage records give
parameter/buffer byte counts and model residency, not complete stage-memory
measurements. On Linux, the top-level `host_memory.peak_rss_gib` is the inference
process's peak resident set through export; the nested staging RSS is captured
before export. Both exclude preprocessing subprocesses and other processes.
Native CUDA extensions can allocate outside the PyTorch counters. See the
[16 GB guide](16GB_VRAM.md#validate-the-actual-card) for device-wide sampling
and its limits.

The notebook now automates [external memory sampling](RESOURCE_MONITOR.md)
around local neural commands. It saves process-tree RSS, observed per-process
high-water marks and selected whole-device GPU memory in
`*.resources.json` and a bounded `*.resources.samples.jsonl` timeline. These
complement the internal inference receipt, including native CUDA allocations
outside PyTorch's allocator. Whole-device GPU samples include other processes;
summed host RSS can count shared pages more than once. Sampling can miss short
peaks. CPU-only Motion/action/audit stages label GPU sampling `not_requested`;
unavailable GPU metrics are `null`, never a fabricated zero. Both files travel
with the project ZIP and Drive mirror.

The project ZIP includes declared artifacts from retained attempts, source
revision/settings, references, audits, generation receipts and redacted logs.
Current evidence is hash-checked again before packaging; missing or changed
current files stop the export. Missing historical files from an explicitly
replaced attempt are listed in `excluded_historical_artifacts.json`, while
their metadata remains in `project.json`. The ZIP includes an artifact
inventory and excludes model weights, environments and credentials. Completed
motion jobs omit intermediate animation frames; retained partial failure
evidence is listed in the inventory. The hashes establish local consistency,
not a provider signature. Download the archive even when Drive persistence is
enabled.

## References

- [Notebook project and resume implementation](../forge/colab_jobs.py)
- [Staged TRELLIS loader](../forge/model_memory.py) and [CPU lifecycle tests](../tests/test_model_memory.py)
- [OpenAI GPT-6.3 Astra model](https://developers.openai.com/api/docs/models/gpt-6.3-astra)
- [OpenAI GPT-Image-2.6 Flare model](https://developers.openai.com/api/docs/models/gpt-image-2.6-flare)
- [OpenAI Images API](https://developers.openai.com/api/reference/resources/images/methods/generate)
- [OpenAI structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
- [OpenAI API quickstart and billing distinction](https://developers.openai.com/api/docs/quickstart)
- [NVIDIA T4 sample showing 15,109 MiB](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/1.17.3/sample-workload.html)
- [Pinned TRELLIS.2 requirements](https://github.com/microsoft/TRELLIS.2/blob/75fbf0183001ed9876c8dbb35de6b68552ee08bd/README.md)
- [Diffusers FLUX memory and Turing precision guidance](https://huggingface.co/docs/diffusers/v0.36.0/en/api/pipelines/flux)
