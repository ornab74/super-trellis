# CPU rig and deformation audit

The rig audit inspects a **skinned GLB** without modifying it. It reads original
skin weights and joint hierarchy before import, then uses headless CPU Blender
to measure a bounded set of independent bend/twist poses. It writes numerical
evidence, affected bone regions and a contact sheet rendered from the actual
evaluated geometry.

This is an optional review tool. A threshold finding is not automatically an
artistic defect: intentional squash/stretch, stylized anatomy and unusual bind
poses need judgment. Conversely, a result within the tested thresholds is not
a certification of anatomical correctness, dynamic balance or production rig
quality. No neural model, GPU or API key is needed.

## Run it

Install Blender 4.3 or newer and run from the repository root:

```bash
python forge/rig_audit.py \
  --input character.glb \
  --output-root outputs/rig-audits
```

The default renders `contact_sheet.png` and uses two CPU threads. `--no-render`
runs the same skin and deformation checks without creating the image or Blender
contact-sheet scene. Use `--blender-bin /absolute/path/to/blender` if necessary.

The launcher creates a new `rig-audit-<UTC>-<random>/` directory for every
attempt. It copies and hashes the source, runs Blender with factory startup and
automatic script execution disabled, and records failure receipts/logs if the
worker fails. A separate derived import copy omits decorative materials,
textures and source animation; geometry, skin data and the original source
copy are retained. The source hash is checked again after a completed audit.

### Optional gate

Normal execution returns a report even when findings need review. Add `--gate`
only if your pipeline should stop on the recorded thresholds or limited pose
coverage:

```bash
python forge/rig_audit.py \
  --input character.glb --output-root outputs/rig-audits \
  --max-edge-ratio 2.0 --min-edge-ratio 0.25 \
  --min-area-ratio 0.10 --max-outlier-fraction 0.0 \
  --gate
```

Exit codes are **0** for a completed report, **3** when the requested gate needs
review, and **2** for input/tool/worker errors. The JSON result includes
`status`, `job_dir`, `report`, `preview`, `decision`, `review_required` and
`gate`. `preview` is an absolute PNG path or `null`. `gate.reasons` separates
original skin/hierarchy findings, imported weight findings, unreliable rest
geometry, posed surface thresholds and limited coverage.

The Python interface used by integrations is:

```python
from rig_audit import Thresholds, run_audit

result = run_audit(
    input_glb="character.glb",
    output_root="outputs/rig-audits",
    blender_bin=None,
    render=True,
    gate=False,
    thresholds=Thresholds(),
    bend_degrees=45.0,
    twist_degrees=30.0,
    max_targets=10,
    bones=None,
    threads=2,
    timeout=1200,
)
```

`run_audit` returns the findings; the CLI applies the optional exit-code gate.
The Colab integration leaves `RUN_RIG_AUDIT` off by default and uses report-only
review when enabled. Audit results are a separate saved stage, so an audit
finding does not overwrite the character or discard earlier generation work.

## Original skin and hierarchy checks

`source_skin.json` comes from the original GLB's accessors, **before Blender can
normalize, merge or repair weights**. Checks include:

- Per-vertex weight sums, negative/nonfinite weights and unweighted vertices.
- Positive influence counts and the configured influence budget.
- Duplicate positive contributions from the same joint and out-of-range joint
  indices, including additional `JOINTS_n`/`WEIGHTS_n` sets.
- Joint-node references, parent relationships, hierarchy cycles and multiple
  parents. Invalid hierarchy/indices or nonfinite weights prevent the pose
  worker from running; the report explains that limited coverage.

The reader supports interleaved accessors, sparse accessors and normalized
unsigned-byte/short weights. The word *normalized* in an accessor also has a
data-format meaning—integer conversion into a floating-point range—which is
separate from checking whether a vertex's weights sum to one. Eight influences
are the audit's default project budget, not a universal glTF limit.

The audit is not a complete glTF validator. Inputs must be self-contained,
uncompressed triangle-mesh GLBs. Draco/meshopt data and GPU-instanced meshes
must be decompressed/expanded before this audit. Bounds are 256 MiB per file,
200,000 instanced source/imported vertices, 400,000 triangles, eight skins,
256 joints per skin and 2,048 source nodes. These bounds keep CPU work finite;
larger assets should be simplified or audited in separate parts.

## Rest baseline and sampled poses

The baseline is the **imported Blender armature rest pose**, with identity pose
deltas, zero morph weights and no source-animation playback. The importer policy
is explicitly recorded: `guess_original_bind_pose=True`,
`bone_heuristic="BLENDER"`, and viewport bone-shape meshes disabled. This avoids
silently counting an importer-created control mesh as character geometry.

For each selected bone, the worker independently samples:

- Local **X and Z bends at −45° and +45°**.
- Local **Y twists at −30° and +30°**.

`--bend-degrees` and `--twist-degrees` adjust these magnitudes within 5–90°.
Other bones reset to rest before each sample. The default is at most ten
targets: one rest frame plus up to 60 stress frames. `--max-targets` accepts
1–12, so the maximum is 73 frames. These are frame indices of the audit battery,
not frames taken from the input animation. `pose_samples.json` records every
sample's requested transform, actual bone quaternion, world-space head/tail,
vertex displacement and mesh measurements.

Automatic selection recognizes named major humanoid roles: spine, chest,
left/right upper arms, forearms, thighs and shins. Missing or ambiguous roles,
the target cap, or rotations that do not measurably affect geometry produce
**limited coverage**, not a pass. Unrecognized rigs still receive a bounded
generic weighted-bone battery. Repeat `--bone ExactImportedName` for explicit
targets; custom targets remain labelled as limited anatomical coverage.

