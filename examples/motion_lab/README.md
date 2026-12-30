# Creation Lab execution evidence

These are actual generated files and execution receipts, not concept art.
The supplied character is original procedural geometry. Its motion is
synthetic kinematic animation; it is not a TRELLIS-generated character or a
recorded human performance.

| Directory | What it preserves |
|---|---|
| [`search_2048`](search_2048/search_report.json) | 2,048 distinct gait candidates, a valid baseline, selected finite/loop BVHs, complete CSV scores and search plot. |
| [`validated_walk`](validated_walk/README.md) | The exact original four-second Blender CPU render, editable scene, animated GLB, copied source BVH, actual Bullet samples and hashes. |
| [`validated_loop`](validated_loop/README.md) | A later corrected-root, whole-cycle export with 109 keys and independently decoded GLB endpoint/timing checks. |
| [`playable_game`](playable_game/README.md) | A portable game project built from the verified loop and run through actual Godot import, skeletal playback and controller-physics checks. |

[![Actual Blender render](validated_walk/poster.png)](validated_walk/preview.mp4)

## Evidence boundaries

The finite video and the complete-cycle game animation are deliberately
different exports. The archived finite render keeps its exact original input
and receipts. A later correction made the search BVH's raw root-height
convention portable and added a separate complete-cycle loop. Both retain the
same selected gait parameters; the loop records its small cadence adjustment.

The search objective measures sampled analytic IK trajectories. The retarget
checks measure mapped skeletons after documented translation/scale alignment.
The GLB check measures actual encoded animation endpoints and timestamps.
The Godot check measures actual import, bone motion and capsule physics.
These are distinct tests; none establishes exact mesh-foot contact on arbitrary
characters or a full T4 neural-generation memory peak.

The character is animated kinematically. The independent prop showcase uses
actual Bullet rigid-body simulation. The MP4 is silent.

See [`validation_summary.json`](validation_summary.json), the
[motion guide](../../docs/MOTION_STUDIO.md),
[search guide](../../docs/MOTION_SEARCH.md),
[game guide](../../docs/GAME_STARTER.md), and
[40-idea catalogue](../../docs/CREATION_LAB_ROADMAP.md).
