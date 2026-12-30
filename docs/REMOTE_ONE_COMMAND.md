# TRELLIS FORGE — one command from your laptop

**Using a 16 GB NVIDIA card?** Add `--memory-profile 16gb`, or start the terminal
UI with `bash start.sh --memory-profile 16gb`. The reduced profile uses draft
512 geometry, 1K textures, CPU offloading, and hosted OpenAI or deterministic planning. Begin
with `--mode assets --assets 1`. Read the [16 GB guide](16GB_VRAM.md) for system
RAM needs, unsupported Muse workflows, and the pending GPU validation. The
larger defaults described below use the `standard` profile.

Run this **on your local Linux machine / Chromebook `penguin` terminal**, **not**
on the GPU server. Replace `YOUR_WORKING_USERNAME` with the login that worked.
The IP shown is the server address the operator supplied.

```bash
bash -lc 'set -euo pipefail; R="$HOME/super-trellis"; if [ -d "$R/.git" ]; then git -C "$R" fetch origin main && git -C "$R" checkout --detach origin/main; else git clone https://github.com/ornab74/super-trellis.git "$R"; fi; bash "$R/scripts/run-everything.sh" --ssh YOUR_WORKING_USERNAME@YOUR_GPU_HOST --planner muse --quality quality --assets 3 --frames 180 --out "$HOME/Trellis-Results"'
```

This performs an **expensive, authorized setup** on the user's own DigitalOcean GPU
node. It may download multiple large repositories/model files. It expects an
Ubuntu 24.04 x86_64 server, the NVIDIA driver and CUDA **toolkit (nvcc)**
installed, at least 24 GB GPU VRAM for the standard profile (more recommended), sufficient RAM/disk,
a working passwordless sudo or root account on the node, and SSH key-based
access from the local terminal. It does not provision or bill a Droplet itself.

**What the remote script does:** verify hardware; check out the exact Forge
revision; install system packages; SHA256-check a pinned Miniforge installer;
activate Conda; obtain official pinned TRELLIS.2 source; install CUDA extensions;
download and verify TRELLIS.2 and FLUX weights using LFS SHA256 and lockfiles;
optionally download and verify pinned Muse Glimmer 30B GGUF plus llama.cpp;
start Muse on 127.0.0.1, wait for the local API; generate a game blueprint;
stop Muse before neural asset inference; generate 3 world GLBs and 3 TRELLIS.2
menu GLBs; build a Godot project; perform actual Godot import checks; attempt
real rendered game/menu PNG + MP4 capture; package project; write receipts,
logs and a SHA256 transfer manifest; copy back outputs via streamed tar over SSH (no rsync);
verify local SHA256 after transfer.

**Where the files appear:** `~/Trellis-Results/tx-YYYYMMDD-HHMMSS-hash/`
contains `captures/<world-name>/screenshot.png`, `playthrough.mp4`,
`captures/<world-name>/neural-interface/interface_screenshot.png`,
`interface_video.mp4`, `worlds/<world-name>/godot/` (editable project),
`worlds/<world-name>.zip` (packaged project), `logs/`, and `STATUS.json`.

For higher model quality choose `--quality ultra` (may exceed 48GB VRAM).
For a more reliable first pipeline test choose `--planner deterministic` (skips
Muse model download and planning; still does TRELLIS.2 + FLUX). `--frames 90`
reduces capture size; `--all-frames` copies individual PNG frames too.

If you're already configured and model hashes validate, add `--skip-setup`.
Use `--dry-run` to inspect the local launch command before connecting.

**Failure behavior:** a failed neural inference is *not* replaced with a
procedural model claiming to be neural. An unavailable renderer does not
produce fake screenshots. The launcher still pulls available project files,
error stage, and logs on failure. Do not interpret the code path as guaranteed
AAA/photorealistic results. Performance and visual quality need real runs on
the chosen GPU and engine, which are not executed in this environment.

**Security notes:** Local SSH private keys never leave the client. SSH host key
verification uses your existing `known_hosts`. The remote worker does not
publish model APIs on public interfaces. Miniforge uses pinned publisher SHA256;
TRELLIS source is checked to a fixed Git commit; model LFS files are checked
against publisher digests, and both the Godot and llama.cpp downloaders verify
pinned or published checksums. **The official TRELLIS setup.sh still installs
third-party Python/CUDA packages and fetches some dependency repositories whose
individual commits are not all locked**; review before running it on a
sensitive machine. A SHA256 digest proves byte consistency, not trustworthiness.

