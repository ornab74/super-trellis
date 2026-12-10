"""Adaptive prompt budgets and evidence-derived micro-agent progress (CPU only)."""
from __future__ import annotations

import os
import re
import sys
import completion_colorizer as colorizer

VERSION = "forge-prompt-mesh-v1"


def _setting(name, default, lo, hi):
    raw = os.environ.get(name, "")
    if raw in ("", "0", "auto"):
        return default
    if not re.fullmatch(r"[0-9]{1,2}", raw) or not lo <= int(raw) <= hi:
        raise ValueError(f"{name} must be auto or {lo}..{hi}")
    return int(raw)


def expanded_bounds(legacy, profile, image_count):
    """Keep the full tree; reduce count instead of truncating instructions."""
    deep = profile == "deep"
    ceiling = 40 if deep else 16
    requested = _setting("TRELLIS_PROMPT_MAX_LAYERS", ceiling, 3, 40)
    depth = _setting("TRELLIS_PROMPT_MAX_DEPTH", 7 if deep else 5, 2, 8)
    available = legacy["tree_bytes"]
    # A layer includes node metadata, instructions, custom sections and
    # rendered bracket overhead. Leave the full composition reservation intact.
    count = min(ceiling, requested, (available - 6500) // 2300)
    if image_count:
        count = min(count, 24 if deep else 12)
    if count < 3:
        return dict(legacy, mesh_version=VERSION, requested_layers=requested)
    layer_bytes = min(6600 if deep else 4000, (available - 6500) // count)
    cap = min(4400 if deep else 2500, max(650, layer_bytes - 1550))
    return dict(legacy, mesh_version=VERSION, requested_layers=requested,
                min_layers=min(count, 12 if deep else 8), max_layers=count,
                max_depth=min(depth, count), layer_bytes=layer_bytes,
                instruction_chars=cap,
                minimum_instruction_chars=min(1200 if deep else 850, max(420, cap // 2)))


def allocate_bounds(bounds, profile, planned_count):
    """Allocate detail using the actual selected tree, not its maximum size."""
    if not bounds["min_layers"] <= planned_count <= bounds["max_layers"]:
        raise ValueError("Planned layer count is outside the approved budget")
    deep = profile == "deep"
    size = min(6600 if deep else 4000, (bounds["tree_bytes"] - 6500) // planned_count)
    if size < bounds["layer_bytes"]:
        size = bounds["layer_bytes"]
    cap = min(4400 if deep else 2500, max(650, size - 1550))
    return dict(bounds, planned_layers=planned_count, layer_bytes=size,
                instruction_chars=cap,
                minimum_instruction_chars=min(1200 if deep else 850, max(420, cap // 2)))


def agent_kinds(nodes):
    parents = {n["parent"] for n in nodes}
    return {n["id"]: ("micro_agent" if n["parent"] and n["id"] not in parents
                     else "specialist") for n in nodes}


def color_enabled(stream=None):
    stream = sys.stdout if stream is None else stream
    if os.environ.get("NO_COLOR") is not None or os.environ.get("TRELLIS_COLOR") == "never":
        return False
    return os.environ.get("TRELLIS_COLOR") == "always" or stream.isatty()


def safe_label(value, limit=100):
    return "".join(c if c.isprintable() else "?" for c in str(value))[:limit]


def gradient(percent):
    p = max(0.0, min(100.0, float(percent))) / 100
    a, b, t = ((239, 68, 68), (245, 158, 11), p * 2) if p <= .5 else ((245, 158, 11), (34, 197, 94), (p - .5) * 2)
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def paint(value, rgb, enabled):
    return f"\033[38;2;{rgb[0]};{rgb[1]};{rgb[2]}m{value}\033[0m" if enabled else value


def bar(percent, width=18, enabled=False, policy=None):
    percent = max(0.0, min(100.0, float(percent or 0)))
    count = min(width, int(percent * width / 100))
    return "[" + "".join(paint("#", colorizer.rgb(colorizer.gradient(100 * (i + 1) / width,policy)) if policy else gradient(100 * (i + 1) / width), enabled) if i < count
                           else paint(".", (100, 116, 139), enabled) for i in range(width)) + "]"


class Progress:
    """A live planning ledger. No percentage originates from a model reply."""
    def __init__(self, stage, identity, profile, bounds, review, folder, write, emit=print, colorize=False):
        self.stage, self.identity, self.profile = stage, identity, profile
        self.bounds, self.review = bounds, review
        self.folder, self.write, self.emit = folder, write, emit
        self.nodes, self.steps = [], {}
        self.kinds = {}
        self.reviewed = False
        self.colorize=colorize
        self.color_policy=None
        self.color_feedback=None
        self.needs_rereview=False
        self.review_targets=set()
        self.status = "planning"
        self.active = "plan"
        self._save()

    def set_colorizer(self,policy):
        self.color_policy=colorizer.validate_policy(policy)
        self._save(log=True)

    def set_feedback(self,feedback):
        self.color_feedback=feedback
        self._save(log=True)

    def register(self, nodes):
        self.nodes = list(nodes)
        self.kinds = agent_kinds(self.nodes)
        self.status = "running"
        self._save()

    def step(self, name, state, **receipt):
        self.steps[name] = {"state": state, **receipt}
        self.active = name
        self.status = "failed" if state == "failed" else "running"
        if name.startswith("repair-") or name == "composition-revised":
            self.reviewed = False
        self._save(log=True)

    def verdict(self, blockers, targets=()):
        if self.colorize:
            if blockers:self.needs_rereview=True
            self.review_targets=set(targets) if blockers else set()
        self.reviewed = not blockers
        self.status = "needs_review" if blockers else "running"
        self._save(log=True)

    def block(self, reason):
        self.status, self.active = "blocked", reason
        self._save(log=True)

    def publish(self):
        self.steps["publish"] = {"state": "passed"}
        self.status, self.active = "complete", "publish"
        self._save(log=True)

    def snapshot(self):
        def state(name):
            return self.steps.get(name, {}).get("state", "pending")
        rows, children = {}, {}
        for node in self.nodes:
            ident = node["id"]
            children.setdefault(node["parent"], []).append(ident)
            author, repair = state("layer-" + ident), state("repair-" + ident)
            accepted = author == "passed" and repair not in ("running", "failed")
            passed = int(accepted) + int(accepted and self.review and self.reviewed)
            total = 1 + int(self.review)
            current = ("failed" if "failed" in (author, repair) else "running" if "running" in (author, repair)
                       else "reviewed" if accepted and self.reviewed else "authored" if accepted else "pending")
            if self.colorize and current=="authored" and ident in self.review_targets:
                current="blocked" if self.status=="blocked" else "needs_review"
            rows[ident] = {"id": ident, "parent": node["parent"], "kind": self.kinds[ident],
                           "label": safe_label(node["action"]), "state": current,
                           "passed": passed, "total": total, "percent": round(100 * passed / total, 1)}
        ordered = []
        def visit(ident, depth):
            row = rows[ident]
            row["depth"] = depth
            ordered.append(row)
            p, t = row["passed"], row["total"]
            states=[row["state"]]
            for child in children.get(ident, []):
                cp, ct = visit(child, depth + 1)
                p += cp; t += ct
                states.append(rows[child]["branch_state"])
            branch_state=next((s for s in ("failed","blocked","running","needs_review") if s in states),
                              "reviewed" if p==t and self.reviewed else "partial" if p else "pending")
            row.update(branch_passed=p, branch_total=t, branch_percent=round(100 * p / t, 1),branch_state=branch_state)
            return p, t
        for root in children.get("", []):
            visit(root, 0)
        composition = "composition-revised" if "composition-revised" in self.steps else "composition"
        passed = sum(r["passed"] for r in ordered) + sum(state(k) == "passed" for k in ("plan", composition, "publish"))
        total = sum(r["total"] for r in ordered) + 3 if ordered else 0
        result={"schema": VERSION, "identity": self.identity, "stage": self.stage,
                "profile": self.profile, "status": self.status, "active": self.active,
                "bounds": self.bounds, "nodes": ordered, "steps": self.steps,
                "micro_agents": sum(r["kind"] == "micro_agent" for r in ordered),
                "passed": passed if total else 0, "total": total,
                "percent": round(100 * passed / total, 1) if total else None,
                "reviewed": self.reviewed,
                "definition": "Prompt authoring + whole-tree review coverage only; not runtime acceptance."}
        if self.colorize:
            gates=["colorizer-design","colorizer-feedback-mid","colorizer-feedback-authored","colorizer-feedback-review"]
            if self.needs_rereview: gates.append("colorizer-feedback-rereview")
            count=sum(state(k)=="passed" for k in gates)
            result["colorizer"]={"version":colorizer.VERSION,"colorrangelimitor":colorizer.LIMIT,
                "policy":self.color_policy,"feedback":self.color_feedback,"passed":count,"total":len(gates),
                "percent":round(100*count/len(gates),1)}
            if self.color_policy:
                projected=colorizer.projection(result,self.color_policy)
                result["color"]=colorizer.color(result["percent"],self.status,self.color_policy)
                for row,view in zip(ordered,projected["nodes"]):
                    row["color"]=view["color"]; row["branch_color"]=view["branch_color"]
        return result

    def _save(self, log=False):
        data = self.snapshot()
        if self.folder is not None:
            self.write(self.folder / "progress.json", data)
        if log:
            pct = data["percent"]
            colors = color_enabled()
            label = "plan pending" if pct is None else f"{pct:5.1f}% {data['passed']}/{data['total']}"
            rgb = colorizer.rgb(data["color"]) if "color" in data else (239, 68, 68) if self.status == "failed" else (192, 132, 252) if self.status == "blocked" else gradient(pct or 0)
            self.emit(f"[PromptMesh] {safe_label(self.stage)} {bar(pct, enabled=colors, policy=self.color_policy)} {paint(label, rgb, colors)} | {self.status} | {safe_label(self.active)} | {data['micro_agents']} micro-agents", flush=True)
