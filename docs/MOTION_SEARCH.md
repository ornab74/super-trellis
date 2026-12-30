# Synthetic motion search

`forge/motion_search.py` is a CPU-only, deterministic experiment that authors
and evaluates a bounded family of walking motions. It requires the Python
standard library, not a GPU, API key or motion-generation model.

It is **synthetic animation**, not video-to-mocap reconstruction or recorded
human performance. The disclosed objective helps compare parameter choices;
it is not a human-perception quality score or a proof of dynamic balance.

## Run it

```bash
python forge/motion_search.py \
  --output-root ./motion-experiments \
  --candidates 2048 --samples 96 --seed 42 \
  --duration 4 --fps 24 --target-speed 0.75
```

The command prints bounded progress updates and returns a JSON result with
paths to a unique experiment directory. Rerunning never overwrites another
experiment. The Python interface is:

```python
from motion_search import run_search

result = run_search(
    output_root="./motion-experiments",
    candidates=2048,
    samples=96,
    seed=42,
    duration=4.0,
    fps=24,
    progress=lambda event: print(event, flush=True),
)
```

## Outputs and their different purposes

| File | Purpose |
|---|---|
| `best.bvh` | Fixed-duration cinematic clip. Its end is not assumed to match its beginning. |
| `best_loop.bvh` | Whole gait cycles plus a duplicate endpoint, suitable for a looping game animation after handling forward root travel. |
| `baseline.bvh` | The stated reference gait, retained for comparison. |
| `candidates.csv` | Every candidate's parameters, score and individual metrics. |
| `search_report.json` | Baseline, winner, top candidates, denser audit, loop timing, hashes and limitations. |

The exported BVH uses 17 canonical bone names, metres, Y-up, +Z forward and
Z/X/Y rotation channel order. Root `OFFSET` is zero; root position channels
contain absolute hip position. This avoids a one-metre ambiguity between
readers that handle a nonzero root offset differently.

## Retarget the loop without dropping its final key

Animation duration is the time between its first and last keys. The last
key closes the cycle and must survive the retarget/export step. Use the
duration returned by the search rather than the originally requested four
seconds:

```python
from motion_studio import run_job

motion = run_job(
    output_root="./motion-renders",
    mode="retarget",
    bvh=result["best_loop_bvh"],
    duration=result["loop_motion_studio_duration_s"],
    fps=24,
    render=False,
    physics=False,
)
```

The included experiment chooses four complete cycles. Its animation spans
**4.5 seconds** between 109 keys at 24 FPS. Motion Studio therefore receives
`duration=109/24`, approximately 4.541667 seconds, so it processes all 109
frames. The exported GLB's timestamps are slid to zero and span 0–4.5 seconds.
This is a different deliverable from the fixed four-second preview.

Choosing a whole number of cycles can lengthen or shorten the requested
duration. Rounding that cycle span to integer frame intervals then makes a
small additional cadence adjustment, recorded in the report. In the included
experiment, that cadence adjustment is approximately −0.081%.

## What is optimized

Nine parameters control cadence, stride, stance duty fraction, foot clearance,
pelvis height, vertical bounce, lateral sway, arm swing and torso lean.
The first 75% of candidates cover the space with seeded Halton samples.
The remaining 25% refine the current best with shrinking bounded Gaussian
perturbations. Candidate zero is an explicit in-bounds reference gait.

The authored foot has a world-stationary stance segment. Its swing uses a
quintic horizontal transition and a smooth lift with zero first/second
derivatives at the joins. Two-link leg IK solves the knee/hip angles, and an
inverse ankle rotation keeps the foot upright. Unreachable targets are
projected onto the reachable sphere and their residual is penalized.

The evaluator reconstructs foot endpoints from the resulting angles, then
measures reach error, endpoint penetration below the declared contact plane,
stance height/sliding, joint-limit excess, speed error, angular velocity and
acceleration. A geometric pelvis/support proxy and style regularizers add
small terms. Every term and normalization is visible in `evaluate()` and the
report. No mass distribution, torque, friction or active balance is simulated
by this search.

**Metric scope matters:** these are sampled analytic trajectories on the
canonical skeleton. They do not measure between-key BVH interpolation, final
skinned-mesh contact, an arbitrary retargeted character or gameplay foot IK.
Near-zero analytic stance sliding is expected when a reachable IK solution
satisfies the authored stationary-foot constraint. It is not evidence of
perfect mocap reconstruction.

## Measured included experiment

The [saved experiment](../examples/motion_lab/search_2048/search_report.json)
contains **2,048 distinct parameter vectors**, seed 42 and 96 evaluation
samples per cycle. Its winner also receives a 240-sample audit. The observed
CPU search took approximately ten seconds in the development environment;
Colab timing is not guaranteed.

| Comparison at the search resolution | Baseline | Selected candidate |
|---|---:|---:|
| Disclosed heuristic score, lower is better | 0.379448 | 0.094753 |
| Forward speed | 0.7500 m/s | 0.7518 m/s |
| Joint angular acceleration RMS | 24.421 rad/s² | 15.222 rad/s² |
| Reach residual | 0 | 0 |
| Joint-limit excess | 0 | 0 |

The best broad-search score was 0.130700; local refinement lowered it to
0.094753. The evidence does not establish that all 2,048 evaluations were
necessary, nor that a percentage change in this objective is an equal change
in perceived animation quality.

![Saved candidate-search progress](../examples/motion_lab/search_2048/search_progress.png)

The [loop validation](../examples/motion_lab/validated_loop/loop_validation.json)
separately decodes the real exported GLB. It verifies the 0–4.5 second key
span, matching quaternion endpoints, tiny nonroot translation differences and
the intended approximately 3.3802 m of forward root travel. The
[game starter](GAME_STARTER.md) removes the accumulated travel while retaining
periodic sway and synchronizes its controller speed with the measured clip
speed.

## Useful next experiments

Add destination-rig contact repair, compare complete rendered cycles, and
evaluate a wider range of body proportions before increasing the search
count. Raising `--candidates` alone does not add new actions, learn from human
motion or solve terrain contact. Those are separate engineering tasks in the
[40-idea catalogue](CREATION_LAB_ROADMAP.md).
