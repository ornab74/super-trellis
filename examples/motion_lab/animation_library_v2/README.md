# Four-action library and actual silent reel

This bundle contains an original procedural 17-bone robot, four authored
animations, measured export checks, an actual CPU Blender video and resource
receipts. It is not neural asset output or captured human mocap.

## Open the results

- [action_reel.mp4](action_reel.mp4): 76 actual rendered frames, 640×480,
  12 FPS, 6.333 seconds, H.264, no audio.
- [character.glb](character.glb): separate `idle`, `walk`, `run`, `jump` glTF animations.
- [actions.blend](actions.blend): editable final action-library scene.
- [manifest.json](manifest.json): source/implementation hashes and decoded
  exported-animation measurements.
- [Playable Godot package](../playable_actions_v2/README.md): the same character
  bytes, with separately measured runtime action transitions and physics.

[![Actual four-action Blender reel](poster.png)](action_reel.mp4)

The reel displays the clips in place. The jump section shows the authored
pose sequence; it does not translate the character through a ballistic arc.
The separate Godot controller supplies that trajectory. The reel is not a
Godot gameplay capture or a foot-contact/balance validation.

## Export measurements

| Clip | Duration | Keys at 24 FPS | Loop | Forward root speed |
| --- | ---: | ---: | --- | ---: |
| Idle | 2.000 s | 49 | Yes | 0 m/s |
| Walk | 1.000 s | 25 | Yes | 0 m/s |
| Run | 0.667 s | 17 | Yes | 0 m/s |
| Jump | 0.708 s | 18 | No | 0 m/s |

The three loops have zero measured pose endpoint error in the exported file.
Their largest angular adjacent-sample velocity mismatch is approximately
`1.07e-5 rad/s`; largest linear mismatch is approximately `1.15e-5 m/s`.
Those are sampled seam metrics, not continuous acceleration or foot-planting
claims. Jump's nonzero velocity seam is recorded and is allowed because jump
is one-shot. Walk/run controller hints of 1.4/2.8 m/s are authored settings,
not measured root motion.

## Observed resource use

| Operation | Observed elapsed time | Sampled peak process-tree RSS | GPU measurement |
| --- | ---: | ---: | --- |
| Final four-action export | 2.52 s including wrapper | 245.89 MiB | Unavailable: no GPU in this environment |
| Render the reel | 280.63 s including wrapper | 253.65 MiB | Not requested: explicit CPU rendering |

These measurements describe this small procedural fixture on this host.
They do not predict large-mesh performance or establish T4 neural inference
fit. Sampling can miss short peaks; summed RSS can count shared pages more
than once. See [the resource monitor guide](../../../docs/RESOURCE_MONITOR.md).
Both resource summaries and their bounded raw JSONL samples are included.

The render itself used Blender 4.3.2, Cycles CPU, 24 samples per pixel and four
threads, and took approximately 279.09 seconds. FFmpeg encoded the frames with
`libx264`, CRF19, `yuv420p`, and the stated `hqdn3d=1.5:1.5:3:3` noise filter.
[video_validation.json](video_validation.json) records ffprobe results and hashes.

## Reproduce

From the repository root, with Blender and FFmpeg already installed:

```bash
python forge/animation_library.py \
  --input examples/motion_lab/validated_loop/character.glb \
  --output-root ./action-jobs --fps 24 --seed 42

blender --background --factory-startup --disable-autoexec --threads 4 \
  --python examples/motion_lab/animation_library_v2/render_action_reel.py -- \
  --input examples/motion_lab/animation_library_v2/reel_source.blend \
  --output-dir ./action-reel-render

ffmpeg -n -framerate 12 -start_number 0 \
  -i action-reel-render/frames/frame_%05d.png -frames:v 76 -an \
  -vf hqdn3d=1.5:1.5:3:3 -c:v libx264 -crf 19 -pix_fmt yuv420p \
  -movflags +faststart action-reel-render/action_reel.mp4
```

The output directory for rendering must be new. The script does not alter
source actions or the input scene. `render_receipt.json` records every source
action/frame used. Intermediate PNG frames are not stored in this repository.

`reel_source.blend` preserves the exact earlier scene used for rendering;
`actions.blend` is the final fresh-process export with current implementation
hashes. Their exported character GLBs are byte-identical, as checked in
`video_validation.json`, and match the validated game's source. The receipts
retain their original execution paths after being copied into this bundle.
Those paths are provenance, not dependencies needed to open the GLB/Blend/MP4.
