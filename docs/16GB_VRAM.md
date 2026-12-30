# Running on a 16 GB NVIDIA GPU

Use the **`16gb` memory profile** for a reduced, single-GPU asset and world
workflow. It selects draft geometry, smaller textures, and CPU offloading.
For TRELLIS, it also loads and releases one generation checkpoint at a time
instead of retaining every inactive generation model in system RAM.
Choose `--planner openai` for hosted GPT-6.3 Astra planning; otherwise the smaller
profile uses deterministic planning in place of Muse. The `standard` profile
remains the default.

**For NVIDIA T4 on Google Colab, start with the [Colab notebook guide](COLAB_T4.md).**
It uses the reviewed Colab installer and T4-specific precision/attention settings.
The notebook defaults to hosted GPT Image reference generation, so both
planning and image generation happen through OpenAI APIs. Image upload is also
available; either route skips local FLUX model downloads and inference.

**Status: experimental, awaiting a complete neural generation and export on a
16 GB GPU.** The staged loader has passed lifecycle and equivalence checks with
real CPU PyTorch modules and small safetensors checkpoints. Those checks establish
the loading behavior, not a full TRELLIS or T4 memory peak. The pinned upstream
TRELLIS.2 release documents a 24 GB minimum.
Sparse geometry, CUDA extensions, and texture export can still exhaust a 16 GB
card for some inputs. A successful offline test is not evidence of successful
neural inference.

## What changes

| Stage | Standard behavior | `16gb` profile |
| --- | --- | --- |
| Planner | Muse, deterministic, or hosted OpenAI | Hosted OpenAI when selected, otherwise deterministic; no Muse weights or DFlash server |
| Geometry preset | User-selected draft, quality, or ultra | Draft, `512` pipeline |
| Texture size | 1024, 2048, or 4096 | 1024 |
| Export triangle target | Depends on quality preset | At most 100,000; this is an output target, not an intermediate memory limit |
| Mesh postprocessing | Remeshing enabled | Remeshing disabled to avoid the extra remesh workload |
| Hosted reference image | Explicit `openai-image` command | Default Colab reference mode; no local image-model VRAM |
| FLUX reference image | 1024 × 1024, model CPU offload | 512 × 512, sequential CPU offload and tiled VAE decoding |
| Background removal | ONNX CUDA preferred, CPU fallback | ONNX CPU |
| DINO conditioning preflight | 512 and 1024 pixels | 512 pixels |
| T4 attention/precision | Original newer-GPU defaults | xFormers dense/sparse attention; FP16 flow computation; Triton 3.2.0 |
| TRELLIS generation weights | Upstream loader retains the loaded models; native low-VRAM mode offloads inactive models to CPU | One of the six required generation models is loaded, used and discarded before the next |
| DINO lifetime | Retained by the pipeline | Released after image conditioning, before the first generation checkpoint loads |
| Concurrent assets | Sequential processes | Sequential processes; one asset and one sample at a time |

### How staged loading reduces host RAM

The upstream `low_vram` option moves models between CPU and GPU, but retains
inactive model objects in host RAM. The `16gb` worker instead constructs an
initially empty generation pipeline and uses
[`forge/model_memory.py`](../forge/model_memory.py) to control its lifetimes:

1. Compute the 512 image conditioning and release DINO.
2. Load and run the sparse-structure flow model, then release it before the
   sparse-structure decoder loads.
3. Load, run and release the shape and texture flow models in turn.
4. Load, run and release the shape and texture decoders in turn. Drop
   conditioning, coordinates and latent tensors after their final use.
5. Release the pipeline before the separate GLB postprocessing step.

Each stage uses the original upstream constructor and checkpoint loader. The
samplers, normalization, decoder calls and seeded random-number sequence are
preserved. The active model goes to the GPU for its work and is discarded
afterward, avoiding a redundant copy back to CPU just before disposal. The
`standard` profile keeps its existing upstream execution path. The weights are
not quantized, retrained or replaced, and the model downloads are not reduced by
this change.