If the laptop lacks dependencies: `sudo apt-get update && sudo apt-get install
-y git openssh-client python3 tar`. The GPU node also requires a matching
CUDA toolkit (often installed on a GPU image, but check `nvcc --version`).

## Recovering from interrupted CUDA dependency installation

The installer is resumable: if the `trellis2` Conda environment exists but a previous
run failed at `flash-attn`, rerunning the same launcher repairs that environment.
FlashAttention 2.7.3 is installed *after* PyTorch 2.6.0+cu124 with
`python -m pip install 'flash-attn==2.7.3' --no-build-isolation` and `MAX_JOBS=4`.
The installer records an upstream-commit-specific completion marker only after
CUDA extensions and imports succeed. A Conda environment merely existing is not
considered proof of installation. If nvcc 12.4 is missing, it attempts to install
the CUDA 12.4.1 toolkit and compiler plus nvcc 12.4.131 from NVIDIA's CUDA 12.4.1 Conda label, then verifies nvcc is CUDA 12.4.

The warning about pip running as root is separate from `flash-attn`'s build
isolation error. Using a dedicated Conda environment avoids changing system
Python packages, although running the script as an unprivileged GPU-node user
with passwordless `sudo` for initial apt setup is preferable.

**Limits:** Build scripts and pretrained models are downloaded from upstream;
CUDA, driver, Hugging Face terms/access, engine rendering and actual inference
are still dependent on the GPU node and must be verified from the resulting logs.

### CUDAARCHS_BACKUP unbound variable during Conda package installation

Conda CUDA activation/deactivation hooks may read unset backup variables under strict Bash nounset. The launcher disables nounset only while invoking Conda and restores it after each operation. The CUDA versioned channel and explicit compiler/nvcc pins avoid accidentally installing a CUDA 13.3 compiler alongside PyTorch cu124. Existing Conda environments are reused; full GPU generation and rendering still need real node validation.

### CUDA runtime headers missing in nvdiffrast extension build

For Conda-provided CUDA, nvcc can exist even when its runtime headers are not
on the compiler's search path. NVIDIA packages put cuda_runtime.h under
$CONDA_PREFIX/targets/x86_64-linux/include instead of $CUDA_HOME/include.
The worker now checks the exact header and exports CUDA_INC_PATH, CPATH,
C_INCLUDE_PATH and CPLUS_INCLUDE_PATH for CUDA and host C++ compiler builds.
If the development runtime is absent or mismatched, it pins cudart-dev and
cudart 12.4.127 from NVIDIA's CUDA 12.4.1 label. A real nvcc preprocess
probe must pass before nvdiffrast is built.

CUDA 12.4 supports GCC up to major version 13. A Conda GCC 15 toolchain is
not compatible; the worker searches for GCC/G++ 13, 12 or 11 and exports
CC, CXX and NVCC_CCBIN. Install gcc-13 and g++-13 if no compatible compiler
exists. This does not disable NVIDIA's version checking.

Interrupted upstream builds leave /tmp/extensions/nvdiffrast populated. The
launcher will verify the original Git remote, the pinned nvdiffrast commit,
and absence of modified tracked files, then reinstall from that checkout
instead of executing a failing duplicate git clone. Other extension origins
are similarly checked. No directories are blindly removed.

These are offline-tested installer improvements, not evidence that a real
H100 CUDA extension build or Godot runtime capture has completed.

### CUDA compiler defaulted to GCC 15 despite CC=/usr/bin/gcc-13

NVCC's standalone preprocessor probe previously relied on the CC and
NVCC_CCBIN environment variables, but CUDA 12.4 may still use the Conda GCC 15
toolchain by default. The worker now validates the GCC and G++ major versions,
sets CC/CXX/CUDAHOSTCXX/NVCC_CCBIN consistently and passes
`-ccbin "$CUDA_GCC"` explicitly to the header preflight. PyTorch's extension
compiler in the same shell receives CC, causing its emitted nvcc commands to
use `-ccbin /usr/bin/gcc-13`. We do not use
`--allow-unsupported-compiler`. No reinstall of CUDA 12.4 or FlashAttention
should be necessary. The result must still be validated on the GPU node.


