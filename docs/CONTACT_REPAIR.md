# Opt-in destination foot-contact repair

Contact repair is a CPU kinematic pass after BVH retargeting. It identifies
likely stance intervals in the destination rig, assigns fixed world-space toe
anchors, and adjusts the pelvis and two-bone leg chains within explicit limits.
The original action stays in the Blender file. Source GLB/BVH files and rest
bone lengths are preserved.

It is disabled by default. Enable it for a BVH job:

```bash
python forge/motion_studio.py retarget --bvh walking.bvh \
  --repair-contacts --output-root outputs/motion

# The same repair/export, without rendering or the separate Bullet showcase.
python forge/motion_studio.py retarget --bvh walking.bvh \
  --repair-contacts --no-render --no-physics --output-root outputs/motion
```

The flag is accepted only in `retarget` mode, including retargeting onto an
experimental rig of an input GLB. Python callers use
`run_job(..., mode="retarget", bvh=..., repair_contacts=True)`. Existing callers
and old worker job files retain default-off behavior.

## What is inferred and what changes

The detector samples the **unrepaired destination** foot bone endpoints. These
are contact proxies, not measured mesh soles. It selects contiguous frames
within a height band and horizontal/vertical speed thresholds. Short candidate
runs are marked uncertain. Every selected interval has an anchor and explicit
start/end frames; every omitted frame has a reason.

That contact plan is fixed before repair. Before and after metrics use the same
anchors and frames; the repaired output is never used to select an easier
evaluation set. Two neighboring transition frames can blend toward an anchor
outside each stance interval. Those frames remain listed as omitted from stance
scoring, have a separate `transition_frames` list, and are included in the
all-frame motion and noncontact-displacement measurements.

The solver converts a toe anchor into an ankle goal using the original foot's
world orientation. It projects a bounded common pelvis shift toward the legs'
reachable distance intervals, then solves each two-link chain with its original
knee bend direction as a pole hint. The geometrically reachable hip-to-ankle
distance is between `abs(thigh_length - shin_length)` and
`thigh_length + shin_length`. Unreachable goals are clamped and recorded rather
than stretching bones. Foot world orientation is restored subject to the same
joint-change cap. Swing legs compensate for pelvis movement where reachable.

The implementation writes sampled quaternion keys to a **copy** of the action.
It uses `bpy`/`mathutils` for pose updates and standard-library numerical helpers;
it does not load PyTorch, a diffusion model, or a GPU inference backend. This
separate CPU feature does not establish TRELLIS's peak T4 memory usage.

## Default limits

| Setting | Default | Meaning |
| --- | ---: | --- |
| `reference_height_m` | 0.08 m | Canonical toe-endpoint reference above the scene floor; not a claim that the mesh sole is 8 cm high. |
| `height_tolerance_m` | 0.065 m | Maximum original toe-height deviation for a candidate contact. |
| `max_horizontal_speed_m_s` | 0.45 m/s | Maximum original horizontal toe speed for a candidate. |
| `max_vertical_speed_m_s` | 0.40 m/s | Maximum original vertical toe speed for a candidate. |
| `min_stance_frames` | 3 | Shorter candidate runs are omitted as uncertain. |
| `ramp_frames` | 2 | Listed transition frames before/after stance. |
| `max_foot_correction_m` | 0.30 m | Cap on the requested toe-target displacement. Actual toe displacement is measured separately. |
| `max_pelvis_correction_m` | 0.12 m | Maximum pelvis translation magnitude. |
| `max_pelvis_step_m` | 0.025 m/frame | Maximum change in pelvis correction between samples. |
| `max_joint_correction_degrees` | 45° | Maximum local rotation change from the original pose; this is not an anatomical joint-angle limit. |
| `residual_tolerance_m` | 0.005 m | Anchor errors above this remain in the unsatisfied-frame list. |

Advanced Blender scripts can configure `RepairSettings` directly:

```python
from contact_repair import RepairSettings, repair_action

report = repair_action(rig, frames=109, fps=24,
                       settings=RepairSettings(max_pelvis_correction_m=0.08))
```

The rig must use the canonical `hips`, `thigh.L/R`, `shin.L/R`, and `foot.L/R`
names, a root hips bone, connected leg head/tail positions, quaternion channels,
and positive uniform armature scale. Bake active constraints or animation
drivers first. The solver supports different leg segment lengths; it does not
automatically discover an arbitrary skeleton's anatomy.

## Read the report

Every enabled job writes `contact_repair.json`, hashes it in the main receipt,
and includes the report in the Blender receipt. The original retarget alignment
metric is explicitly labelled `before_contact_repair`.

- `status` is `repaired`, `partially_repaired`, or `no_confident_contacts`.
  With no confident contacts, the original action is retained without changes.