This removes the requirement to keep all generation models resident together.
It does **not** eliminate the largest individual checkpoint's construction and
loading allocations, decoder activations, or native export allocations. The
shape decoder still uses its existing implementation; this is not a new tiled
decoder. GLB export can build structures over the full decoded mesh before
simplification, so the 100,000-triangle output target is not an intermediate
memory bound.

The [loader tests](../tests/test_model_memory.py) passed using PyTorch
`2.6.0+cpu` and safetensors `0.8.0`. Small real modules/checkpoints produced the
same output tensors and final CPU RNG state under eager and staged execution,
including the tested BF16 and T4 FP16 policies. Weak-reference checks verify
that previous modules and parameters are released before the next load; failure
cases verify cleanup. These are CPU lifecycle and orchestration tests, not
neural quality comparisons or measured T4 inference runs.

FLUX sequential offloading moves smaller model components between RAM and VRAM.
It is substantially slower than keeping the entire model on the GPU. The
pretrained weights are unchanged; this profile does not train or distill a new
model, or introduce an unverified quantized checkpoint.

## Hardware and operating system

- One 16 GB **NVIDIA CUDA** GPU. AMD and Apple GPUs are not supported by this
  CUDA pipeline. Existing Linux x86_64, NVIDIA driver, CUDA toolkit, and extension
  requirements still apply. The card must support the project's pinned
  PyTorch/CUDA stack and an installed attention backend. T4 uses
  xFormers; supported newer GPUs use the existing FlashAttention path. This
  profile does not update the toolchain for newer GPU architectures.
- **High-RAM is recommended; no measured host-RAM minimum is established for
  staged TRELLIS.** Loading one checkpoint at a time makes a low-RAM Colab
  attempt more plausible than retaining all models, but successful loading,
  decoding and export still depend on free RAM and the input. Hosted GPT Image
  generation or an uploaded image also avoids the local FLUX workload. A 16 GB
  graphics card does not imply that 16 GB of system RAM is enough. The optional
  local FLUX path retains its **64 GB system-RAM recommendation**; it is not a
  measured requirement for the hosted-image or upload path.
- Sufficient disk space for the original TRELLIS and FLUX snapshots, caches,
  CUDA build dependencies, and generated results. Lower inference resolution
  does not shrink the model downloads.
- Close other GPU workloads before starting. The remote launcher requires at
  least 14,500 MiB total VRAM and 14,000 MiB free for this profile. The total
  threshold accepts T4 cards that expose about 15,109 MiB. This is a preflight
  check, not a reservation of memory or protection against a later allocation
  by another process.

## Terminal UI

From a checkout containing the profile:

```bash
bash start.sh --memory-profile 16gb
```

Select an asset collection for the first test. The profile is also selectable
in settings and is preserved when settings are saved in encrypted history.
Choose one asset first, then increase the asset count once generation and
export succeed. Additional assets run sequentially; more assets mainly increase
time and disk use.

The UI controls the configured SSH GPU target. Starting the UI on a laptop
does not turn the laptop into the inference server.

## Remote launcher

For a first asset-only test on an existing Linux NVIDIA machine reachable by
SSH:

```bash
bash scripts/run-everything.sh \
  --ssh YOUR_USER@YOUR_GPU_HOST \
  --memory-profile 16gb \
  --mode assets \
  --assets 1 \
  --prompt "A small ceramic teapot, one isolated object, simple clean shape" \
  --out "$HOME/Trellis-Results"
```

Add `--dry-run` to inspect the selected profile before connecting. After a
successful installation, `--skip-setup` reuses the environment and model files;
integrity checks still run. The launcher uses its committed Git revision on
the GPU machine, so use the published branch or merged commit containing these
changes. Uncommitted launcher edits are not transferred.

For a reduced playable world after the asset test:

