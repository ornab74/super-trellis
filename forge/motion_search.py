#!/usr/bin/env python3
"""Deterministic, CPU-only search for a contact-aware synthetic walking clip.

This authors motion; it does not infer motion from video, train a model, or
claim dynamic stability. Candidate scores use forward kinematics of the exact
BVH skeleton we export. Distances are metres, angles radians internally, Y is
up and +Z is forward. No GPU, API key, or third-party Python package is needed.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import random
import time
from typing import Callable
import uuid


VERSION = "1.1"
TAU = math.tau
UPPER_LEG = LOWER_LEG = 0.42
ANKLE_HEIGHT = 0.16
TOE_DROP = 0.08
TOE_FORWARD = 0.22
GROUND_Y = ANKLE_HEIGHT - TOE_DROP

# BVH positions are canonical bone heads, not segment lengths. The hierarchy
# exactly matches Motion Studio; the import maps (x,y,z) to Blender (x,-z,y).
BONES = (
    ("hips", None, (0., 1., 0.), (0., 1.12, 0.)),
    ("spine", "hips", (0., 1.12, 0.), (0., 1.38, 0.)),
    ("chest", "spine", (0., 1.38, 0.), (0., 1.60, 0.)),
    ("neck", "chest", (0., 1.60, 0.), (0., 1.72, 0.)),
    ("head", "neck", (0., 1.72, 0.), (0., 1.96, 0.)),
    ("upper_arm.L", "chest", (.20, 1.55, 0.), (.58, 1.55, 0.)),
    ("forearm.L", "upper_arm.L", (.58, 1.55, 0.), (.92, 1.55, 0.)),
    ("hand.L", "forearm.L", (.92, 1.55, 0.), (1.09, 1.55, 0.)),
    ("upper_arm.R", "chest", (-.20, 1.55, 0.), (-.58, 1.55, 0.)),
    ("forearm.R", "upper_arm.R", (-.58, 1.55, 0.), (-.92, 1.55, 0.)),
    ("hand.R", "forearm.R", (-.92, 1.55, 0.), (-1.09, 1.55, 0.)),
    ("thigh.L", "hips", (.13, 1., 0.), (.13, .58, 0.)),
    ("shin.L", "thigh.L", (.13, .58, 0.), (.13, .16, 0.)),
    ("foot.L", "shin.L", (.13, .16, 0.), (.13, .08, .22)),
    ("thigh.R", "hips", (-.13, 1., 0.), (-.13, .58, 0.)),
    ("shin.R", "thigh.R", (-.13, .58, 0.), (-.13, .16, 0.)),
    ("foot.R", "shin.R", (-.13, .16, 0.), (-.13, .08, .22)),
)


@dataclass(frozen=True)
class Gait:
    cycle_hz: float = .90
    stride: float = .50
    duty: float = .60
    clearance: float = .08
    pelvis_drop: float = .075
    bounce: float = .018
    sway: float = .020
    arm_swing: float = .38
    lean: float = .07

    @property
    def speed(self) -> float:
        return self.stride * self.cycle_hz / self.duty


BOUNDS = {
    "cycle_hz": (.72, 1.18), "stride": (.32, .62), "duty": (.55, .70),
    "clearance": (.035, .115), "pelvis_drop": (.045, .125),
    "bounce": (.001, .025), "sway": (.015, .075),
    "arm_swing": (.18, .55), "lean": (.015, .13),
}


def finite(value: float, name: str, lower: float, upper: float) -> float:
    value = float(value)
    if not math.isfinite(value) or not lower <= value <= upper:
        raise ValueError(f"{name} must be finite and between {lower} and {upper}")
    return value


def clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


def mm(a, b):
    return tuple(tuple(sum(a[i][k] * b[k][j] for k in range(3))
                       for j in range(3)) for i in range(3))


def mv(a, v):
    return tuple(sum(a[i][j] * v[j] for j in range(3)) for i in range(3))


def rotation_zxy(z: float, x: float, y: float):
    """Intrinsic BVH Z, X, Y channel composition, using radians."""
    cz, sz, cx, sx, cy, sy = math.cos(z), math.sin(z), math.cos(x), math.sin(x), math.cos(y), math.sin(y)
    return ((cz*cy-sz*sx*sy, -sz*cx, cz*sy+sz*sx*cy),
            (sz*cy+cz*sx*sy, cz*cx, sz*sy-cz*sx*cy),
            (-cx*sy, sx, cx*cy))


def leg_ik(dx: float, dy: float, dz: float) -> dict:
    """Two-link IK with a forward-facing knee and an upright foot.

    Unreachable targets are projected onto the reachable sphere. The residual
    is reported, and therefore penalised by the search, rather than hidden.
    """
    radius = math.sqrt(dx*dx + dy*dy + dz*dz)
    reachable = clamp(radius, 1.e-7, UPPER_LEG + LOWER_LEG - 1.e-8)
    scale = reachable / max(radius, 1.e-12)
    px, py, pz = dx * scale, dy * scale, dz * scale
    roll = math.atan2(px, -py)
    plane_y = -math.hypot(px, py)
    knee = math.acos(clamp((reachable*reachable - UPPER_LEG**2 - LOWER_LEG**2)
                           / (2 * UPPER_LEG * LOWER_LEG), -1., 1.))
    hip = math.atan2(-pz, -plane_y) - math.atan2(LOWER_LEG * math.sin(knee),
                                               UPPER_LEG + LOWER_LEG * math.cos(knee))
    total = hip + knee
    # inverse(Rz(roll) Rx(total)), decomposed into the exported ZXY order.
    ankle_x = math.asin(clamp(-math.sin(total) * math.cos(roll), -1., 1.))
    ankle_z = math.atan2(-math.sin(roll), math.cos(total) * math.cos(roll))
    ankle_y = math.atan2(-math.sin(total) * math.sin(roll), math.cos(total))
    return {"hip": (roll, hip, 0.), "knee": (0., knee, 0.),
            "ankle": (ankle_z, ankle_x, ankle_y),
            "reach_error": abs(radius - reachable)}


def leg_fk(solution: dict) -> tuple:
    """Actual ankle and toe positions relative to the hip, from joint angles."""
    roll, hip, _ = solution["hip"]
    knee = solution["knee"][1]
    down = -UPPER_LEG * math.cos(hip) - LOWER_LEG * math.cos(hip + knee)
    ankle = (-math.sin(roll)*down, math.cos(roll)*down,
             -UPPER_LEG*math.sin(hip)-LOWER_LEG*math.sin(hip+knee))
    # The ankle solution cancels the leg rotation. Use the composed matrix
    # here anyway: orientation mistakes must affect the evaluated toe path.
    orient = mm(rotation_zxy(roll, hip+knee, 0.), rotation_zxy(*solution["ankle"]))
    toe_offset = mv(orient, (0., -TOE_DROP, TOE_FORWARD))
    toe = tuple(ankle[i] + toe_offset[i] for i in range(3))
    return ankle, toe


def foot_target(phase: float, gait: Gait) -> tuple:
    """Local ankle target; stance moves backwards at exactly root velocity.

    The quintic horizontal swing matches stance velocity and acceleration at
    both ends. The sixth-order lift has zero first and second derivative at
    takeoff and landing, avoiding the sharp joins in a sine-only gait.
    """
    phase %= 1.
    if phase < gait.duty:
        return (ANKLE_HEIGHT, gait.stride * (.5 - phase / gait.duty), True)
    u = (phase - gait.duty) / (1. - gait.duty)
    swing_seconds = (1. - gait.duty) / gait.cycle_hz
    smooth = u*u*u * (10. + u * (-15. + 6.*u))
    dz = -gait.speed * swing_seconds
    z = -gait.stride/2 + dz*u + (gait.stride-dz)*smooth
    y = ANKLE_HEIGHT + gait.clearance * 64.*u**3*(1.-u)**3
    return y, z, False


def pose_at(t: float, gait: Gait) -> dict:
    phase = (t * gait.cycle_hz) % 1.
    root = (gait.sway * math.sin(TAU*phase),
            -gait.pelvis_drop + gait.bounce*math.cos(2*TAU*phase),
            gait.speed*t)
    angles = {name: (0., 0., 0.) for name, _, _, _ in BONES}
    angles["spine"] = (0., gait.lean*.4, 0.)
    angles["chest"] = (0., gait.lean*.6, 0.)
    angles["neck"] = (0., -gait.lean*.4, 0.)
    angles["head"] = (0., -gait.lean*.6, 0.)
    feet = []
    for side, shift, sign in (("L", 0., 1.), ("R", .5, -1.)):
        ankle_y, ankle_z, stance = foot_target(phase+shift, gait)
        solution = leg_ik(-root[0], ankle_y-(1.+root[1]), ankle_z)
        angles[f"thigh.{side}"] = solution["hip"]
        angles[f"shin.{side}"] = solution["knee"]
        angles[f"foot.{side}"] = solution["ankle"]
        angles[f"upper_arm.{side}"] = (-sign*math.radians(80), 0., gait.arm_swing*math.cos(TAU*phase))
        angles[f"forearm.{side}"] = (-sign*math.radians(6), 0., 0.)
        ankle, toe = leg_fk(solution)
        offset = (root[0] + sign*.13, 1.+root[1], root[2])
        feet.append({"side": side, "stance": stance, "reach_error": solution["reach_error"],
                     "ankle": tuple(offset[i]+ankle[i] for i in range(3)),
                     "toe": tuple(offset[i]+toe[i] for i in range(3))})
    return {"root": root, "angles": angles, "feet": feet}


def rms(values) -> float:
    values = list(values)
    return math.sqrt(sum(v*v for v in values) / max(1, len(values)))


def evaluate(gait: Gait, *, samples: int = 72, target_speed: float = .75) -> dict:
    """Score one full cycle from exported angles, with physical units in output.

    Support margin is only a geometric pelvis/foot proxy, not centre-of-mass
    dynamics. Scores are project heuristics, not a human-perception benchmark.
    """
    dt = 1. / (gait.cycle_hz * samples)
    frames = [pose_at(i*dt, gait) for i in range(samples+1)]
    reach, penetration, contact_error, slip, support, angle_limits = [], [], [], [], [], []
    leg_channels = []
    for index, frame in enumerate(frames[:-1]):
        active = []
        channels = []
        for foot in frame["feet"]:
            reach.append(foot["reach_error"])
            penetration.append(max(0., GROUND_Y-foot["toe"][1]))
            if foot["stance"]:
                contact_error.append(foot["toe"][1]-GROUND_Y)
                active.append(foot)
            next_foot = frames[index+1]["feet"][0 if foot["side"] == "L" else 1]
            if foot["stance"] and next_foot["stance"]:
                slip.append(math.hypot(next_foot["toe"][0]-foot["toe"][0],
                                       next_foot["toe"][2]-foot["toe"][2]) / dt)
            side = foot["side"]
            hip, knee, ankle = (frame["angles"][f"{bone}.{side}"] for bone in ("thigh", "shin", "foot"))
            angle_limits.extend([max(0., abs(hip[0])-.30), max(0., -1.40-hip[1], hip[1]-.70),
                                 max(0., knee[1]-2.20), max(0., abs(ankle[1])-1.35)])
            channels.extend((*hip, knee[1], *ankle))
        leg_channels.append(channels)
        if active:
            # Conservative foot-width proxy, union represented by its bounds.
            left = min(f["ankle"][0] for f in active)-.07
            right = max(f["ankle"][0] for f in active)+.07
            support.append(max(0., left-frame["root"][0], frame["root"][0]-right))
    velocities, accelerations = [], []
    for i, row in enumerate(leg_channels):
        previous, following = leg_channels[(i-1) % samples], leg_channels[(i+1) % samples]
        velocities.extend((following[j]-previous[j])/(2*dt) for j in range(len(row)))
        accelerations.extend((following[j]-2*row[j]+previous[j])/(dt*dt) for j in range(len(row)))
    loop_error = max(abs(frames[0]["angles"][name][axis]-frames[-1]["angles"][name][axis])
                     for name, _, _, _ in BONES for axis in range(3))
    metrics = {
        "speed_m_s": gait.speed, "speed_error_m_s": abs(gait.speed-target_speed),
        "reach_error_rms_m": rms(reach), "reach_error_max_m": max(reach),
        "toe_penetration_rms_m": rms(penetration), "toe_penetration_max_m": max(penetration),
        "stance_height_error_rms_m": rms(contact_error), "stance_slide_rms_m_s": rms(slip),
        "pelvis_support_proxy_rms_m": rms(support), "joint_limit_excess_rms_rad": rms(angle_limits),
        "joint_velocity_rms_rad_s": rms(velocities), "joint_acceleration_rms_rad_s2": rms(accelerations),
        "cycle_closure_error_rad": loop_error,
    }
    terms = {
        "reach": 12*(metrics["reach_error_rms_m"]/.01)**2,
        "penetration": 8*(metrics["toe_penetration_rms_m"]/.005)**2,
        "contact": 4*(metrics["stance_height_error_rms_m"]/.01)**2,
        "sliding": 6*(metrics["stance_slide_rms_m_s"]/.03)**2,
        "limits": 2*(metrics["joint_limit_excess_rms_rad"]/.1)**2,
        "speed": 8*(metrics["speed_error_m_s"]/target_speed)**2,
        "support_proxy": .15*(metrics["pelvis_support_proxy_rms_m"]/.03)**2,
        "velocity": .08*(metrics["joint_velocity_rms_rad_s"]/3.)**2,
        "acceleration": .10*(metrics["joint_acceleration_rms_rad_s2"]/30.)**2,
        "clearance": .08*((gait.clearance-.065)/.04)**2,
        "arm_balance": .03*((gait.arm_swing-.7*gait.stride)/.2)**2,
        "lean": .03*((gait.lean-.08*gait.speed)/.07)**2,
        "cycle_closure": 20*(loop_error/.01)**2,
    }
    return {"score": sum(terms.values()), "metrics": metrics, "score_terms": terms}


def halton(index: int, base: int) -> float:
    value, fraction = 0., 1.
    while index:
        fraction /= base
        value += fraction*(index % base)
        index //= base
    return value


def choose_candidate(index: int, candidates: int, seed: int, best: Gait, rng: random.Random) -> Gait:
    broad = max(1, int(candidates*.75))
    values = {}
    for dim, (name, (low, high)) in enumerate(BOUNDS.items()):
        if index < broad:
            unit = (halton(index+1, (2,3,5,7,11,13,17,19,23)[dim])
                    + halton(seed+1, (29,31,37,41,43,47,53,59,61)[dim])) % 1.
            values[name] = low + (high-low)*unit
        else:
            progress = (index-broad) / max(1, candidates-broad-1)
            radius = (.16*(1.-progress)+.018)*(high-low)
            values[name] = clamp(rng.gauss(getattr(best, name), radius), low, high)
    return Gait(**values)


def loop_variant(gait: Gait, *, duration: float = 4., fps: int = 24) -> dict:
    """Retiming to integer frames changes cadence slightly, with explicit metadata.

    A duplicate endpoint is required because animation duration is the time
    between first/last keys. A cyclic pose alone does not make a truncated
    four-second clip loop. Root forward travel remains deliberate locomotion.
    """
    cycles = max(1, round(duration*gait.cycle_hz))
    intervals = max(2, round(cycles/gait.cycle_hz*fps))
    authored = replace(gait, cycle_hz=cycles*fps/intervals)
    end = intervals/fps
    first, last = pose_at(0., authored), pose_at(end, authored)
    closure = max(abs(first["angles"][name][axis]-last["angles"][name][axis])
                  for name, _, _, _ in BONES for axis in range(3))
    return {"gait": authored, "cycles": cycles, "frame_count": intervals+1,
            "keyframe_duration_s": end, "motion_studio_duration_s": (intervals+1)/fps,
            "pose_closure_max_rad": closure, "root_vertical_closure_m": abs(first["root"][1]-last["root"][1]),
            "root_forward_travel_m": authored.speed*end,
            "cadence_change_percent": 100*(authored.cycle_hz/gait.cycle_hz-1.)}


def bvh_text(gait: Gait, *, duration: float = 4., fps: int = 24, loop: bool = False) -> str:
    duration = finite(duration, "duration", .5, 30.)
    if isinstance(fps, bool) or not isinstance(fps, int) or not 8 <= fps <= 60:
        raise ValueError("fps must be an integer between 8 and 60")
    by_name = {bone[0]: bone for bone in BONES}
    children = {bone[0]: [other[0] for other in BONES if other[1] == bone[0]] for bone in BONES}
    order, lines = [], ["HIERARCHY"]

    def joint(name, depth=0):
        _, parent, head, tail = by_name[name]
        indent = "  "*depth
        lines.extend([f"{indent}{'ROOT' if parent is None else 'JOINT'} {name}", f"{indent}{{"])
        parent_head = by_name[parent][2] if parent else head
        # Zero root OFFSET + absolute root position avoids readers disagreeing
        # about whether a nonzero root offset is added to position channels.
        offset = tuple(head[i]-parent_head[i] for i in range(3))
        lines.append(indent + "  OFFSET " + " ".join(f"{v:.8f}" for v in offset))
        lines.append(indent + ("  CHANNELS 6 Xposition Yposition Zposition Zrotation Xrotation Yrotation"
                               if parent is None else "  CHANNELS 3 Zrotation Xrotation Yrotation"))
        order.append(name)
        for child in children[name]:
            joint(child, depth+1)
        if not children[name]:
            lines.extend([indent+"  End Site", indent+"  {", indent+"    OFFSET " +
                          " ".join(f"{tail[i]-head[i]:.8f}" for i in range(3)), indent+"  }"])
        lines.append(indent+"}")

    joint("hips")
    if loop:
        variant = loop_variant(gait, duration=duration, fps=fps)
        gait, count = variant["gait"], variant["frame_count"]
    else:
        count = int(round(duration*fps))
    lines.extend(["MOTION", f"Frames: {count}", f"Frame Time: {1/fps:.10f}"])
    for index in range(count):
        pose = pose_at(index/fps, gait)
        values = [pose["root"][0], 1.+pose["root"][1], pose["root"][2]]
        for name in order:
            values.extend(math.degrees(value) for value in pose["angles"][name])
        lines.append(" ".join(f"{value:.8f}" for value in values))
    return "\n".join(lines)+"\n"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_search(*, output_root: str | Path, candidates: int = 2048, seed: int = 42,
               duration: float = 4., fps: int = 24, target_speed: float = .75,
               samples: int = 72, progress: Callable[[dict], None] | None = None) -> dict:
    """Evaluate candidates and write a unique, self-contained experiment folder."""
    for name, value, lo, hi in (("candidates", candidates, 2, 100000), ("seed", seed, 0, 2**31-1),
                               ("fps", fps, 8, 60), ("samples", samples, 24, 240)):
        if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
            raise ValueError(f"{name} must be an integer between {lo} and {hi}")
    duration = finite(duration, "duration", .5, 30.)
    target_speed = finite(target_speed, "target_speed", .4, 1.2)
    root = Path(output_root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    job = root / ("search-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8])
    job.mkdir()
    started = time.monotonic()
    baseline = Gait()
    baseline_result = evaluate(baseline, samples=samples, target_speed=target_speed)
    best, best_result, best_index = baseline, baseline_result, 0
    records = []
    rng = random.Random(seed)
    for index in range(candidates):
        gait = baseline if index == 0 else choose_candidate(index, candidates, seed, best, rng)
        result = baseline_result if index == 0 else evaluate(gait, samples=samples, target_speed=target_speed)
        record = {"candidate": index, "phase": "baseline" if index == 0 else
                  ("coverage" if index < int(candidates*.75) else "refinement"),
                  **result, "parameters": asdict(gait)}
        records.append(record)
        if result["score"] < best_result["score"]:
            best, best_result, best_index = gait, result, index
        if progress and (index == 0 or (index+1) % 128 == 0 or index+1 == candidates):
            progress({"evaluated": index+1, "total": candidates, "best_score": best_result["score"]})
    # A denser audit checks whether the selected coarse-sampled candidate hid
    # contact errors between samples. It does not silently alter the winner.
    audit_samples = min(240, samples*3)
    audit = evaluate(best, samples=audit_samples, target_speed=target_speed)
    files = {"best_bvh": job/"best.bvh", "best_loop_bvh": job/"best_loop.bvh", "baseline_bvh": job/"baseline.bvh",
             "candidates_csv": job/"candidates.csv", "report": job/"search_report.json"}
    files["best_bvh"].write_text(bvh_text(best, duration=duration, fps=fps), encoding="utf-8")
    files["best_loop_bvh"].write_text(bvh_text(best, duration=duration, fps=fps, loop=True), encoding="utf-8")
    files["baseline_bvh"].write_text(bvh_text(baseline, duration=duration, fps=fps), encoding="utf-8")
    metric_names = list(baseline_result["metrics"])
    with files["candidates_csv"].open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["candidate", "phase", "score", *BOUNDS, *metric_names],
                                lineterminator="\n")
        writer.writeheader()
        for record in records:
            writer.writerow({"candidate": record["candidate"], "phase": record["phase"], "score": record["score"],
                             **record["parameters"], **record["metrics"]})
    loop = loop_variant(best, duration=duration, fps=fps)
    loop_gait = loop.pop("gait")
    start, clip_end = pose_at(0., best), pose_at((round(duration*fps)-1)/fps, best)
    clip_seam = max(abs(start["angles"][name][axis]-clip_end["angles"][name][axis])
                    for name, _, _, _ in BONES for axis in range(3))
    report = {
        "schema": "super-trellis-motion-search-v1", "version": VERSION,
        "source": "original synthetic kinematic motion; not recorded human mocap",
        "method": "75% seeded Halton coverage; 25% bounded Gaussian refinement of current best",
        "candidates_evaluated": candidates, "seed": seed, "duration_s": duration,
        "fps": fps, "target_speed_m_s": target_speed, "samples_per_cycle": samples,
        "elapsed_s": time.monotonic()-started, "winner_candidate": best_index,
        "baseline": {"parameters": asdict(baseline), **baseline_result},
        "best": {"parameters": asdict(best), **best_result},
        "dense_audit": {"samples_per_cycle": audit_samples, **audit},
        "finite_clip": {"file": "best.bvh", "loopable": False,
                        "last_to_first_pose_difference_rad": clip_seam,
                        "scope": "fixed requested duration; not automatically a complete number of cycles"},
        "loop_clip": {"file": "best_loop.bvh", **loop, "parameters": asdict(loop_gait),
                      "retimed_gait_audit": evaluate(loop_gait, samples=audit_samples, target_speed=target_speed),
                      "scope": "complete cycles plus duplicate endpoint; forward root travel must be handled by the game"},
        "score_reduction_percent": 100*(baseline_result["score"]-best_result["score"])/max(baseline_result["score"], 1.e-12),
        "top_candidates": sorted(records, key=lambda row: row["score"])[:20],
        "metric_scope": "sampled analytic IK trajectories before BVH interpolation, retargeting or gameplay; not final mesh contact",
        "limitations": [
            "This searches a bounded walking family, not arbitrary actions or a trained motion model.",
            "The objective is a disclosed engineering heuristic, not a perceptual quality score.",
            "Pelvis support is a kinematic proxy; no mass, torque, friction, or dynamic balance proof.",
            "Retargeting changes proportions; remeasure contact on the destination rig.",
            "Video-based human pose recovery and learned motion synthesis are not implemented here.",
        ],
        "artifacts": {name: {"file": path.name, "sha256": sha256(path), "bytes": path.stat().st_size}
                      for name, path in files.items() if name != "report"},
    }
    files["report"].write_text(json.dumps(report, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    return {"job_dir": str(job), "candidates_evaluated": candidates,
            "best_score": best_result["score"], "baseline_score": baseline_result["score"],
            "loop_motion_studio_duration_s": loop["motion_studio_duration_s"],
            "loop_keyframe_duration_s": loop["keyframe_duration_s"],
            **{name: str(path) for name, path in files.items()}}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", required=True)
    parser.add_argument("--candidates", type=int, default=2048)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--duration", type=float, default=4.)
    parser.add_argument("--fps", type=int, default=24)
    parser.add_argument("--target-speed", type=float, default=.75)
    parser.add_argument("--samples", type=int, default=72)
    args = parser.parse_args(argv)
    try:
        result = run_search(output_root=args.output_root, candidates=args.candidates, seed=args.seed,
                            duration=args.duration, fps=args.fps, target_speed=args.target_speed,
                            samples=args.samples, progress=lambda row: print(json.dumps(row), flush=True))
    except (ValueError, OSError) as exc:
        parser.exit(2, f"motion-search: {exc}\n")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