- `contact_plan` lists intervals, anchors, selected frames, transitions, and
  omitted frames with reasons. A contact-frame count sums both feet.
- `before` and `after` contain mean/max/RMS horizontal anchor error, height
  error, horizontal stance sliding speed, required geometric reach residual,
  and ankle-to-anchor error.
- `limit_events` and `unsatisfied_contact_frames` expose capped or unresolved
  requests, including requests that remain unreachable after pelvis correction.
- `pelvis_corrections`, measured joint changes, measured segment-length change,
  and measured toe displacement make the actual adjustment inspectable.
- `all_frame_motion` and `noncontact_toe_displacement_m` expose effects outside
  the stance metric. Improving contact error can increase transition speed.
- `endpoint_pose` compares original and repaired joint rotation differences at
  the clip endpoints. **Loop continuity is not enforced**; revalidate a repaired
  clip before repeating it in a game. This feature does not replace the separate
  validated loop-export workflow.

## Actual Blender validation

The integration fixture uses a real weighted mesh and armature. Both thighs
change from 0.42 to 0.50 m, shins from 0.42 to 0.32 m, and feet from approximately
0.234 to 0.279 m. The mesh is moved into that altered rest shape before BVH
retargeting, then genuine before/after animated GLBs and a Blender project are
exported. The source BVH hash is checked again after processing.

For 109 samples at 24 fps, the fixed detector selected 140 foot-frames across
nine intervals and explicitly omitted 78 foot-frames. The reachable case gave:

| Measurement | Before | After |
| --- | ---: | ---: |
| Mean horizontal anchor error | 8.040 mm | Less than 0.001 mm |
| Mean contact-proxy height error | 21.064 mm | Less than 0.001 mm |
| RMS horizontal stance sliding speed | 0.09108 m/s | 0.00000307 m/s |
| Maximum pelvis correction | — | 0 m; no pelvis shift needed for this case |
| Maximum local joint correction | — | 28.36° |
| Maximum measured leg-length change | — | Less than 0.001 mm, numerical precision |

These near-zero residuals describe a reachable kinematic fixture and the chosen
contact proxies. They are not evidence of correct contact classification,
realistic balance, or production quality on arbitrary characters. In that same
run, noncontact toe displacement reached 52.2 mm; all-frame toe-speed RMS rose
from 1.358 to 1.421 m/s while maximum speed remained about 3.264 m/s.
The original cyclic fixture's endpoint joint rotation mismatch was about
`0.0000034°`; after contact repair it was `21.69°`. This measured result is why
the repaired clip is not presented as a seamless game loop. The separate
validated loop and action-library assets remain unchanged.

Separate stress cases remain explicit:

- A 5 mm target-shift cap and 0.5° joint cap left 107 stance foot-frames above
  the residual tolerance and reported the caps it hit.
- A deliberately lower reference plane with pelvis translation disabled left
  all 140 stance foot-frames unsatisfied. The maximum required reach residual
  remained about 154 mm; the report says `partially_repaired`.
- A lower-plane case with the normal pelvis cap used a measured 78.1 mm pelvis
  correction. Maximum required reach residual fell from 89.2 to 53.5 mm, while
  joint caps and 103 unresolved contact foot-frames remained reported.
- A reference plane with no confident contacts retained the original action.

Run the lightweight tests or actual Blender fixture:

```bash
python -m unittest discover -s tests -p test_contact_repair.py -v
CONTACT_REPAIR_RUN_BLENDER_TESTS=1 \
  python -m unittest discover -s tests -p test_contact_repair.py -v

# Persistent, reviewable fixture artifacts; the destination must not exist.
blender --background --factory-startup --disable-autoexec --threads 4 \
  --python-exit-code 1 --python tests/test_contact_repair.py -- \
  --blender-fixture outputs/contact_repair_fixture
```

The fixture writes `validation.json`, `before/character.glb`,
`after/character.glb`, and `contact_repair_fixture.blend`. It is synthetic test
material, not a captured performer. The numerical and pose tests validate
reach, hard limits, fixed contact scoring, altered proportions, source
preservation, and meaningful before/after improvement.

This pass is not a dynamic balance, friction, collision, force, or ragdoll
simulation. It does not repair mesh skin weights, detect a true sole shape,
handle uneven terrain, or guarantee contact timing. Inspect the preserved
original and repaired actions, especially transitions and clip endpoints.

Blender's [PoseBone API](https://docs.blender.org/api/4.3/bpy.types.PoseBone.html)
defines pose matrices in armature space; the implementation explicitly converts
to/from world space. The two-link solver is implemented here, rather than
depending on Blender's interactive IK constraint stack. All measurements above
come from executed Blender 4.3.2 fixture results.
