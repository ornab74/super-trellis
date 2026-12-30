# Playable character export

`forge/game_starter.py` turns a Motion Studio animated GLB into a small Godot
project with a third-person camera, movement, jumping, ground/obstacle
collision and actual skeletal-animation playback. Project creation uses only
Python and does not install an engine or download assets.

```bash
python forge/game_starter.py \
  --input examples/motion_lab/validated_loop/character.glb \
  --output-root ./playable-exports
```

Open the returned `project.godot` in Godot 4.3 or newer. The included runtime
validation used the repository's pinned **Godot 4.7.2**. Controls are **WASD or
arrows** to move, **Shift** to run, **Space** to jump and **R** to reset.

The Python equivalent is:

```python
from game_starter import create_project

game = create_project(
    input_glb="character.glb",
    output_root="./playable-exports",
    title="My character test",
    # godot_bin="/path/to/godot",  # optional actual engine validation
)
```

Every export receives a unique folder with the source-preserving character
copy, project files, a provenance/validation manifest and
`playable_character.zip`. The ZIP excludes engine binaries and generated
`.godot` caches. It can be imported on another machine.

## Animation and locomotion

The input must be a self-contained glTF 2 binary containing meshes, a skin and
animation. External texture/buffer paths are not fetched or silently omitted.
The canonical upright Motion Studio character is the intended input; inspect
unusual proportions before relying on the fixed capsule collision shape.

The controller duplicates animation resources in memory, then removes the
linear horizontal root travel from recognized hips/root/pelvis tracks. It
retains periodic sway, so the character can move with its collision capsule
without losing every small root motion. The source GLB remains byte for byte
unchanged.

When root travel yields a plausible speed, the controller uses that speed for
walking and synchronizes animation playback to the controller's current
horizontal velocity. In-place clips without measurable travel use explicit
authored speed hints (1.4 m/s walking and 2.8 m/s running for the new library).
These hints are not measured root travel. This is not a terrain foot-IK solver or a guarantee that
every foot remains planted during turns, acceleration or jumping.

Only clips whose first/last pose keys agree within the endpoint tolerances
loop automatically; the named jump clip remains one-shot. In the single-clip
path, other clips play once per movement and become available again after
movement is released. Endpoint agreement is necessary but does
not prove smooth velocity at the seam. For continuous walking, use
`best_loop.bvh` from [Motion Search](MOTION_SEARCH.md), retargeted with its
returned complete-cycle duration. The included loop has independently checked
rotation endpoints and exact 0–4.5 second exported timing.

When all four named idle/walk/run/jump clips are present and no explicit
`--clip` is selected, the controller activates its action state graph. It
selects the matching source clip from actual controller velocity and grounded
state, blends ordinary action changes over 0.16 seconds, and uses 0.12 seconds
for jump/landing. Landing is a short grounded blend toward idle, not a fifth
animation claimed to exist in the GLB. The jump collider supplies the ballistic
trajectory; the authored library supplies the pose sequence.

Create those clips with [the optional action library](ANIMATION_LIBRARY.md).
It preserves the canonical rig/mesh/materials, authors four separate actions
and validates exported loop poses and sampled seam velocities. The game
packager itself does not fabricate missing motion.

A character with one clip, or an explicit `--clip walk` selection, uses the
compatible single-clip path. Running increases playback speed and jumping
moves the actual capsule while the selected visual clip remains available.
The source asset is preserved in both paths.

## Actual engine validation

Pass an existing executable to perform an import and a deterministic headless
simulation:

```bash
python forge/game_starter.py \
  --input examples/motion_lab/validated_loop/character.glb \
  --output-root ./playable-exports \
  --godot-bin /path/to/godot
```

The importer runs first. A second process then simulates 360 physics ticks,
drives the controller through idle, walking, running, a jump and landing, and records
`smoke_report.json`. A successful return requires an actual imported skinned
mesh/skeleton, changing bone rotations, horizontal movement, jump height,
floor contacts and a root that remains bounded around its collider. For a
four-action input, it additionally verifies the actual source clips selected,
changing bones within every state, one-shot/loop modes, crossfades and bounded
pose steps during blend windows. State labels alone cannot satisfy the check.

The [earlier single-clip export](../examples/motion_lab/playable_game/README.md)
preserves its original 245-tick evidence. Its measured loop speed was approximately **0.7512 m/s**;
the character moved approximately **2.21 m** from its starting point, reached
approximately **1.12 m** of controller height during the jump and recorded
197 grounded ticks. The imported animation has 17 bones. Periodic root sway
was retained, while net cycle drift was zero.

The new four-action evidence is described in
[the action-library guide](ANIMATION_LIBRARY.md). It includes actual engine
transitions, per-state bone measurements and explicit in-place/controller-speed
semantics. The notebook's export step does not run Godot, so notebook-created
packages retain `validation.status = "not_run"` until separately checked.

These results validate actual headless engine import, animation playback and
controller physics. They are not a rendered gameplay-quality assessment,
proof of destination foot contact, or a full game. The arena, camera and
collision geometry are intentionally small procedural test fixtures.
