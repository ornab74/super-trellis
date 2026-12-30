# Validated four-action Godot playground

Download and unzip [playable_character.zip](playable_character.zip), then open
`project.godot` in Godot 4.3+. The actual validation recorded here used the
publisher's official **Godot 4.7.2** executable. Controls: WASD/arrows to move,
Shift to run, Space to jump, R to reset.

The character is the byte-identical four-action GLB in
[the action-library bundle](../animation_library_v2/README.md). Its clips are
procedural and in place. The controller supplies travel and gravity, chooses
real source animations, and crossfades action changes.

## Actual engine checks

The engine imported the asset and ran 360 deterministic physics ticks. The
[smoke_report.json](smoke_report.json) records actual AnimationPlayer clips and
bone poses, rather than accepting state labels as animation evidence.

| Measured behavior | Result |
| --- | --- |
| State sequence | idle → walk → run → jump → landing → idle |
| Actual clips | idle, walk, run, jump; landing uses idle |
| Crossfades executed | 4 |
| Bone motion | Observed separately in every state |
| Largest bone step during blend windows | 0.14757 rad |
| Horizontal controller displacement | 6.40857 m |
| Maximum controller jump height | 1.12075 m |
| Ground-contact ticks | 312 |
| Planar root excursion relative to its collider | Approximately 1.7e-15 m |
| Imported rig | 17 bones, 1 mesh, 1 skin |

Jump is one-shot; idle/walk/run use looping clips. Landing is a short state
blending toward idle, not an invented fifth animation. The controller's
walk/run settings are 1.4/2.8 m/s; measured source root speed is zero. That
separation is explicit in both export and engine reports.

These results establish headless import, clip selection, skeletal motion,
blend-step bounds and capsule physics for this asset. They do not establish
rendered gameplay quality, per-foot contact, arbitrary rig compatibility,
dynamic balance or a complete game. The separate Blender reel is a rendered
clip demonstration, not footage of this Godot run.

`manifest.json`, `export_receipt.json`, import/runtime logs and the original
ZIP preserve the measured export. The historical single-clip package remains
unchanged in [playable_game](../playable_game/README.md).
