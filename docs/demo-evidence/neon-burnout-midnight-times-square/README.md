# First end-to-end H200 demo: Neon Burnout Midnight Times Square

**December 9, 2026 — Stage 1 technical milestone.** A single NVIDIA H200 ran Muse Glimmer with DFlash, FLUX.1-schnell, BiRefNet ONNX, DINOv3 and TRELLIS.2-4B, then compiled a Godot prototype and rendered its gameplay and animated 3D menu. The initial capture encountered GDScript errors; the render-only recovery reused the six generated models and completed successfully.

- Generation revision: [3f0399b](https://github.com/ornab74/super-trellis/commit/3f0399bd834351d52f536fac86e7fef64b57676b2407b825235a51be0140b1b7)
- Rendering/recovery revision: [82b380c](https://github.com/ornab74/super-trellis/commit/82b380c6b0217769e96427e3254e033208b773290c46c1b507e3af7c5305dc5b)
- Successful recovery run: `tx-20261209-181722-732e01da`

## Actual gameplay capture — first pass

![Actual Godot gameplay capture, before camera and lighting improvements](gameplay-preview.webp)

*640 × 360 WebP preview derived from the operator-shared 1600 × 900 gameplay screenshot. No generated illustration or visual retouching. The imported bike is tiny and the environment is too dark; the buildings are procedural block geometry. This is evidence of a running prototype, not a polished recreation of Times Square.*

## Animated neural 3D interface

The Godot menu rendered 180 frames at 30 FPS using a neural portal, rotating selector and emblem. These are actual textured 3D mesh assets placed in a world-space interface, not generated screenshots masquerading as a UI. The operator reported that the menu's rotating animation looked especially promising, although the models needed larger presentation scale.

The original interface screenshot and video are not yet included in this evidence directory; their recorded SHA-256 digests are provided in [capture-sha256.txt](capture-sha256.txt) for later verification and publication. Original gameplay PNG/MP4 are also pending. The source repository includes the earlier procedural example, which should not be confused with this generated run.

## Measured results

| Generated asset | Triangles after engine conversion | TRELLIS time | Raw GLB bytes |
|---|---:|---:|---:|
| Motorcycle | 298,376 | 182.80 s | 14,224,416 |
| Garage entrance | 295,635 | 170.82 s | 11,487,736 |
| Neon shrine | 287,611 | 174.39 s | 10,379,380 |
| Menu portal | 192,362 | 134.22 s | 10,679,500 |
| Menu selector | 192,361 | 132.56 s | 10,685,936 |
| Menu emblem | 195,748 | 139.92 s | 8,505,020 |
| **Total** | **1,462,093** | **934.71 s (15m 35s)** | **65,961,988** |

Average TRELLIS inference: **155.79 seconds per asset** (six assets; excludes separate FLUX and world/capture processing). Each used the 1024 cascade and 2048 texture size. Peak observed Muse throughput: **201.12 tokens/s** during blueprint generation. Both DINOv3 CUDA feature checks passed; BiRefNet CUDA inference was verified by the run's logs.

| Delivery milestone | Operator-reported outcome |
|---|---|
| Generated neural meshes | 3 world assets + 3 menu assets |
| World | 25 initial cells, 4 entities |
| Actual Godot gameplay capture | 180 frames, 1600 × 900, 30 FPS (6 seconds) |
| Actual Godot interface capture | 180 frames, 30 FPS (6 seconds) |
| Packaged project | 102 files |
| SSH transfer | 138 artifacts SHA-256 verified |
| Final return code | 0 |

## Evidence

- [Machine-readable run summary](run-summary.json) — transcribed from the operator's receipts.
- [Selected log excerpts](run-log-excerpts.txt) — diagnostic, rendering and transfer milestones.
- [Original capture checksums](capture-sha256.txt) — paths relative to the original capture directory.

The original files and full logs reside in the operator's local results directory; this public evidence includes no SSH addresses, credentials, or model weights. The receipts describe local execution and transfer checks, not an independent cryptographic attestation.

## What remains

Technical completion is distinct from visual/gameplay quality. The demo still uses generic movement and unrigged meshes, procedural buildings, an ungenerated street kiosk, and software OpenGL rendering as observed in the initial capture. The bike and menu objects need better scaling, lighting and camera framing. The automated Muse repair mechanism has not been demonstrated live; this run used reviewed template recovery. Full gameplay validation is still outstanding.

To reproduce on a configured node, launch `bash start.sh`, select the Hayabusa demo, and use the appropriate existing-setup option. To re-render an already generated world without paying for neural generation again, use **R — Resume world render** and the existing world slug. See the [remote setup and recovery guide](../../REMOTE_ONE_COMMAND.md).
