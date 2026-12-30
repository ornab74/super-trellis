# Validated repeating walk

This is a separate, actual Blender export of the synthetic optimizer's
`best_loop.bvh`. It preserves 109 samples at 24 fps: four complete cycles over
4.5 seconds, including the duplicate endpoint needed for interpolation.
`character.glb` starts at exactly 0 seconds and ends at 4.5 seconds. The original
rendered [`validated_walk`](../validated_walk/) bundle is unchanged.

Run used:

```bash
python forge/motion_studio.py retarget \
  --bvh examples/motion_lab/search_2048/best_loop.bvh \
  --duration 4.541666666666667 --fps 24 --no-render --no-physics \
  --output-root outputs/motion
```

The requested duration times fps controls the number of output samples.
The animation interval is `(109 - 1) / 24 = 4.5` seconds. The exporter explicitly
slides animation timestamps to zero, avoiding an initial one-frame hold.

`loop_validation.json` comes from independently decoding the exported binary
glTF float animation samples. Endpoints have:

- Zero quaternion closure error across animated joints, accounting for the
  equivalence of a quaternion and its negative.
- Maximum nonroot translation discrepancy `6.64e-7 m`.
- Zero scale discrepancy.
- Root vertical discrepancy `4.17e-7 m`.
- Net forward root travel `3.380202 m` over the clip, with zero net lateral
  displacement. The root intentionally travels forward; a game must extract
  root motion or strip its planar translation for an in-place controller.

The worker's maximum aligned source/destination hips and ankle discrepancy is
`4.81e-7 m` across all 109 samples. These metrics apply to the matching canonical
skeleton used here and are not a guarantee for other body proportions.

The exact copied BVH uses zero root OFFSET plus absolute root Yposition for
direct Blender-import compatibility. It is synthetic motion, not motion
capture. Inputs and output hashes remain in `receipt.json`, with the original
runtime job directory retained as provenance.

This job intentionally did not render video or run physics. `scene.blend`
contains the character, source reference, mapped animation, studio, and camera.
Use the sibling validated walk's MP4 to view the existing rendered demonstration.
