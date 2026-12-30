# Validated synthetic walk

These are actual Blender 4.3.2 CPU outputs, not generated placeholder images.
The input BVH was created by the repository's 2,048-candidate synthetic motion
search. It contains no captured performer. See [Motion Studio](../../../docs/MOTION_STUDIO.md)
for implementation, validation, and limitations.

Open `preview.mp4` for the silent four-second render, `character.glb` for the
weighted 17-joint animation, or `scene.blend` for the editable studio and baked
Bullet prop simulation. `poster.png` is frame 17 of the actual render.

`source.bvh` is the exact input used for these outputs. `receipt.json` retains
the original absolute job directory and hashes; copied output bytes are
unchanged. `worker_receipt.json` records mapped bones, grounding, root motion,
joint comparison, and physical simulation settings. `additional_validation.json`
records the independently exercised numerical BVH fallback, experimental GLB
rebind smoke test, and real Blender integration test outcome.

The rendered character is kinematic. Only the blocks, impact sphere, and floor
participate in the actual Bullet physics simulation. The GLB exports the
character and its animation; the scene and video include the physics showcase.

The source BVH uses displacement-style root Y values. Blender's importer treats
the root position differently, so Motion Studio uses relative root travel and
a documented initial toe-ground alignment. The archived render therefore has
correct target grounding; raw absolute source height is not the comparison
metric. Later BVH export improvements do not alter this archived source.