```bash
bash scripts/run-everything.sh \
  --ssh YOUR_USER@YOUR_GPU_HOST \
  --memory-profile 16gb \
  --mode world \
  --assets 1 \
  --frames 90 \
  --prompt "A small courtyard with a controllable character and a collectible" \
  --out "$HOME/Trellis-Results"
```

The world/demo workflow also generates three neural menu objects. Start with
asset-only mode if you want to validate one inference and one export first.
Godot rendering still needs its normal graphics environment.

The profile overrides requests for `--quality quality`, `--quality ultra`, or
`--planner muse` with draft and deterministic settings and reports the change.
An explicit `--planner openai` is preserved; it uses `OPENAI_API_KEY` and
`OPENAI_MODEL` (default `gpt-6.3-astra`) in the GPU machine's process environment.
The SSH launcher does not forward a local API key. The Colab notebook loads
credentials from Colab Secrets directly on its runtime.
Selecting an unsupported Muse-based workflow produces an actionable error
before launch. See [the full launcher guide](REMOTE_ONE_COMMAND.md) for setup,
model access, and result recovery.

The [Colab notebook](COLAB_T4.md) has additional project/variation tracking.
It reuses matching, hash-checked brief, reference and mesh outputs, and can
mirror project evidence to Drive. Those resume controls belong to the notebook;
the standalone `openai-image` command below still makes a new request each time.

## Run directly on the GPU machine

After the existing TRELLIS environment, source checkout, and verified weights
are installed, activate that environment and select the profile **before the
subcommand**:

```bash
conda activate trellis2

python forge/trellis_forge.py \
  --home "$HOME/trellis-forge" \
  --memory-profile 16gb \
  trellis-generate \
  --image /absolute/path/to/object.png \
  --quality draft \
  --approve
```

This image-to-3D command does not load FLUX or Muse. A clear image of one object
is a useful first test. Existing usable alpha is preserved; otherwise the
pinned background-removal model prepares it on the CPU.

To generate a reference from text through OpenAI, provide `OPENAI_API_KEY` in
the process environment (Colab uses Secrets) and run:

```bash
python forge/trellis_forge.py \
  --home "$HOME/trellis-forge" \
  --memory-profile 16gb \
  openai-image --prompt "A small ceramic teapot, isolated three-quarter view" --approve
```

This makes one billed Images API request using `OPENAI_IMAGE_MODEL` (default
`gpt-image-2.6-flare`), requests a 1024-square transparent PNG at medium quality,
and saves `~/trellis-forge/assets/openai_reference.png` with an image-generation
receipt. Use that PNG with `trellis-generate`. No local FLUX weights or CUDA
work are needed for this reference step. Compared with uploading a reference,
the later TRELLIS memory requirement is unchanged. Re-running the command makes
a new billed request; there are no automatic retries or model substitutions.

To generate a reference locally with FLUX in the installed environment:

```bash
python forge/trellis_forge.py \
  --home "$HOME/trellis-forge" \
  --memory-profile 16gb \
  image-prompt --prompt "A small ceramic teapot" --approve
```

The reference is written to `~/trellis-forge/assets/prompt_reference.png`.
Use that path with `trellis-generate` to complete the asset. Each command runs
its model in a separate subprocess so the previous model releases its CUDA
allocations before the next starts.

For repeated direct commands, the equivalent environment setting is:

```bash
export TRELLIS_MEMORY_PROFILE=16gb
```

An explicit `--memory-profile standard` restores the original behavior for
that invocation. It does not make the original quality settings suitable for
a 16 GB GPU.

## Features and quality tradeoffs

The profile retains real FLUX reference generation, official TRELLIS.2 mesh
generation, textured GLB export, deterministic world assembly, neural menu
generation, and the existing Godot capture path. These remain dependent on
successful execution of the installed models and renderer.