### Mixed CUDA 13.x cuBLAS and cuSOLVER headers break nvdiffrast

The H100 run encountered undefined cudaEmulationStrategy types in cublas_api.h
and cusolverDn.h despite CUDA 12.4 nvcc/GCC 13/FlashAttention succeeding.
Earlier unconstrained Conda CUDA packages left newer CUDA 13.x development
headers in the CUDA 12.4 environment. The worker now audits and pins matching
NVIDIA cuda-12.4.1 packages (libcublas 12.4.5.8, libcusolver 11.6.1.9,
libcusparse 12.3.1.170, libcufft 11.2.1.3, libcurand 10.3.5.147 and their
-dev packages). After repair it validates all versions and compiles a C++
header probe before retrying the nvdiffrast build. It does not replace the
system driver, and full H100 neural inference remains unverified.

## First-time Hugging Face model access (FLUX.1-schnell)

The first image-generation model may return **HTTP 401** even when the public
TRELLIS.2 model downloaded successfully. This is not a CUDA error.

1. Sign in to your own account and accept the access conditions at
   https://huggingface.co/black-forest-labs/FLUX.1-schnell . This step cannot
   be automated or approved by the launcher. Some other models, including Meta
   DINOv3 variants, have separate approval requirements.
2. From the **local Chromebook**, pass **`--hf-login`** to the normal launcher:

   ```bash
   git -C "$HOME/trellis/super-trellis" pull --ff-only origin main && \
   bash "$HOME/trellis/super-trellis/scripts/run-everything.sh" \
     --ssh root@YOUR_GPU_HOST --hf-login \
     --planner muse --quality quality --assets 3 --frames 180 \
     --out "$HOME/trellis/Trellis-Results"
   ```

   SSH allocates a terminal to run `hf auth login` on the GPU node. Follow the
   browser/device instructions it prints. The token is retained by Hugging Face
   under `~/trellis-forge/huggingface-cache` on the node with private permissions;
   it is not included in the local results transfer, output manifest, Git history,
   script args or remote stdout. Do not send a token to anyone or paste it into
   the chat. Accepting the website conditions is distinct from login.
3. Once authorized, the same launcher continues with its verified model setup,
   TRELLIS.2 and Godot run. On future runs omit `--hf-login`, unless you need
   to switch account or refresh access.

The worker checks a small FLUX scheduler file using `token=True` before
attempting the much larger FLUX snapshot download. If access is still denied,
it reports the missing authorization, keeps existing TRELLIS model downloads,
and transfers its failure report home over SSH.

### Model verification reports extra/missing files with every weight hash passing

Some model repositories legitimately include hidden `.gitattributes` files,
which are recorded in the pinned Hugging Face snapshot lock. The previous
file-list enumerator incorrectly excluded all dotfiles and reported
`extra/missing model files` even when every locked SHA-256 passed. The
verifier now includes hidden model files and excludes only Hugging Face's
transient top-level `.cache` directory. It still rejects corrupt or missing
locked files, unexpected files and symlinks. Failed `verify` commands now
exit nonzero instead of allowing a model-inference run to proceed. Existing
model weights and lockfiles can be reused without re-download.


---

# Trellis Forge v21 — Interactive GPU TUI

Start from your Chromebook terminal:

    cd ~/trellis/super-trellis && git pull --ff-only origin main && bash start.sh

The TUI asks for your SSH username and node hostname/address **in memory**.
It does not write the node address to repository files, Git commits or config.
The address you entered exists only during this TUI process.

Menu: Set SSH node, Check GPU, Hayabusa demo, custom playable world,
unique neural asset collection, settings, Hugging Face login/logout, node logs,
and local results. Settings include Muse or deterministic planning, geometry
quality, neural asset count, capture frames, and skip/reuse GPU setup.

A full demo/world uses the verified reference image, FLUX for additional
reference images, Microsoft TRELLIS.2 for trained geometry, optional Muse
planning, and Godot capture. The asset-collection mode runs FLUX then TRELLIS
for each variant, writes a GLB and training provenance receipt, and transfers
an asset ZIP without constructing a Godot world.

For a fresh GPU node, leave skip-setup OFF. Once dependencies and weights are
installed and verified, toggle skip-setup ON to reuse those models. Rebuilding
or destroying a GPU server is different from rebooting one; a reboot alone
usually retains the node's IP and disk contents.

