# super-trellis

Open-source research and prototype tooling for AI-guided 3D game assets, streamed Godot worlds, and cinematic neural user interfaces.

## New interactive GPU control center

From your local Linux or Chromebook terminal:

```bash
git clone https://github.com/ornab74/super-trellis.git
cd super-trellis
bash start.sh
```

The TUI asks for your GPU SSH target each session; it is **not written to
project files or GitHub**. Choose the Hayabusa demo, a custom playable world,
or an asset-only neural GLB collection. Inspect GPU status/logs, manage
Hugging Face login/logout, and recover results over SSH without local rsync.
The server remains headless and does not install a system boot daemon.

See [GPU TUI and private node setup](docs/REMOTE_ONE_COMMAND.md) and
[terminal menu code](scripts/trellis_tui.py).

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

The code and assets are an **engineering prototype**. The offline Python suite passed 19 tests, but official TRELLIS.2-4B GPU inference, photorealism, Godot runtime playback, and capture quality are **not** established by those tests. The included world geometry remains a procedural stand-in until actual neural models are generated and accepted.

No pretrained weights or credentials are committed. Operator-approved downloads use content hashes; keep tokens private and review third-party installers before running them.

The existing repository-root GPL-3.0 license remains intact. The standalone Forge source and related artifacts also include [their original MIT license](forge/LICENSE).
