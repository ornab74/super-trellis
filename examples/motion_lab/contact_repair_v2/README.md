# Destination contact repair: improvement and measured tradeoffs

This is an actual CPU Blender 4.3.2 fixture, with real weighted geometry,
retargeted BVH motion and deliberately changed leg proportions. The original
17-bone rig's 0.42/0.42 m thigh/shin lengths become 0.50/0.32 m; the foot changes
from approximately 0.234 m to 0.279 m. The original source remains unchanged.

Open [before/character.glb](before/character.glb) and
[after/character.glb](after/character.glb) to inspect the exports.
[contact_repair_fixture.blend](contact_repair_fixture.blend) retains the original
and repaired actions. [validation.json](validation.json) is the unchanged
complete numerical record, including unfavorable cases and endpoint diagnostics.

![Measured contact repair and constrained cases](comparison.png)

## Fixed comparison

The detector selected **140 foot-frames in nine stance intervals**, from 109
samples at 24 FPS. It explicitly omitted 78 foot-frames. Both before/after
scores use the same original contact plan and anchors; the repaired animation
cannot redefine its scoring frames.

| Measurement | Before | After |
| --- | ---: | ---: |
| Mean horizontal stance-anchor error | 8.040 mm | <0.001 mm |
| Mean contact-proxy height error | 21.064 mm | <0.001 mm |
| RMS horizontal stance sliding | 0.09108 m/s | 0.00000307 m/s |
| All-frame toe-speed RMS | 1.358 m/s | 1.421 m/s |
| Maximum endpoint joint mismatch | Approximately 0.0000034° | **21.69°** |

The first three improvements are numerical kinematic results on selected toe
proxies in this reachable fixture. They are not evidence of correct contact
semantics, collision, friction or dynamic balance.

**The cyclic seam regresses.** This contact pass should not be used as an
automatic quality optimizer for looping gameplay. It stays opt-in and is not
silently applied to the separate four-action library. Transition/noncontact
toe movement reaches 52.2 mm; maximum all-frame speed remains about 3.264 m/s.

## Constraints and failures stay visible

- Strict 5 mm target-shift and 0.5° joint bounds leave 107 selected foot-frames
  unsatisfied; the result reports `partially_repaired` and cap events.
- An impossible lower plane with no pelvis movement leaves all 140 selected
  foot-frames unsatisfied, with about 154 mm maximum reach residual.
- A lower-plane case using bounded pelvis movement shifts the pelvis by
  78.1 mm; maximum reach residual improves from 89.2 mm to 53.5 mm, with
  remaining failures recorded.
- A no-contact case retains the original action unchanged.

The default reachable case uses no pelvis shift and at most 28.36° of joint
correction. Source file hashes and measured rest-length preservation are in
`validation.json`.

Reproduce the fixture with:

```bash
CONTACT_REPAIR_RUN_BLENDER_TESTS=1 python tests/test_contact_repair.py
```

For the CLI and exact bounds, see [CONTACT_REPAIR.md](../../../docs/CONTACT_REPAIR.md).
The fixture uses the preserved source in `examples/motion_lab/validated_loop`.
