# Motion Studio

Motion Studio creates a real weighted character rig, animates it, runs a Bullet
prop simulation, and renders a silent MP4 in headless Blender. It runs separately
from TRELLIS and uses **Cycles on the CPU**, so these operations do not load local
image or 3D diffusion models into a T4. The implementation is validated with
Blender 4.3.2 and FFmpeg 7.1.6. Install Blender 4.3 or newer, `ffmpeg`, and
`ffprobe`; the Python launcher uses only the standard library.

## Run it

From the repository root:

```bash
# Original procedural robot, synthetic walking, real Bullet prop collisions.
python forge/motion_studio.py demo --output-root outputs/motion

# Use an existing upright humanoid mesh. This heuristic rig is experimental.
python forge/motion_studio.py rig --input character.glb \
  --motion idle --output-root outputs/motion

# Retarget supplied BVH rotations and root translation onto the demo robot.
python forge/motion_studio.py retarget --bvh walking.bvh \
  --output-root outputs/motion

# Retarget onto an experimental rig of your own GLB.
python forge/motion_studio.py retarget --input character.glb \
  --bvh walking.bvh --bone-map my_mapping.json --output-root outputs/motion

# Export animation and the Blender project without rendering video.
python forge/motion_studio.py demo --motion jump --no-render \
  --no-physics --output-root outputs/motion
```

Default output is four seconds at 12 fps, 640×480. `--motion` accepts `idle`,
`walk`, `run`, and `jump`. These clips are synthetic keyframed demonstrations,
not captured performances. `--duration`, `--fps`, `--width`, `--height`, and
`--seed` are bounded: 2–10 seconds, 8–30 fps, even dimensions within 256–1280 by
256–720, and a nonnegative 31-bit seed. Large CPU renders can exceed the
30-minute worker timeout; start with the defaults. Use `--blender-bin` and
`--ffmpeg-bin` for nonstandard executable locations; `ffprobe` must be on PATH.

The launcher creates a unique `motion-<UTC>-<random>/` directory for every run.
It prints a final JSON receipt to stdout. While it runs, inspect that directory's
`blender.log` and `ffmpeg.log` for progress. Failed jobs retain a failure receipt
and logs. Source files are copied and hashed; originals are never overwritten.
Blender starts with factory settings and automatic script execution disabled.

## Outputs

| File | Contents |
| --- | --- |
| `character.glb` | Character mesh, real skin weights, 17 deform joints, baked animation. No studio props or lights. |
| `scene.blend` | Editable character, skeleton, animation, camera, studio, lights, and baked Bullet results. |
| `preview.mp4` | Actual rendered H.264 video with no audio stream. |
| `poster.png` | A frame from the rendered video. |
| `receipt.json` | Inputs and output hashes, settings, Blender report, GLB and ffprobe checks. |
| `worker_receipt.json` | Skeleton, skin normalization, retarget mapping, root trajectory, and simulation details. |
| `physics_samples.json` | Measured Bullet transforms, actor masses, shapes, gravity, and solver settings. |
| `bone_map.example.json` | Exact target-bone to source-joint mapping. |
| `source.glb`, `source.bvh` | Copies of supplied source files, when used. |
| `frames/` | Intermediate PNG frames, omitted from the compact example archive. |

The final MP4 is checked for codec, dimensions, duration, frame count, and absent
audio. GLB inspection checks skin and animation metadata, vertex bounds, and
duplicate transform channels. It is not a complete glTF conformance validator.

## Rigs and BVH retargeting

The original robot has explicit normalized bone weights and blended elbow/knee
connectors. Its canonical skeleton is in metres, Blender Z-up, facing −Y.
The left side is positive X. Bone names are:

| Chain | Bones |
| --- | --- |
| Trunk | `hips`, `spine`, `chest`, `neck`, `head` |
| Left arm | `upper_arm.L`, `forearm.L`, `hand.L` |
| Right arm | `upper_arm.R`, `forearm.R`, `hand.R` |
| Left leg | `thigh.L`, `shin.L`, `foot.L` |
| Right leg | `thigh.R`, `shin.R`, `foot.R` |

Exact parent relationships and rest coordinates are public `REST_BONES` in
`forge/motion_studio.py`. This allows motion generators to target the same rig.

For your GLB, the experimental heuristic assumes an upright humanoid in a rough
T/A pose, Z-up and facing −Y after Blender import. It normalizes the height to
1.98 m and assigns nearby anatomical bone weights. Existing poses and rigs are
snapshotted before rebinding. This does not detect semantic landmarks, infer
anatomy, rig arbitrary objects, or guarantee production deformation. Inspect
shoulders, hips, hands, and knees in the saved Blender project. Source bounds
and normalization are recorded. Embedded GLBs are required; external texture or
buffer paths are rejected. The launcher bounds inputs to 256 MiB, 128 meshes,
and 300,000 declared vertices. Import-generated viewport bone shapes are
explicitly excluded from character geometry.

BVH expects a Y-up humanoid source and uses `(x,y,z) → (x,-z,y)` for Blender's
coordinate system. Exact canonical names and common Hips/LeftUpLeg/Mixamo-style
names map automatically. A custom map is a JSON object in this direction:

```json
{
  "hips": "Hips",
  "spine": "Spine",
  "chest": "Spine1",
  "head": "Head",
  "thigh.L": "LeftUpLeg",
  "shin.L": "LeftLeg",
  "foot.L": "LeftFoot"
}
```