The Hugging Face account must independently accept any gated model terms.
The TUI's logout removes cached credentials on that GPU node, but does not
revoke the token; revoke it separately in your Hugging Face account settings.

Transfer is performed using streamed TAR over SSH. No laptop rsync is needed.
Results are stored at ~/trellis/Trellis-Results on the Chromebook, not GitHub.
The 3D inference/graphics behavior still needs validation on the actual GPU.

## New/rebuilt GPU node: SSH host key verification

The TUI's **Check SSH + GPU** action now opens a temporary interactive
SSH connection with `StrictHostKeyChecking=ask` (not disabled), so first
contact can prompt for a host fingerprint. Compare the displayed ED25519
fingerprint with the machine's actual key using the hosting provider's
out-of-band console, for example
`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`.

If SSH reports a changed key, first verify the server really was rebuilt
or replaced. Then, on the **local Chromebook**, remove only that host's
outdated entry with `ssh-keygen -R <HOST>` and reconnect interactively.
Do not use `StrictHostKeyChecking=no` or accept fingerprints blindly.
Remote SSH host and account are kept in session memory only and never
committed to source control.

### CUDA 12.4 runtime headers available in NVIDIA vs. conda-forge layouts

NVIDIA's pinned CUDA 12.4.1 Conda packages install `cuda_runtime.h` in `$CONDA_PREFIX/include`, while conda-forge CUDA packages may use `$CONDA_PREFIX/targets/x86_64-linux/include`. Forge now detects either layout, avoiding unnecessary reinstalls on a fresh H200. When neither location has the header, it repairs the pinned 12.4.127 developer package and can force-reinstall only if necessary. The header path is still checked by nvcc and the C++ compiler before CUDA-extension builds. GPU and Godot runs remain unverified until executed on the node.

### Model download exits without progress (including Python exit 120)

Model acquisition now uses a separate ordinary node-side log for each model
and unbuffered Python stdout/stderr. The foreground launcher streams that log
over SSH and reports the exact model stage and exit code; the logs are also
included in the normal results archive. Check the latest
`~/trellis-forge/logs/tx-*-download-*.log` from a second SSH terminal. Python
exit 120 can indicate a standard-stream flush error, but it is not definitive
evidence of an SSH fault. A fresh node needs setup enabled until its model
locks exist. The worker preserves already downloaded bytes and continues to
require publisher hashes. No node address or credentials are stored in source.


### Muse blueprint validation and bounded local repair

GPU/DFlash throughput does not guarantee a valid game blueprint. For
recoverable, well-typed output differences, Forge now normalizes static
prop collider dimensions into the engine's 0.15..30 m per-axis limits
(original dimensions must be positive and no larger than 300 m). The mesh
itself and player actor dimensions are not silently changed. A named
target on a cumulative-distance reach objective is cleared and the
displayed objective is made consistent with the current Godot distance
trigger (55 m times the one-based objective index). Other interactions
are not invented or rewritten. The schema and semantic checks still run
after repair; invalid actor geometry, unsupported actions, missing or
incompatible targets, duplicate JSON keys, non-finite values and truncated
completions are not accepted. Each attempt's final JSON, actual reported
metrics, repairs and accepted/rejected status are retained in the generated
world's muse_blueprint_audit.json; separate reasoning content is excluded.
The normal SSH results transfer includes the receipt. No node addresses or
credentials are committed. The focused offline Muse suite has 13 tests,
including a fixture reproducing oversized static props and named reach
targets; GPU generation and Godot rendering must still be validated on the
actual node.


### DINOv3 image-conditioning model: pinned licensed distribution