It disables the large local Muse planner, Agent Studio, advanced build,
vision review, Muse-driven mesh reconstruction, and production refinement.
Read-only inspection and existing-project recovery remain available. Retaining
the full Studio workflows with hosted OpenAI is a separate integration; this
notebook supports asset briefs and the initial world/gameplay blueprint.

Expect lower geometric and texture detail than the 1024/2048 or 1536/4096
presets. Disabling remeshing can change mesh cleanliness and topology. CPU
offloading and CPU masking make generation slower. No latency or frames-per-
second estimate has been measured for this profile.

The notebook also offers an independent **Motion Studio** path: a procedural
humanoid demo, heuristic rigging of a suitable supplied/generated humanoid,
synthetic clips or BVH retargeting, CPU Blender rendering and a silent MP4.
`WORKFLOW = "motion-demo"` skips OpenAI and TRELLIS entirely. An optional game
export packages the animated character in a Godot controller arena. These are
separate CPU/engine workflows; they do not establish that neural mesh generation
fits a T4. See the [Colab controls](COLAB_T4.md#optional-motion-studio-and-playable-game)
and [Motion Studio guide](MOTION_STUDIO.md).

## Validate the actual card

Run one complete asset through generation **and GLB export**. Loading a model
or completing the diffusion stage alone is not sufficient. Inspect the
generation receipt and logs for the effective `16gb` settings, output hash,
successful exit, and recorded PyTorch peak allocation/reservation. The staged
receipt also records `model_memory.strategy = "staged_512"`, completed stage
names, their parameter/buffer byte counts and the maximum number of resident
generation models. Parameter bytes describe model storage, not the full memory
used by a stage.

On Linux, `host_memory.peak_rss_gib` is the inference process's measured peak
resident set through export. The nested `model_memory.host_memory` value is
captured earlier, after staged inference. Both exclude preprocessing
subprocesses and other processes; neither is the total Colab host-RAM peak.

For an independent device-wide view, run this in a second terminal on the GPU
machine while the asset test is running:

```bash
nvidia-smi \
  --query-gpu=timestamp,index,name,memory.total,memory.used,memory.free \
  --format=csv \
  --loop-ms=200
```

PyTorch counters exclude some allocations made by native CUDA extensions,
drivers, graphics applications, and other processes. Periodic `nvidia-smi`
sampling can also miss very short spikes. Keep those limits with any reported
measurement; this profile does not impose a system-wide hard VRAM cap.

If the run runs out of memory, preserve the failing stage and logs, close
other GPU applications, and retry with one simpler object or a supplied image.
The official `512` route is already the lowest geometry resolution exposed by
this integration. Reducing the number of assets or output triangles does not
guarantee a lower peak for an individual decoder/export step. If that single
asset still cannot complete, further decoder or export changes are required;
there is no silent procedural replacement presented as neural output.

## Implementation references

- [Pinned TRELLIS.2 requirements](https://github.com/microsoft/TRELLIS.2/blob/75fbf0183001ed9876c8dbb35de6b68552ee08bd/README.md)
- [Pinned TRELLIS.2 pipeline and model staging](https://github.com/microsoft/TRELLIS.2/blob/75fbf0183001ed9876c8dbb35de6b68552ee08bd/trellis2/pipelines/trellis2_image_to_3d.py)
- [Diffusers memory and offloading documentation](https://huggingface.co/docs/diffusers/en/optimization/memory)
- [FLUX.1-schnell pipeline parameters](https://huggingface.co/docs/diffusers/en/api/pipelines/flux)
- [GPT-6.3 Astra API model](https://developers.openai.com/api/docs/models/gpt-6.3-astra)
- [GPT-Image-2.6 Flare API model](https://developers.openai.com/api/docs/models/gpt-image-2.6-flare)
- [OpenAI Images API](https://developers.openai.com/api/reference/resources/images/methods/generate)

These upstream capabilities informed the implementation. They do not establish
a measured 16 GB result for this repository.