At least the hips/root and two other bones must map. Hips must map to the BVH
root. Unknown target or source names fail clearly; unmapped target bones stay
at rest and are listed in the receipt. Fingers, facial controls, and nonroot
translation channels are unsupported. Nonroot translations are listed as
ignored. The parser bounds input to 32 MiB, 128 joints, 32 hierarchy levels,
20,000 frames, and two million finite channel values.

Mapped local rotations are transferred through each source and destination rest
basis. Root displacement is relative to the first source frame and scaled by
rest height. One fixed vertical offset grounds the lowest initial toe endpoint
at the rig's 8 cm reference; all later height changes, including jumps, remain.
The camera follows horizontal root travel. A short BVH holds its final pose;
a long one is clipped to the requested duration. Different proportions can
produce foot sliding. This retargeter adds no IK/contact solver, although an
input motion generator may have solved contacts before export.

Blender's bundled BVH importer is used when available. A bounded numerical
fallback creates and animates a real source armature if that importer is absent;
it needs no extension download. BVH provenance is recorded as supplied data:
the program does not assume that a BVH contains motion capture. The included
optimized walk is synthetic.

## Physics scope

The simulation contains a passive floor, six 0.25 kg blocks, and a 2 kg impact
sphere, with gravity −9.81 m/s², ten substeps per frame, and thirty solver
iterations. Blender's Bullet rigid-body world computes the motion. The worker
captures evaluated transforms frame by frame and bakes visible playback copies,
retaining hidden simulation source actors in the Blender file. This makes the
saved preview independent of an external simulation cache. The character is
kinematically animated; it is not a ragdoll and does not physically collide with
the props. `--no-physics` disables this separate showcase.

## Verified example

[`examples/motion_lab/validated_walk/`](../examples/motion_lab/validated_walk/)
contains an actual rendered run using the 2,048-candidate synthetic walk search:

- 4.0-second, 640×480 H.264 MP4; 48 frames at 12 fps; zero audio streams.
- One character mesh, one skin, 17 joints, and 51 unique animation channels.
- 2,640 original mesh vertices with normalized weights; 6,191 exported glTF
  vertices after primitive/material splitting.
- All 17 BVH joints mapped. Maximum aligned source/destination hips and ankle
  error over 48 frames was `4.77e-7 m` for this matching canonical skeleton.
- Fixed initial grounding offset was `-0.115617333 m`; horizontal root travel
  was approximately 2.944 m. The metric compares translated/scaled source
  joint heads and is not a general retarget-quality guarantee.
- Seven dynamic Bullet actors over 48 frames; the impact sphere fell 2.14 m.
- Independent native-importer versus fallback comparison over 17 joints and
  48 frames gave a maximum world-joint difference of `5.33e-7 m`.
- The experimental GLB path was exercised with a real exported robot input
  and produced another 17-joint weighted animated GLB. That smoke test verifies
  import/rebinding/export, not deformation quality on arbitrary characters.

The archived `source.bvh` is the exact input for this render; its SHA-256 is in
`receipt.json`. Receipts retain the original runtime directory as provenance.
Intermediates and build logs stay outside the repository. The image may be
grainy on Blender builds without OpenImageDenoise: the worker detects support
and uses 24 CPU samples without denoising, or 16 with CPU denoising available.

[`examples/motion_lab/validated_loop/`](../examples/motion_lab/validated_loop/)
is a separate export for repeating game playback: 109 samples at 24 fps span
four complete cycles over exactly 4.5 seconds. It includes a duplicate endpoint,
and the exporter shifts the first timestamp to zero to avoid an initial hold.
Independent binary GLB decoding found zero rotational/scale endpoint error,
less than `7e-7 m` nonroot translation error, and `4.17e-7 m` root vertical
error. Forward root travel is intentional (`3.380202 m`); games must extract it
or remove planar root translation for an in-place controller. That job exported
without rendering or physics; the existing rendered bundle is preserved.

Run validation:

```bash
python -m unittest discover -s tests -p test_motion_studio.py -v
MOTION_STUDIO_RUN_BLENDER_TESTS=1 \
  python -m unittest discover -s tests -p test_motion_studio.py -v
```

The second command runs the actual Blender armature/skin/animation/Bullet export
test. All 13 tests passed in the validated environment. CPU rendering timing
depends on hardware; no T4 or full TRELLIS memory benchmark is implied by this
separate motion test.

## Python integration

```python
from forge.motion_studio import run_job

receipt = run_job(output_root="outputs/motion", mode="retarget",
                  bvh="walking.bvh", duration=4, fps=12,
                  width=640, height=480, render=True, physics=True)
print(receipt["job_dir"])
print(receipt["outputs"]["character.glb"])
```

The same function accepts `input_glb`, `bone_map`, `motion`, `seed`,
`blender_bin`, and `ffmpeg_bin`. It returns only after required exports and video
checks complete, and raises a path-bearing error if a job fails.

## Primary references

- [Blender 4.3 glTF import/export manual](https://docs.blender.org/manual/en/4.3/addons/import_export/scene_gltf2.html)
- [Blender BVH import/export manual](https://docs.blender.org/manual/en/latest/files/import_export/bvh.html)
- [Blender rigid-body operators](https://docs.blender.org/api/4.3/bpy.ops.rigidbody.html)

Importer and exporter signatures were also verified against the installed
Blender 4.3.2 add-on sources. Measured results above come from the included
receipts, not the external manuals.
