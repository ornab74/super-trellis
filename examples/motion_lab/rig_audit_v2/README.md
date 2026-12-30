# Actual rig stress audits

These four CPU Blender 4.3.2 runs separate original skin-data problems,
imported geometry, baseline degeneracy and posed deformation. The unchanged
[evidence_summary.json](evidence_summary.json) links the original execution
paths and source hashes; each subdirectory preserves the source, full JSON
reports, pose samples and log. Rendered cases also include an inspection scene.

| Fixture | Actual sampled frames | Result |
| --- | ---: | --- |
| [Known rigid skin](known_good/audit.json) | 13 | Edge ratios 0.99999933–1.00000068; no posed edge/area findings; limited anatomy coverage remains explicit |
| [Normalized weights, wrong joint](wrong_joint/audit.json) | 13 | Maximum edge ratio 2.932967; 6 overstretched edges in the worst sample |
| [Malformed original weights](raw_bad_weights/audit.json) | 13 | Two vertices with invalid weight sums, including one unweighted vertex, detected before importer normalization |
| [Unmodified Motion Studio character](motion_studio/audit.json) | 73 | Named major humanoid coverage; edge ratios 0.923873–1.000068; minimum valid area ratio 0.856436; no posed threshold violations |

## A normalized skin can still be wrong

![Actual Blender wrong-joint stress poses](wrong_joint/contact_sheet.png)

The correct two-bone fixture is a cube whose vertices all follow a single
rigid transform. The wrong-joint version assigns one corner to the other
joint while keeping the weights normalized. Weight-sum checks alone pass
both; the sampled geometry check exposes the distortion in the second.
Neither fixture has broad humanoid coverage, so neither receives an
unqualified anatomy pass.

## Baseline geometry is not new deformation

![Actual Blender Motion Studio stress poses](motion_studio/contact_sheet.png)

The unchanged procedural character contains 224 baseline degenerate or
numerically unreliable edges and 224 triangles. The audit records those as
baseline findings and excludes unreliable ratio denominators. Its review
reason is `degenerate_rest_geometry`, with zero posed threshold violations.
It does not falsely call tiny rest triangles newly collapsed during rigid
rotation, or interpret a reversed surface normal as volumetric inversion.

Default numerical review bounds are weight-sum tolerance `1e-4`, at most
eight positive influences, edge ratios within `0.25–2.0`, and area ratio at
least `0.10`. Actual target bones, local axes, angles, frames and offending
regions are recorded. Original GLB primitive-local indices and imported
Blender vertex indices are separate namespaces. Importer policy is explicit.

These are engineering inspection thresholds, not anatomical or aesthetic
certification. The audit does not test all source animation frames,
self-intersection, cloth, facial morphs, dynamic balance or arbitrary anatomy.

## Reproduce

From the repository root, with Blender installed:

```bash
RIG_AUDIT_RUN_BLENDER_TESTS=1 python tests/test_rig_audit.py

python forge/rig_audit.py \
  --input examples/motion_lab/validated_loop/character.glb \
  --output-root ./rig-audits --max-targets 12
```

The default CLI is report-only. Add `--gate` if review findings should return
exit 3. See [RIG_AUDIT.md](../../../docs/RIG_AUDIT.md) for supported inputs,
measurement semantics and limitations. Original execution paths in copied
reports are provenance, not external dependencies.
