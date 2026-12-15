# TRELLIS FORGE v18 — Neural Interface & Game World Foundry

**One primary Python file**: `trellis_forge.py` (Python 3.10+). A single CLI/TUI controls pinned model downloads, secure integrity verification, scene design, TRELLIS.2 image-to-3D, Godot scene compilation, model/asset binding, on-demand city blocks, interactive capability contracts, 3D neural menu construction, and real engine screenshot/video capture.

This is an **open-source experimental game-creation compiler**, not a pretrained end-to-end game foundation model or a measured AAA graphical breakthrough. The offline tests create synthetic worlds and never simulate TRELLIS inference. Actual model weights are **not bundled**. All neural geometry needs the operator's CUDA installation, the real pretrained weights, GPU inference and output receipts. Real screenshot/video needs Godot rendering with an actual graphics context (local desktop or functioning virtual display).

## Quickstart (DigitalOcean Ubuntu NVIDIA)

For a 16 GB NVIDIA card, use the experimental `--memory-profile 16gb` option
before the Forge subcommand, or choose it in the SSH launcher/TUI. It reduces
inference to 512 geometry and 1K textures, uses FLUX sequential CPU offloading,
and supports hosted OpenAI or deterministic planning. Start with the
[Colab T4 + GPT-6.3 Astra + GPT Image notebook](../docs/COLAB_T4.md), or see
[the 16 GB guide](../docs/16GB_VRAM.md) for other entry points.
The profile is implemented and covered by offline tests; a successful full
generation and export on an actual 16 GB GPU remains to be measured.

Choose a compatible 48 GB NVIDIA RTX 6000 Ada / L40S node for a mix of inference and graphics, or H100 80 GB if prioritizing inference and able to arrange separate GPU rendering. 48 GB can still OOM at ultra resolution—begin at draft or quality. Verify NVIDIA driver/CUDA, disk space, and system RAM. GPU use and downloads are paid for by the cloud provider.

```bash
# Upload/copy this package to your GPU node, unzip and enter its directory.
python3 trellis_forge.py --home ~/trellis-forge doctor
python3 trellis_forge.py --home ~/trellis-forge init
python3 trellis_forge.py --home ~/trellis-forge tui

# Explicitly approve reviewed third-party source/model installation.
python3 trellis_forge.py --home ~/trellis-forge checkout --approve
python3 trellis_forge.py --home ~/trellis-forge install-trellis --approve
python3 -m pip install huggingface_hub opencv-python-headless numpy
python3 trellis_forge.py --home ~/trellis-forge download trellis --approve
python3 trellis_forge.py --home ~/trellis-forge download flux --approve
python3 trellis_forge.py --home ~/trellis-forge download muse --approve
python3 trellis_forge.py --home ~/trellis-forge verify trellis
python3 trellis_forge.py --home ~/trellis-forge verify muse
python3 trellis_forge.py --home ~/trellis-forge godot-download --approve
python3 trellis_forge.py --home ~/trellis-forge llama-download --approve
```

No API token, SSH private key, or DigitalOcean credential should ever be pasted into this chat or included in the ZIP. The workstation's repository clones require explicit approval. The Hugging Face downloader resolves immutable repository commits, obtains published LFS SHA256 metadata for model weight files, hashes the actual downloads, and freezes a manifest; first-download publisher trust still applies. The pinned Muse GGUF and pinned llama.cpp CUDA runtime have additional expected SHA256 checks.

The official TRELLIS.2 inference runner uses Pillow internally because Microsoft's upstream API expects a PIL Image; our **in-house asset compiler, texture conversion and reference preparation have no Pillow dependency**.

## Run the first game/world

Without any model (contract/world test; placeholders are visibly marked):

```bash
python3 trellis_forge.py --home ~/trellis-forge one-shot \
  --prompt "A Hayabusa doing a burnout in rainy Times Square at midnight with a playable racing objective" \
  --planner deterministic
```

Full GPU flow after setup and testing:

```bash
python3 trellis_forge.py --home ~/trellis-forge one-shot \
  --prompt "A Hayabusa doing a burnout in rainy Times Square at midnight, with a driveable bike and cinematic neon menus" \
  --planner deterministic \
  --generate-assets --count 3 \
  --generate-menu-assets \
  --quality quality \
  --image ./hayabusa_reference.png \
  --capture 120 \
  --approve
```

This will **attempt** genuine FLUX image generation, TRELLIS.2 mesh generation for the chosen game objects, and three more TRELLIS.2 UI objects, one after another. A complete uninterrupted run depends on working GPU libraries and Godot graphics capture; individual failures retain logs and earlier output rather than falsely reporting completion.

World name for the Times Square preset: `times-square-midnight-burnout`, under `~/trellis-forge/worlds/`. It is **synthetic artistic geography**, not accurate Times Square geospatial reconstruction.

## 3D neural menus (new in v18)

The project launches into `godot/CinematicMenu.tscn`, which runs an animated, spatial 3D UI. There are **no default Godot Button / OptionButton / PanelContainer menus**. The core navigation includes:

- Projected mouse hover and clicking on world-space 3D artifacts.
- Keyboard arrows, Enter, and built-in gamepad directional/accept actions.
- A 3D portal, rotating selectors, item-focused animation, reflective stage, physical lighting, and 3D labels.
- Working Enter World action; Garage/World Atlas/Controls text inspection modes; Quit action.
- A clear `UNTRAINED UI FALLBACK` marker when a true generated portal is not installed.