Even a fully named rig is not known to have anatomically correct local axes or
joint limits. `anatomical_limits_verified` remains false. Fingers, face, source
clips, combined multi-joint extremes, cloth, contact and collisions are outside
this battery. Unskinned scene objects are listed as excluded, rather than
counted as unweighted vertices of the bound mesh.

## What the deformation measurements mean

The worker reads **evaluated mesh geometry with the armature applied**, holds
triangle connectivity fixed, and compares it with the rest baseline. A change
of vertex count or connectivity stops the comparison instead of inventing an
index correspondence.

For each valid rest edge:

\[
r_e = \frac{\text{posed edge length}}{\text{rest edge length}}.
\]

For each valid rest triangle:

\[
r_A = \frac{\text{posed unsigned triangle area}}{\text{rest unsigned triangle area}}.
\]

Distances are in metres and areas in square metres after the imported object's
world transform. Ratios are dimensionless. The report includes extrema,
quantiles, RMS log edge strain, outlier fractions and offending vertices/faces.
Bone-region summaries use the dominant imported weight at affected vertices;
they are localization hints, not a claim that one bone caused every defect.

**A normal changing direction is not labelled an inversion.** Rigid rotation
can reverse a triangle's world normal while preserving every edge and area.
The unsigned-area method deliberately does not claim to detect reflected
triangles, inverted volumes, self-intersection or interpenetration.

### Default review thresholds

| Setting | Default | Meaning |
| --- | --- | --- |
| `weight_sum_tolerance` | `0.0001` | Maximum absolute error from a per-vertex sum of one |
| `max_influences` | `8` | Project budget for strictly positive weights per vertex |
| `max_edge_ratio` | `2.0` | Edge more than twice its rest length is an outlier |
| `min_edge_ratio` | `0.25` | Edge below one quarter of its rest length is an outlier |
| `min_area_ratio` | `0.10` | Triangle below one tenth of its rest area is a collapse finding |
| `max_outlier_fraction` | `0.0` | By default, any valid edge/triangle outlier requests review |

The allowed outlier fraction is checked separately for edges and triangles in
each posed mesh. A larger fraction can accommodate intentional stylization,
but should be a deliberate project choice. Raw skin/hierarchy findings,
unreliable rest geometry and limited coverage still request review.

Already degenerate or numerically unreliable rest elements are **reported
separately and excluded from deformation ratios**. The length tolerance is
`max(1e-12, rest_bbox_diagonal * 1e-7)` metres. The area floor is the larger of
its square and `epsilon * longest_triangle_edge / 2`, which also excludes
nearly collinear triangles whose tiny altitude is unreliable under Blender's
floating-point transforms. This prevents a microscopic rest triangle rounding
to zero under a rigid rotation from being sold as a new deformation collapse.
The applied tolerance is recorded per imported mesh.

## Evidence and visual interpretation

| Artifact | Contents |
| --- | --- |
| `audit.json` | Source hash, thresholds, original skin findings, posed summary, coverage, gate reasons and artifact hashes |
| `source_skin.json` | Raw GLB hierarchy and per-primitive skin statistics |
| `pose_samples.json` | Every actual sampled audit frame and per-mesh measurements |
| `pose_report.json` | Blender/importer policy, coverage, rest geometry, imported weights and affected regions |
| `contact_sheet.png` | Actual CPU-rendered evaluated geometry: rest plus three poses ranked by outlier fraction, then count/frame |
| `audit_scene.blend` | Editable contact-sheet snapshot scene; not a reconstructed source-animation timeline |
| `source.glb` | Unmodified copy of the input |
| `audit_input.glb` | Derived geometry/skin import copy with decorative materials and source animations omitted |
| `job.json`, `blender.log` | Settings and worker execution evidence |

The contact sheet uses a fixed view and scale across its panels. **Blue** means
no measured threshold at that vertex, **amber** marks edge outliers, **red**
marks low area ratios, and **magenta** marks imported weight defects. Colors
interpolate across faces for visibility; counts and exact offending indices in
JSON are the authoritative measurements. Tiny baseline elements may remain
visually imperceptible and are reported in the rest-geometry section.

There are two index namespaces. Raw findings identify the GLB node, mesh,
primitive and primitive-local vertex index. Posed findings identify a Blender
object and its imported vertex/triangle indices. Importer merging or splitting
can change these indices; the audit does not pretend they are interchangeable.

## Validation

The tests include an analytically rigid cube bound to one joint and a second
fixture with one corner intentionally bound to the wrong joint. Both have valid
normalized raw weights, so a difference must come from actual posed geometry.
Real Blender 4.3.2 CPU runs keep the good fixture's edge ratios within numerical
precision of one and detect the wrong-joint fixture's stretch. Their two-bone
anatomy is correctly reported as limited coverage even when geometry is clean.

Additional tests cover original unweighted/unnormalized data, integer and sparse
accessors, hierarchy failure, known area collapse, rigid normal reversal and
near-degenerate baseline triangles. Enable the real Blender fixture check with:

```bash
RIG_AUDIT_RUN_BLENDER_TESTS=1 \
  python -m unittest discover -s tests -p 'test_rig_audit.py' -v
```

These checks validate specific numerical invariants and known defect fixtures.
They are not a perceptual benchmark for all humanoids or a replacement for
reviewing shoulders, knees, hips and clothing on your own asset.

## Implementation references

- [Rig audit launcher and measurements](../forge/rig_audit.py)
- [CPU Blender worker](../forge/blender_rig_audit.py)
- [Known geometry and skin fixtures](../tests/test_rig_audit.py)
- [Khronos glTF 2.0 skin and accessor specification](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html#skins)
- [Blender 4.3 evaluated dependency-graph geometry](https://docs.blender.org/api/4.3/bpy.types.Depsgraph.html)