The original TRELLIS.2 pipeline requests `facebook/dinov3-vitl16-pretrain-lvd1689m`.
The approved installer obtains its weights from the operator-selected public
`kryveil/dinov3-vitl16-pretrain-lvd1689m` redistribution at immutable revision
`0658766cb92e89327fc31e799debb4655a7a9a6f`. The 1,212,559,808-byte
`model.safetensors` must match SHA-256
`dcb2e45127cccbf1601e5f42fef165eea275c8e5213197e8dcf3f48822718179`.
The digest is corroborated by the mirror's published LFS pointer and public
LocalAI/LiteReality reports; the gated Meta original was not directly inspected.
The full canonical JSON config is also pinned to SHA-256
`135ecd23e34a70b6fbed8b083fdecb319b7e3a54e3d849258bbe4ddcf1783bb5`.
Only config.json, model.safetensors and LICENSE.md are installed. The
[DINOv3 license](https://github.com/facebookresearch/dinov3/blob/main/LICENSE.md)
permits redistribution under its terms and remains applicable to all use.
Do not use these weights if those terms cannot be satisfied.

The pinned upstream extractor expects Transformers 4.x's direct encoder layer list.
Newer Transformers 5.x nests the encoder under model.model.layer. Forge installs
an in-process compatibility method for either layout (and both rotary embedding
names), keeping the original pre-affine feature normalization and unchanged
checkpoint bytes. Every launcher run performs real CUDA feature extraction at
512 and 1024 pixels (512 only in the `16gb` memory profile) and checks the tensor shape and finite values before Muse
planning. Unsupported model layouts fail early; no Transformers downgrade or
upstream source edits are necessary. See https://github.com/microsoft/TRELLIS.2/issues/147.

Cached files are reverified even with Skip setup enabled. Any mismatched
weight size/digest, altered config, missing license, extra file or symlink
stops execution. The official TRELLIS checkout and its model snapshot remain
unchanged: a temporary local pipeline configuration changes only the original
DINOv3 model-name field to the verified directory. Actual generation receipts
include the image encoder provenance. BRIA RMBG-2.0 is the original upstream
dependency; the current Forge workflow uses the pinned public BiRefNet ONNX
preprocessing described below instead. No gated repository credentials or node
addresses are stored in this repository.

Sources:
- https://huggingface.co/kryveil/dinov3-vitl16-pretrain-lvd1689m/commit/0658766cb92e89327fc31e799debb4655a7a9a6f
- https://huggingface.co/LocalAI-io/dinov3-vitl16-pretrain-lvd1689m-GGUF/blob/main/README.md
- https://github.com/LiteReality/LiteReality-Agent/blob/main/deploy/modal/trellis/README.md


### Public BiRefNet ONNX background removal (no BRIA access request)

The original upstream TRELLIS config requests gated BRIA RMBG-2.0, which
requires separate authorization. Microsoft's official hosted TRELLIS.2 demo
uses public ZhengPeng7/BiRefNet for the same preprocessing purpose. Forge uses
the MIT-labeled public ONNX conversion rather than BRIA mirror code or
unreviewed custom Python. This is a different background-removal model, not a
claim of identical BRIA weights. The geometry and texture checkpoints,
DINOv3 pin, and Muse DFlash setup remain unchanged.

Only `onnx/model.onnx` is downloaded, from
`onnx-community/BiRefNet-ONNX` revision
`8a33de56c04d57fa8411d9b3760682797dd4568c`. Its published LFS size is
972,666,916 bytes and SHA-256 is
`58f621f00f5d756097615970a88a791584600dcf7c45b18a0a6267535a1ebd3c`.
Changed bytes, extra files, and symlinks fail closed. The inference-only
Microsoft ONNX Runtime GPU 1.20.2 Linux x64 CPython 3.10 wheel is installed in
a separate tools directory from the exact PyPI URL and pinned SHA-256
`dfba508f110ec062dedfd3032e6eee8cde325026e9d7c5792884e8b9d4ebb9c3`.
It uses the existing CUDA 12/cuDNN 9 PyTorch libraries where possible.
The masking CLI discovers NVIDIA wheel libraries (including split cuDNN 9
libraries such as libcudnn_adv.so.9) in the active Python environment and
re-execs once with a process-local LD_LIBRARY_PATH before importing torch
or ONNX Runtime. Existing wheel directories take precedence, with Conda
runtime directories as additional candidates; link-only CUDA stubs are
excluded. No global linker or shell configuration is modified.
The separate process does not upgrade or reinstall existing Conda packages.
If the CUDA provider fails, the same pinned ONNX graph may run only the
background-removal mask on CPU, explicitly reported in the receipt.
The GPU requirements for Muse and TRELLIS are unchanged.

Every launch, including Skip setup, runs a real mask preflight on the
bundled reference image before Muse planning. The PNG and receipt are saved
in the logs. Each inference subprocess produces a validated transparent PNG
or preserves an existing usable source alpha channel. The temporary local
TRELLIS config registers a fail-closed pre-masked adapter, so the original
BRIA model is not instantiated and no remote model Python is downloaded.
Receipts record the original and masked image hashes, model pin and provider.
The six new offline tests use synthetic fixtures, not actual model inference;
the target-node preflight verifies the live model/runtime combination.

Sources:
- https://huggingface.co/spaces/microsoft/TRELLIS.2/blob/main/trellis2/pipelines/rembg/BiRefNet.py
- https://huggingface.co/onnx-community/BiRefNet-ONNX/commit/8a33de56c04d57fa8411d9b3760682797dd4568c
- https://huggingface.co/onnx-community/BiRefNet-ONNX/raw/main/onnx/model.onnx
- https://pypi.org/project/onnxruntime-gpu/1.20.2/
- https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html


### Render-only recovery and bounded Muse diagnosis

Godot scripts are explicitly checked with --check-only after import. Render
logs are monitored for script errors and frame counts. Gameplay and menu
captures explicitly select their respective scenes. Existing captures and
changed generated scripts are backed up rather than discarded.

With the Muse planner selected, a failed validation or render invokes the
pinned local Muse model for a constrained JSON diagnosis. Only a reviewed
template refresh is allowed automatically; unknown failures stop for review.
One repair retry per failed stage is allowed. The model cannot execute code
or shell commands. The original world and neural GLBs are preserved.

Stop any previous capture before using TUI option **r: Resume world render**.
Supply the existing world slug, or run the launcher directly:

    bash scripts/run-everything.sh --ssh USER@HOST --mode resume --prompt neon-burnout-midnight-times-square --skip-setup --frames 180

Resume skips all neural generation, validates scripts and assets, records
captures, packages, and transfers results. The OpenGL compatibility renderer
is unchanged; GPU-accelerated Godot rendering is a separate task.


### Visual presentation recovery (existing GLBs)

The initial H200 demo generated real neural meshes, but the captured bike
became tiny and the scene was underlit. New generated scripts recursively
measure actual imported mesh bounds, fit the visual uniformly to planned
dimensions, align elongated vehicle axes, center and ground the visual,
and frame the camera relative to the actor rather than smoothing its
world position. Imported textures and GLB bytes are unchanged. Imported
asset failures and undersized/off-screen projected hero bounds abort
capture instead of silently producing misleading screenshots. The
capture receipt reports first/middle/last projected hero size samples.
This is a geometric gate, not an occlusion or image-quality detector.

Lighting and road materials are adjusted for readability, and the 3D
menu retains its animated turning selectors with larger fitted models.
The same **R — Resume world render** action upgrades an existing project
with the new script (including asset_fit.gd), preserving old captures and
backing up changed scripts. No neural regeneration is required. Buildings
are still procedural; the model's front/back orientation, artistic fidelity,
and live rendering of the new revision must be inspected.


### Stage 1 street-scene upgrade and motorcycle motion

Render-only recovery adds a procedural urban street kit to vehicle,
neon-city and industrial worlds: asphalt grain, paired lane dividers,
road edges, stop bars, zebra crossings, sidewalks, curbs, streetlamp
geometry and limited actual lights, stop signs and two timed signalized
intersections along the central route. Existing buildings receive batched
lit/unlit windows, trim and road-facing storefronts. These additions are
procedural, not neural architecture. Signals are visual and do not enforce
traffic laws or implement traffic AI. Rain moves during playback; the
preview uses simulation time, lane correction and smoothed vehicle lean.

The optional wheel adapter requires unique imported Node3D names FrontSteer,
FrontWheel, RearWheel (case-insensitive, underscores allowed), with FrontWheel
below FrontSteer and RearWheel outside that hierarchy. Optional Handlebar
can be below FrontSteer or an independent pivot. Axles must be authored at
correct pivots with local +X axle and +Y steering axis. Optional
forge_radius_m metadata overrides the nominal radius. The adapter rotates
authored joints using traveled distance and burnout slip, and reports
whether a compatible rig is available. A fused TRELLIS mesh requires
segmented and pivoted parts; no synthetic wheels are overlaid on the intact
neural mesh. Review FORGE_WHEEL_RIG in the capture log and receipt.

Use **R — Resume world render** to upgrade an existing project. Existing
GLBs and prior captures are preserved; scripts are backed up. New GDScript
and visual quality require live Godot validation.


### Stage 1 advanced neural vehicle demo (separate variant)

Choose **A — Advanced neural demo** in the TUI, enter the original
completed vehicle-world slug, select quality (Ultra by default) and explicitly
approve additional GPU generation. Existing CUDA and pinned model weights are
reused. The original world and motorcycle GLB are not modified.

The separate variant is named `<source>-adv-<quality>`. Repeat **A** with
the same source, quality and planner to reuse completed, SHA-256-checked
asset checkpoints. Choose the deterministic planner in Settings to use the
reviewed fixed art briefs instead of recalling Muse.

Muse runs three schema-validated planning passes (art direction, asset
production, motion direction) and a subsequent technical QA pass. No generated
code is executed. The fixed first pack has three whole-building archetypes,
stop sign, streetlamp, signal housing, and four motorcycle parts. FLUX also
generates diffuse asphalt and sidewalk material images; missing original
world entities receive their own neural meshes (maximum six). Generated
buildings replace procedural boxes in the advanced variant. Collision volumes,
road substrate, placement, road markings, light emitters, and animation
remain authored engine logic, not neural assets. Archetypes are reused rather
than independently generating every building in a city.

The Ultra profile uses 1536 cascade / 4096 textures for the chassis and
building archetypes; repeated props and wheel/fork/handlebar parts use bounded
1024/2048 settings. Repeated buildings have a lower triangle budget for runtime
performance. Captures use 1920x1080 in the existing compatibility renderer.
Headless hardware-accelerated graphics is not yet validated.

The original motorcycle is still the first player. A second experimental
modular motorcycle is assembled from independently generated chassis, wheel,
fork and handlebar meshes with real steering, axle pivots, lean and burnout
slip. It is not segmentation or skeletal rigging of the original Busa.
Switch actors with Tab/Y. The launcher captures the original hero and a
separate `rigged-preview` clip with actual wheel-roll samples. Model
proportions, assembly gaps, visual fidelity and gameplay still require review.
The new stage requires on-node Godot and GPU validation.

Direct launcher:

```bash
bash scripts/run-everything.sh --ssh USER@HOST --mode advanced \
  --prompt neon-burnout-midnight-times-square --quality ultra \
  --planner muse --skip-setup --frames 180
```

After neural generation has succeeded, **R** can render the advanced slug
again without generation. For partially generated advanced worlds, use **A**
with the original source slug to resume from verified checkpoints.


Advanced planning recovery: accepted art and asset planning audits are reused after an interrupted run. The animation director selects a reviewed motion preset (balanced, cinematic or sport), with a recorded balanced fallback if that optional tuning pass fails. Existing generation checkpoints and the original world are unchanged.


### Local history and updater

H enables or unlocks the optional history vault at `~/.local/share/trellis-forge/history.sqlite3`. Install `python3-cryptography` from the local distribution if needed. Records are encrypted and authenticated with AES-256-GCM and a scrypt-derived key; SQLite schema, salt and ciphertext length remain visible. This is not SQLCipher full-database encryption. No password, key file or HF token is stored as a history field. Never include credentials in prompts. Existing plaintext result logs and SSH config remain outside this vault. Replaying a saved run requires explicit RUN approval. Clearing history removes records, not backups or separate logs. U checks the official origin, local clean main branch and ancestry, displays incoming commits, and applies only a confirmed fast-forward. It exits rather than running mixed versions. Reopen with `bash start.sh`. Do not launch a new remote job while another one is active.


### Muse Agent Studio (G)

The new G workflow is a separate interactive asset lab; the working A demo and its checkpoints remain unchanged. Muse selects object IDs, categories, unique visual-part allocation, component graphs, movement drivers and actual light emitters. It generates and audits neural meshes/material images using the pinned workers, creates an editable Godot project through reviewed scripts, captures three real viewport samples per asset, verifies joint motion and light-state transitions, and asks the pinned Muse perception encoder for a bounded visual repair. See [Agent Studio](MUSE_AGENT_STUDIO.md) for profiles, controls, resumption and honest limits. Select reasoning profile with Settings > 6. W lists existing game world names without generation. Do not launch a new job until older un-locked jobs have finished; new launchers serialize the shared GPU workspace.


V — Visual world review: create a separate `-qa` copy of a completed advanced neural world, inspect actual gameplay/rig screenshots, and permit at most two reviewed camera/lighting changes. The original world is preserved. See [Muse Agent Studio](MUSE_AGENT_STUDIO.md#visual-world-refinement-v). This new workflow requires live vision and Godot validation.
