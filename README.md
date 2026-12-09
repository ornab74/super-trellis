# super-trellis

Open-source research and prototype tooling for AI-guided 3D game assets, generated Godot worlds, and cinematic neural user interfaces.

## Main entry point

**[Trellis Forge v18](forge/README.md)** — single-file Python TUI/CLI with official TRELLIS.2 inference adapters, optional Muse Glimmer planning, deterministic block/world generation, Godot project compilation, and optional real-engine screenshots/video capture.

Run on a supported workstation or GPU node:

```bash
python3 forge/trellis_forge.py --help
python3 forge/trellis_forge.py --home ~/trellis-forge tui
```

The repository intentionally does **not** contain pretrained model weights, secrets, or neural output passed off as validated. Upstream model downloads are separate, require SHA-256 verification and operator approval. Godot runtime and CUDA inference must be validated on your node. The generated Hayabusa reference PNG and packaged example output are available in the separately downloadable v18 release archive; the in-repository generator can reproduce the example project.

The repository root's GPL-3.0 license is preserved. The standalone Forge source also ships with its own [MIT license](forge/LICENSE).