**Neural object roles**: `portal`, `selector`, `emblem`. Each is generated with the same official TRELLIS.2 pipeline, but uses a specially designed 3D interface artifact prompt and independently stored image reference, GLB, SHA256 receipt and source lock. Higher quality uses the 1536 cascade and larger textures. These are not merely PNGs applied as buttons.

To add UI meshes to an existing world:

```bash
python3 trellis_forge.py --home ~/trellis-forge menu-generate \
  --world ~/trellis-forge/worlds/times-square-midnight-burnout \
  --quality quality --count 3 --approve

python3 trellis_forge.py menu-audit \
  --world ~/trellis-forge/worlds/times-square-midnight-burnout
```

Or bind an existing reviewed GLB without claiming it was generated by TRELLIS:

```bash
python3 trellis_forge.py menu-bind --world ~/trellis-forge/worlds/times-square-midnight-burnout \
  --role portal --glb /path/to/a_menu_model.glb
```

### Rendering the interface

```bash
python3 trellis_forge.py --home ~/trellis-forge menu-capture \
  --world ~/trellis-forge/worlds/times-square-midnight-burnout \
  --frames 120 --fps 30
```

The command creates `interface_screenshot.png` and (with FFmpeg) `interface_video.mp4` from **actual Godot rendering frames**. If no working graphics display or driver is available, it errors; it never substitutes a generated image and calls it a screenshot. For gameplay capture, use `capture` instead. The command-line scene bypasses the menu for game captures to preserve unattended demo recording.

## Universal gameplay interface

Instead of treating every asset as a static prop, a bounded JSON blueprint chooses a controller type and a set of permitted capabilities. The runtime implements a mapping for walking/running/jumping, vehicles, aircraft, watercraft, interaction, opening, collecting, operating, conversation trigger, damage, repair, and mission objectives. These are **generic controller archetypes**, not complete simulation for every possible game verb. Unsupported requested abilities are preserved in a diagnostic report rather than executed as untrusted model-generated scripts.

The plan and blueprint from Muse Glimmer 30B are parsed as strictly validated JSON. They cannot emit arbitrary GDScript, shell commands, direct filesystem paths, or arbitrary networking. The Muse server binds to `127.0.0.1`; do not expose it or the world-cell endpoint publicly without an authenticated gateway.

On-demand region generation:

```bash
python3 trellis_forge.py serve-cells \
  --world ~/trellis-forge/worlds/times-square-midnight-burnout \
  --planner deterministic --port 8877
```

This is a **deterministic tile service** and bounded Muse planner override, not a planetary world model. The playable world uses procedural geometry and generated/installed GLBs when available; it does not guarantee faithful real-world geography, interiors, traffic simulation, generative script authoring, or 2030-quality visuals.

## Model/runtime provenance and quality

- Official TRELLIS.2 GitHub code pinned to `75fbf0183001ed9876c8dbb35de6b68552ee08bd`.
- Official weights `microsoft/TRELLIS.2-4B`; local frozen model revisions and downloaded LFS SHA256.
- Muse `meta-models/Muse-Glimmer-30B-GGUF` file `Muse-Glimmer-30B-KQuant-17GB-Q4_K_M.gguf`; expected publisher SHA256 `4cc57c0f51040a226e5a72cc47b7613f7772950e460a665f7083de89f183f60e`.
- `llama.cpp` b12821 Ubuntu CUDA 12.8 release archive pinned to `a22fa9eef05be8d05de3b6661535e22c0c6d819fb45d21cb13996db285d41941`.
- Godot 4.7.2 stable fetched from the official GitHub release and verified against its published asset digest when available.
- FLUX.1-schnell image reference model. Separate generation process releases memory before TRELLIS.2 runs.
- GLB WebP PBR maps are copied into a separate PNG-compatible version (no PIL); the original is preserved and hashes remain distinguishable. Metallic/roughness values are not flattened.
- TRELLIS output receipts are **local, operator-controlled receipts**, not signed remote attestation. A verified digest establishes file integrity, not image fidelity or model originality.

## Tests / evidence

```bash
python3 trellis_forge.py --home ~/trellis-forge test
python3 trellis_forge.py --home ~/trellis-forge world --prompt "A flight game over a coastal town"
python3 trellis_forge.py --home ~/trellis-forge doctor
```

The development container executed **19 CPU/offline regression checks**, a one-shot (no GPU) Times Square world build, and zip integrity checks. The tests cover universal blueprint archetypes, block generation, unsupported capability rejection, source integrity, menu scene and input structure, menu GLB binding, fake TRELLIS receipt rejection, and synthetic WebP-to-PNG material conversion. They do not prove GPU inference or Godot GDScript rendering/runtime compatibility. `godot-validate` performs a real Godot import/syntax check on your node once it is installed.

**Unverified in this environment:** real TRELLIS.2-4B inference, FLUX inference, 1536 quality/latency, live Muse generation, visual UI quality, GPU rendering FPS, arcade controller feel, Godot screenshot capture, and large-scale geographic accuracy.

## Terms

Source released under MIT in `LICENSE`. Model weights, binary tools and source code from Microsoft, Meta, Black Forest Labs, Godot and ggml-org remain subject to their own licenses and terms; they are fetched separately and are not redistributed in this ZIP. Keep a reviewed asset library and proper licensing for landmarks, logos, music, and art used in distributed games.
