# Production control and source-mesh mechanic

This is an incremental production layer for existing Trellis Forge worlds, not a claim that a whole game has been completed. A generated mesh, a working rig, exercised controls, accepted visual quality and verified delivery are distinct gates.

## TUI workflows

- **P — Production control board:** select a world or agent-job slug, then a module/asset ID or `all`. One snapshot or read-only live refresh. No model inference or remote checkout changes. Counts and percentages come from applicable gates, receipts and file hashes. Pending, failed, blocked and needs-review gates remain visible. The denominator can expand when planning adds requirements. Archive presence is not delivery verification.
- **M — Mesh mechanic:** select an original completed advanced world, choose **I** (inspect only) or **R** (reconstruct, capture and visually review), and explicitly approve. Inspection creates a separate `-mech` project, inventories topology, saves a color-coded projection, and exports a partitioned GLB. No model inference in inspect-only mode.
- **C — Muse production cycle:** choose an original advanced world and approve. The deep-profile supervisor reads the production board, selects eligible mechanic and presentation workers, records the reason and outcome, and retains accepted derivatives. At most two worker dispatches per cycle, in mechanic-then-presentation order when both are selected. It can stop, rather than claim completion. Re-running the same cycle uses its journal; an interrupted reservation is not silently rerun.
- **G — Agent Studio:** independent prompt-driven asset planning, component generation, rig drivers, material animation and visual QA. Per-driver motion and per-light state transitions now have separate acceptance receipts.
- **V — Visual review:** run presentation refinement separately.
- **R — Resume render:** capture an existing generated project without neural asset generation.

## Command line

From the updated local checkout:

```bash
bash scripts/run-everything.sh --ssh USER@HOST --mode inspect --prompt EXISTING-ADVANCED-SLUG --frames 180
bash scripts/run-everything.sh --ssh USER@HOST --mode mechanic --prompt EXISTING-ADVANCED-SLUG --frames 180
bash scripts/run-everything.sh --ssh USER@HOST --mode cycle --prompt EXISTING-ADVANCED-SLUG --frames 180 --muse-profile deep
```

On the node, after the updated source is present:

```bash
python3 ~/super-trellis/forge/production_board.py --world EXISTING-WORLD-SLUG --watch
```

Use W in the TUI to list original world names. P streams the read-only board source over SSH so it can inspect an existing workspace without changing the remote checkout. Do not start a new GPU workflow while an older run still owns the GPU.

## Mechanic boundaries

The component breaker supports a single active, uncompressed triangle mesh with embedded buffers and positive uniform transforms. NumPy, SciPy and Pillow are required in the existing Trellis2 environment. It measures connectivity islands (with a very small position-weld tolerance for UV seams), preserves the source file and all triangles, copies original vertex attributes and material/texture data, and considers plausible disconnected wheel pairs. All small fragments are retained. Source projections are geometry diagnostics, not rendered proof.

The reconstruction creates independent wheel pivots and an approximate steering pivot, with optional separately identified steering components. Its result is bound only in the derivative. Real Godot captures exercise wheel rotation, steering, lights and braking; Muse vision review can accept or request a different eligible pair. There are at most two candidate rounds. The last technically valid candidate can be retained for inspection even if it is not visually accepted. The original remains untouched.

A welded mesh with no plausible independent wheel pair reports `needs_segmentation`. Semantic decomposition of fused geometry, automatic skin weights, true suspension/contact physics and universally correct pivot placement are not implemented. No arbitrary cutting or invented parts are presented as a successful decomposition. The first backend also refuses unsupported GLB formats rather than lossy conversion.

## Evidence and scope

The board is a read-only production view; its scores are not arbitrary Muse confidence or artistic-quality percentages. The supervisor uses evidence to select reviewed workers, not arbitrary shell commands or self-modifying code. The current bounded city supervisor does not dispatch new neural asset generation into an existing world. G is the separate asset-production loop.

Generated surface drivers support UV scrolling and emissive pulsing, for signs and building panels. They do not imply general video-texture generation or physically simulated flexible materials. The driver and light receipts must prove actual runtime parameter changes.

The new CPU fixtures cover dependency gating, hash mismatch, connected-component reconstruction, triangle/UV/material preservation, and the no-wheel-candidate case. Run:

```bash
python3 tests/test_production_control.py
```

The full runtime, actual source GLB eligibility, Godot import/capture and local vision quality require verification on your node. Synthetic test geometry is not evidence of generated-game quality.
