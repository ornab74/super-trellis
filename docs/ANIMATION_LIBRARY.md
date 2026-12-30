# Canonical action library and movement-driven gameplay

The action-library exporter creates **four separate glTF animations** named
`idle`, `walk`, `run`, and `jump`. It runs in an existing Blender 4.3+ process on
the CPU. It requires no neural weights, GPU inference, hosted model, API key, or
motion-capture download.

The clips are authored procedural motion. They are not captured performances or
a learned motion model. Idle, walk, and run contain complete cycle endpoints;
jump is a one-shot pose animation. The Godot character collider owns horizontal
travel and the ballistic jump, so the jump animation does not add a second
ballistic translation to the mesh.

## Create a library

Use an existing Motion Studio canonical character:

```bash
python forge/animation_library.py \
  --input /path/to/motion-job/character.glb \
  --output-root /path/to/action-jobs \
  --fps 24 --seed 42
```

Omit `--input` to create the original procedural demo robot and its explicit
skin weights:

```bash
python forge/animation_library.py --output-root /path/to/action-jobs
```

The command finds Blender on `PATH`. To use an existing portable installation,
add `--blender-bin /path/to/blender`. It does not install or download Blender.
Frame rate is bounded to 12–60 fps. Each call creates a distinct
`actions-<UTC>-<unique>` directory and returns a JSON receipt.

The Python API is:

```python
import sys
sys.path.insert(0, "forge")  # Run from the repository root.
from animation_library import run_library

result = run_library(
    output_root="/path/to/action-jobs",
    input_glb="/path/to/motion-job/character.glb",  # None creates the demo
    fps=24,
    seed=42,
    blender_bin=None,
)

print(result["character"])
print(result["scene"])
print(result["manifest"])
```

Completed receipts contain `status`, `job_dir`, `character`, `scene`, `manifest`,
`clips`, `source`, `worker`, `validation`, `outputs`, and implementation hashes.
Failed jobs retain their configuration, Blender log, and a failure manifest.

## Source preservation and supported rigs

The input GLB remains unchanged. A byte-for-byte `source.glb` copy records its
original geometry, skin, materials and animations. The exporter imports that
copy, retains its existing canonical rig and skinned meshes, and authors the
new four-animation library into a separate `character.glb`. The original BVH
or previous Motion Studio clip is still available in `source.glb`; it is not
silently described as the new procedural animation.

The supported skeleton is the Motion Studio 17-bone canonical skeleton in its
known meter-scale rest pose. The worker checks bone names, parents, world rest
head positions, rest axes, and normalized vertex weights before authoring clips.
The armature transform must have positive unit scale.
The rest-head tolerance is 5 mm and the rest-axis tolerance is 0.01 radians.
glTF does not encode Blender leaf-bone display lengths, so those display lengths
are not used as a compatibility test.

This does not provide arbitrary-rig retargeting. A different rest pose, bone
hierarchy, scale, or axis convention is rejected. A matching skeleton also does
not prove that a generated mesh has plausible humanoid anatomy or good skin
weights. Inspect shoulders, hips, elbows and knees before using a character.

## Real clips, frame ranges and loop checks

At the default 24 fps, the authored ranges are:

| Clip | Blender frames | Sampled duration | Playback | Authored game-speed hint |
|---|---:|---:|---|---:|
| `idle` | 1–49 | 2.000 s | Loop | 0 m/s |
| `walk` | 1–25 | 1.000 s | Loop | 1.4 m/s |
| `run` | 1–17 | 0.667 s | Loop | 2.8 m/s |
| `jump` | 1–18 | 0.708 s | One shot | 0 m/s |

The last key is the complete cycle endpoint. Duration is `(last frame − first
frame) / fps`, not the number of keys divided by fps. Run and jump intervals are
rounded to whole frames at other supported rates; the receipt records the
actual frame range and duration.

Each loop is authored with matching first/last poses. Its penultimate sample is
adjusted so the final sampled interval matches the first sampled interval's
linear and angular velocity. Validation then decodes the **exported glTF binary
accessors**, rather than accepting Blender action names as evidence.

The validator requires:

- Exactly the four named animations, without duplicate node/transform channels.
- Increasing sample times, finite float values, and normalized quaternions.
- Substantive changing rotations on at least three channels per action.
- The expected duration for every clip.
- Loop pose endpoint errors below `0.0001` radians/meters.
- Adjacent-interval loop velocity differences below `0.005` radians/second or
  meters/second.

