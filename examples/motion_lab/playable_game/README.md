# Verified playable character package

Download and unzip [`playable_character.zip`](playable_character.zip), then
open its `godot/project.godot` in Godot 4.3 or newer.

**Controls:** WASD/arrows move, Shift runs, Space jumps, R resets. This is a
small procedural test arena with a third-person camera and capsule collision.
The character is an original procedural robot, animated with the selected
synthetic IK gait. It is not a neural TRELLIS output or recorded human mocap.

The source is [`validated_loop/character.glb`](../validated_loop/character.glb).
The package preserves those GLB bytes. Runtime animation copies remove linear
root travel while retaining periodic sway, match the walking speed to the
measured clip speed, and loop only endpoint-compatible animation.

## Actual Godot validation

The project ran in the repository's pinned Godot 4.7.2. See
[`smoke_report.json`](smoke_report.json) and [`manifest.json`](manifest.json).

| Check | Measured result |
|---|---:|
| Physics ticks | 245 |
| Imported bones / skins | 17 / 1 |
| Bone rotations actually changed | Yes, maximum difference ≈0.755 rad |
| Controller walking speed | ≈0.7512 m/s, matched to root travel |
| Displacement from starting point | ≈2.207 m |
| Maximum controller height during jump | ≈1.121 m |
| Grounded ticks | 197 |
| Maximum periodic planar root excursion | ≈0.0738 m |
| Net root-cycle drift after travel removal | 0 |
| Loop endpoint compatibility | Passed |

The check validates real headless import, animation playback, movement,
jumping and floor collision. It does not establish rendered gameplay quality
or exact foot contact in the game. The starter plays one source clip; it does
not add missing idle/run/jump animation clips, active ragdolls or a full game.

Rebuild it with `forge/game_starter.py`; see the
[game export guide](../../../docs/GAME_STARTER.md).