The manifest reports actual measured errors. These finite differences describe
the exported linear sample intervals. They do not establish continuous
acceleration, foot-contact quality, dynamic balance, or perceptual motion
quality. The jump's seam values are reported but are not required to close,
because it is a one-shot action.

All four clips are in place. Their measured planar root displacement and average
root travel speed are zero. The walk/run values in the table are separately
labelled **authored controller-speed hints**, not measurements of source root
travel or evidence of planted feet.

## Output files

| File | Contents |
|---|---|
| `character.glb` | Skinned character with four real animation tracks |
| `actions.blend` | Editable canonical rig, materials and four Blender actions |
| `source.glb` | Original input bytes, when an input was supplied |
| `manifest.json` | Provenance, source hashes, frame ranges, measured seams, output hashes and limitations |
| `worker_receipt.json` | Blender version, canonical-rest checks, mesh counts and actual keyed actions |
| `job.json` | Reproducible public settings |
| `blender.log` | CPU export log |

The generated GLB also carries a small `asset.extras.trellis_action_library`
metadata record with the clip ranges, loop flags, provenance and authored speed
hints. Extra metadata does not replace the accessor validation.

## Play the named actions in Godot

Package the library character with the existing Game Starter:

```bash
python forge/game_starter.py \
  --input /path/to/action-job/character.glb \
  --output-root /path/to/games \
  --godot-bin /path/to/godot
```

The complete named set enables a movement-driven action state machine:

| Runtime state | Actual source animation | Trigger |
|---|---|---|
| Idle | `idle` | Grounded with no movement; breathing keeps playing |
| Walk | `walk` | Grounded movement |
| Run | `run` | Grounded movement with Shift held |
| Jump | `jump` | Jump launch or airborne movement after initial grounding |
| Landing | `idle`, through a short blend | Ground contact after being airborne |

Landing is a transient grounded state that blends toward idle. There is no
invented fifth landing animation. Once its 0.18-second window expires, the
controller selects idle, walk or run according to input. Transitions use
`AnimationPlayer` crossfades of 0.12–0.16 seconds. Walk/run cadence follows
controller speed, and jump is explicitly non-looping even when its resting
endpoint poses happen to match.

The character uses capsule collision, gravity and a real `move_and_slide()`
jump. This is not a ragdoll or a per-limb collision solver. No foot IK is run in
the game. Authored speed hints improve the intended cadence relationship but
do not prove foot planting or eliminate sliding.

The source GLB is copied unchanged into the game package. Runtime animation
resources are duplicated before any root-travel adjustment. Existing moving
source clips still have their linear planar travel removed from those runtime
copies, with periodic sway retained; measured source speed is used when
available.

### Single-clip compatibility

If the source does not contain the complete named action set, Game Starter keeps
the earlier behavior: one selected source animation plays while moving and
pauses on idle. Missing idle/run/jump animations are not synthesized. Clips
without compatible pose endpoints play once per movement press.

An explicit `--clip walk` or another existing clip name also selects this
compatibility path even when the source contains all four named actions.

## Actual validation

Supplying `--godot-bin` performs an actual headless import and six-second
fixed-step controller run. Omitting it creates the project and reports runtime
validation as `not_run`.

For a full action library, the smoke test verifies the ordered sequence
`idle → walk → run → jump → landing → idle`, checks the actual source clip seen
by `AnimationPlayer` in each state, and measures skeleton bone pose changes
within every state. It also checks looping gait flags, one-shot jump behavior,
crossfades, bounded pose steps during blending, root/collider agreement,
horizontal travel, jump height and floor contacts. State labels alone cannot
make the animation checks pass.

The regression tests run without GPU or API access:

```bash
python -m unittest discover -s tests -p test_animation_library.py -v
python -m unittest discover -s tests -p test_game_starter.py -v
```

To include real Blender and Godot tests using installed tools:

```bash
MOTION_STUDIO_RUN_BLENDER_TESTS=1 \
TRELLIS_GODOT_TEST_BIN=/path/to/godot \
python -m unittest discover -s tests -p test_animation_library.py -v
```

These tests cover procedural demo export, preserved canonical inputs, rejection
of changed rest proportions, real named-action transitions and explicit
single-clip compatibility. Headless validation proves the measured import,
animation and physics behavior; it is not a rendered visual-quality review.
