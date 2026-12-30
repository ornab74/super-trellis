"""Read original GLB skin data, then audit bounded poses in CPU Blender.

The launcher and numerical measurements use only the standard library. Raw
weights are inspected before import because an importer may normalize them.
Deformation is measured against the imported bind/rest geometry, never by
calling a rotated surface normal an inversion. Input assets are never edited.
"""
from __future__ import annotations

import argparse
import base64
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import time
import uuid


VERSION = "1.0"
MAX_GLB_BYTES = 256 * 1024**2
MAX_VERTICES = 200000
MAX_TRIANGLES = 400000
MAX_NODES = 2048
MAX_BONES = 256
MAX_TARGETS = 12
MAX_DETAILS = 24
COMPONENTS = {5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2),
              5123: ("H", 2), 5125: ("I", 4), 5126: ("f", 4)}
ARITIES = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


@dataclass(frozen=True)
class Thresholds:
    """Engineering review thresholds, not anatomical or glTF certification."""

    weight_sum_tolerance: float = 1.e-4
    max_influences: int = 8
    max_edge_ratio: float = 2.0
    min_edge_ratio: float = .25
    min_area_ratio: float = .10
    max_outlier_fraction: float = 0.0


def validate_thresholds(value):
    value = value if isinstance(value, Thresholds) else Thresholds(**value)
    for name, low, high in (("weight_sum_tolerance", 1.e-8, .1),
                            ("max_edge_ratio", 1.01, 100.),
                            ("min_edge_ratio", .001, .99),
                            ("min_area_ratio", .0001, .99),
                            ("max_outlier_fraction", 0., .5)):
        number = getattr(value, name)
        if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(number) or not low <= number <= high:
            raise ValueError(f"{name} must be finite and between {low} and {high}")
    if type(value.max_influences) is not int or not 1 <= value.max_influences <= 32:
        raise ValueError("max_influences must be an integer between 1 and 32")
    return value


def sha256(path):
    result = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024**2), b""):
            result.update(block)
    return result.hexdigest()


def write_json(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _index(value, length, label):
    if type(value) is not int or not 0 <= value < length:
        raise ValueError(f"Invalid {label} index")
    return value


def _nonnegative(value, label):
    if type(value) is not int or value < 0:
        raise ValueError(f"Invalid {label}")
    return value


class GLB:
    """Bounded embedded GLB reader for uncompressed skin accessors.

    Interleaving, normalized integer weights and sparse accessors are supported.
    Draco/meshopt skin data is not silently interpreted as uncompressed bytes.
    This is an audit reader, not a complete glTF conformance validator.
    """

    def __init__(self, path):
        path = Path(path).expanduser()
        if path.is_symlink() or not path.is_file() or path.suffix.lower() != ".glb":
            raise ValueError("Input must be an ordinary existing .glb file")
        size = path.stat().st_size
        if not 20 <= size <= MAX_GLB_BYTES:
            raise ValueError("Input GLB must be between 20 bytes and 256 MiB")
        raw = path.read_bytes()
        magic, version, declared = struct.unpack_from("<4sII", raw)
        if magic != b"glTF" or version != 2 or declared != len(raw):
            raise ValueError("Invalid glTF 2 GLB header or length")
        cursor, document, binary = 12, None, None
        while cursor < len(raw):
            if cursor + 8 > len(raw):
                raise ValueError("Truncated GLB chunk header")
            length, kind = struct.unpack_from("<II", raw, cursor)
            cursor += 8
            if length % 4 or cursor + length > len(raw):
                raise ValueError("Invalid GLB chunk boundary")
            payload = raw[cursor:cursor + length]
            cursor += length
            if kind == 0x4E4F534A:
                if document is not None or length > 16 * 1024**2:
                    raise ValueError("Duplicate or excessive GLB JSON")
                document = json.loads(payload.decode("utf-8").rstrip("\x00 \t\r\n"))
            elif kind == 0x004E4942:
                if binary is not None:
                    raise ValueError("Duplicate GLB binary chunk")
                binary = payload
        if not isinstance(document, dict) or not isinstance(document.get("asset"), dict) or document["asset"].get("version") != "2.0":
            raise ValueError("Expected a glTF 2.0 document")
        for field in ("nodes", "skins", "meshes", "accessors", "bufferViews", "buffers", "images"):
            if not isinstance(document.get(field, []), list) or any(not isinstance(item, dict) for item in document.get(field, [])):
                raise ValueError(f"Invalid {field} array")
        if len(document.get("nodes", [])) > MAX_NODES:
            raise ValueError(f"Input exceeds {MAX_NODES} nodes")
        if any("EXT_mesh_gpu_instancing" in node.get("extensions", {}) for node in document.get("nodes", []) if isinstance(node, dict)):
            raise ValueError("Expand GPU mesh instances before the rig audit")
        if any(not isinstance(item, dict) or ("uri" in item and not str(item["uri"]).startswith("data:"))
               for field in ("images", "buffers") for item in document.get(field, [])):
            raise ValueError("Embed all resources in the GLB; external resources are not read")
        self.path, self.document, self.binary = path.resolve(), document, binary
        self.buffers = []
        for index, item in enumerate(document.get("buffers", [])):
            length = _nonnegative(item.get("byteLength"), "buffer length")
            if "uri" not in item:
                if index != 0 or binary is None:
                    raise ValueError("Missing embedded binary buffer")
                data = binary
            else:
                uri = item["uri"]
                if not isinstance(uri, str) or ";base64," not in uri or len(uri) > MAX_GLB_BYTES * 2:
                    raise ValueError("Unsupported or excessive embedded buffer URI")
                try:
                    data = base64.b64decode(uri.split(";base64,", 1)[1], validate=True)
                except ValueError as exc:
                    raise ValueError("Invalid embedded buffer base64") from exc
            if not length <= len(data) <= MAX_GLB_BYTES or len(data) - length > 3:
                raise ValueError("Embedded buffer length mismatch")
            self.buffers.append(memoryview(data)[:length])

    def _view(self, index):
        views = self.document.get("bufferViews", [])
        view = views[_index(index, len(views), "buffer view")]
        if not isinstance(view, dict):
            raise ValueError("Invalid buffer view")
        if "EXT_meshopt_compression" in view.get("extensions", {}):
            raise ValueError("Decompress meshopt accessors before this audit")
        data = self.buffers[_index(view.get("buffer"), len(self.buffers), "buffer")]
        start = _nonnegative(view.get("byteOffset", 0), "buffer-view offset")
        length = _nonnegative(view.get("byteLength"), "buffer-view length")
        if start + length > len(data):
            raise ValueError("Buffer view exceeds its buffer")
        return data[start:start + length], view

    def _rows(self, view_index, byte_offset, component, width, count, *, interleaved=True):
        data, view = self._view(view_index)
        if component not in COMPONENTS or width < 1:
            raise ValueError("Unsupported accessor component type")
        code, size = COMPONENTS[component]
        element = width * size
        stride = view.get("byteStride", element) if interleaved else element
        offset = _nonnegative(byte_offset, "accessor offset")
        if type(stride) is not int or stride < element or stride % size or offset % size:
            raise ValueError("Invalid accessor alignment or stride")
        if offset + (count - 1) * stride + element > len(data):
            raise ValueError("Accessor exceeds its buffer view")
        unpack = struct.Struct("<" + code * width).unpack_from
        return [unpack(data, offset + row * stride) for row in range(count)]

    def accessor(self, index, *, count_limit=MAX_VERTICES):
        values = self.document.get("accessors", [])
        item = values[_index(index, len(values), "accessor")]
        if not isinstance(item, dict):
            raise ValueError("Invalid accessor")
        count = item.get("count")
        if type(count) is not int or not 1 <= count <= count_limit:
            raise ValueError("Accessor count exceeds the audit bound")
        width = ARITIES.get(item.get("type"))
        component = item.get("componentType")
        if width is None or component not in COMPONENTS:
            raise ValueError("Unsupported accessor type")
        if item.get("type") == "MAT4" and component != 5126:
            raise ValueError("Only float MAT4 accessors are supported")
        if "bufferView" in item:
            result = self._rows(item["bufferView"], item.get("byteOffset", 0), component, width, count)
        else:
            if item.get("byteOffset", 0) != 0:
                raise ValueError("An accessor without a buffer view cannot have an offset")
            result = [(0,) * width for _ in range(count)]
        sparse = item.get("sparse")
        if sparse is not None:
            if not isinstance(sparse, dict):
                raise ValueError("Invalid sparse accessor")
            amount = sparse.get("count")
            if type(amount) is not int or not 1 <= amount <= count:
                raise ValueError("Invalid sparse accessor count")
            indices, replacements = sparse.get("indices", {}), sparse.get("values", {})
            if not isinstance(indices, dict) or not isinstance(replacements, dict):
                raise ValueError("Invalid sparse accessor indices or values")
            if indices.get("componentType") not in (5121, 5123, 5125):
                raise ValueError("Invalid sparse index type")
            slots = [row[0] for row in self._rows(indices.get("bufferView"), indices.get("byteOffset", 0),
                                                 indices["componentType"], 1, amount, interleaved=False)]
            rows = self._rows(replacements.get("bufferView"), replacements.get("byteOffset", 0),
                              component, width, amount, interleaved=False)
            if any(not 0 <= slot < count for slot in slots) or any(a >= b for a, b in zip(slots, slots[1:])):
                raise ValueError("Sparse indices must be increasing and inside the accessor")
            for slot, row in zip(slots, rows):
                result[slot] = row
        if type(item.get("normalized", False)) is not bool:
            raise ValueError("Accessor normalized must be boolean")
        if item.get("normalized", False):
            if component == 5126:
                raise ValueError("Float accessors cannot set normalized")
            denominator = {5120: 127., 5121: 255., 5122: 32767., 5123: 65535., 5125: 4294967295.}[component]
            result = [tuple(max(-1., value / denominator) for value in row) for row in result]
        return result, item


def hierarchy_report(document):
    nodes, skins = document.get("nodes", []), document.get("skins", [])
    parents, errors, state = {}, [], [0] * len(nodes)
    for index, node in enumerate(nodes):
        if not isinstance(node, dict) or not isinstance(node.get("children", []), list):
            raise ValueError("Invalid node hierarchy")
        for child in node.get("children", []):
            if type(child) is not int or not 0 <= child < len(nodes):
                errors.append({"kind": "invalid_child", "node": index, "child": child})
            elif child in parents:
                errors.append({"kind": "multiple_parents", "node": child})
            else:
                parents[child] = index
    def visit(index, depth):
        if depth > 128:
            errors.append({"kind": "excessive_depth", "node": index})
            return
        if state[index] == 1:
            errors.append({"kind": "cycle", "node": index})
            return
        if state[index] == 2:
            return
        state[index] = 1
        for child in nodes[index].get("children", []):
            if type(child) is int and 0 <= child < len(nodes):
                visit(child, depth + 1)
        state[index] = 2
    for index in range(len(nodes)):
        visit(index, 0)
    reports = []
    for index, skin in enumerate(skins):
        if not isinstance(skin, dict) or not isinstance(skin.get("joints"), list) or not 1 <= len(skin["joints"]) <= MAX_BONES:
            raise ValueError(f"Each skin needs 1–{MAX_BONES} joints")
        joints = skin["joints"]
        if any(type(joint) is not int or not 0 <= joint < len(nodes) for joint in joints):
            errors.append({"kind": "invalid_joint_node", "skin": index})
            continue
        if len(set(joints)) != len(joints):
            errors.append({"kind": "duplicate_joint_node", "skin": index})
        records = []
        for joint in joints:
            records.append({"node": joint, "name": str(nodes[joint].get("name", f"node_{joint}")),
                            "parent_node": parents.get(joint), "children": nodes[joint].get("children", [])})
        reports.append({"skin": index, "name": str(skin.get("name", f"skin_{index}")),
                        "joint_count": len(joints), "joints": records})
    return {"node_count": len(nodes), "skins": reports, "errors": errors[:MAX_DETAILS],
            "error_count": len(errors)}


def weight_statistics(joints, weights, joint_count, thresholds, *, labels=None):
    """Measure original weights; never normalize or merge away a defect."""
    if len(joints) != len(weights):
        raise ValueError("Joint/weight vertex counts disagree")
    counters = Counter()
    histogram, samples = Counter(), []
    minimum, maximum, maximum_error = None, None, 0.
    for index, (row_joints, row_weights) in enumerate(zip(joints, weights)):
        if len(row_joints) != len(row_weights):
            raise ValueError("Joint/weight row widths disagree")
        problems = []
        invalid = any(type(joint) is not int or not 0 <= joint < joint_count for joint in row_joints)
        if invalid:
            problems.append("invalid_joint_index")
        finite = all(math.isfinite(weight) for weight in row_weights)
        if not finite:
            problems.append("nonfinite_weight")
        else:
            total = sum(row_weights)
            minimum = total if minimum is None else min(minimum, total)
            maximum = total if maximum is None else max(maximum, total)
            maximum_error = max(maximum_error, abs(total - 1.))
            if any(weight < 0. for weight in row_weights):
                problems.append("negative_weight")
            active = [joint for joint, weight in zip(row_joints, row_weights) if weight > 0.]
            histogram[len(active)] += 1
            if not active:
                problems.append("unweighted")
            if abs(total - 1.) > thresholds.weight_sum_tolerance:
                problems.append("weight_sum")
            if len(active) != len(set(active)):
                problems.append("duplicate_positive_joint")
            if len(active) > thresholds.max_influences:
                problems.append("influence_budget")
        counters.update(problems)
        if problems and len(samples) < MAX_DETAILS:
            valid_active = [joint for joint, weight in zip(row_joints, row_weights)
                            if type(joint) is int and 0 <= joint < joint_count and math.isfinite(weight) and weight > 0.]
            samples.append({"vertex": index, "issues": problems,
                            "joint_indices": list(row_joints),
                            "weights": [weight if math.isfinite(weight) else str(weight) for weight in row_weights],
                            "regions": [labels[joint] for joint in sorted(set(valid_active))] if labels else []})
    return {"vertices": len(joints), "weight_sum_min": minimum, "weight_sum_max": maximum,
            "weight_sum_max_error": maximum_error, "influence_histogram": dict(sorted(histogram.items())),
            "max_influences": max(histogram, default=0), "counts": dict(counters),
            "offending_vertices": samples, "details_limit": MAX_DETAILS}


def inspect_skin(path, thresholds=Thresholds()):
    thresholds = validate_thresholds(thresholds)
    asset = GLB(path)
    document = asset.document
    nodes, skins, meshes = (document.get(key, []) for key in ("nodes", "skins", "meshes"))
    if not skins or not meshes or len(skins) > 8 or len(meshes) > 128:
        raise ValueError("Audit requires a skinned GLB with 1–8 skins and at most 128 meshes")
    hierarchy = hierarchy_report(document)
    results, totals, vertices, triangles = [], Counter(), 0, 0
    for skin in skins:
        if "inverseBindMatrices" in skin:
            rows, item = asset.accessor(skin["inverseBindMatrices"], count_limit=MAX_BONES)
            if item.get("type") != "MAT4" or item.get("componentType") != 5126 or len(rows) < len(skin["joints"]) or any(not math.isfinite(v) for row in rows for v in row):
                raise ValueError("Invalid inverse-bind matrices")
    for node_index, node in enumerate(nodes):
        if "mesh" not in node or "skin" not in node:
            continue
        mesh_index = _index(node["mesh"], len(meshes), "mesh")
        skin_index = _index(node["skin"], len(skins), "skin")
        skin = skins[skin_index]
        labels = [str(nodes[joint].get("name", f"node_{joint}")) if type(joint) is int and 0 <= joint < len(nodes)
                  else "invalid_joint_node" for joint in skin["joints"]]
        primitives = meshes[mesh_index].get("primitives", [])
        if not isinstance(primitives, list) or any(not isinstance(primitive, dict) for primitive in primitives):
            raise ValueError("Invalid mesh primitives")
        for primitive_index, primitive in enumerate(primitives):
            if "KHR_draco_mesh_compression" in primitive.get("extensions", {}):
                raise ValueError("Decompress Draco geometry before this audit")
            attributes = primitive.get("attributes", {})
            if not isinstance(attributes, dict):
                raise ValueError("Invalid primitive attributes")
            positions, position_meta = asset.accessor(attributes.get("POSITION"))
            if position_meta.get("type") != "VEC3" or any(not math.isfinite(v) for row in positions for v in row):
                raise ValueError("Invalid or nonfinite vertex positions")
            count = len(positions)
            vertices += count
            if vertices > MAX_VERTICES:
                raise ValueError(f"Audit is bounded to {MAX_VERTICES:,} instanced source vertices")
            mode = primitive.get("mode", 4)
            if type(mode) is not int or mode not in (4, 5, 6):
                raise ValueError("Audit supports triangle mesh primitives, not skinned lines or points")
            index_count = count
            if "indices" in primitive:
                accessors = document.get("accessors", [])
                index_meta = accessors[_index(primitive["indices"], len(accessors), "index accessor")]
                index_count = index_meta.get("count")
                if type(index_count) is not int or index_count < 3 or index_meta.get("type") != "SCALAR" or index_meta.get("componentType") not in (5121, 5123, 5125):
                    raise ValueError("Invalid triangle index accessor")
            if index_count < 3 or (mode == 4 and index_count % 3):
                raise ValueError("Incomplete triangle primitive")
            triangles += index_count // 3 if mode == 4 else index_count - 2
            if triangles > MAX_TRIANGLES:
                raise ValueError(f"Audit is bounded to {MAX_TRIANGLES:,} source triangles")
            sets = sorted(int(key.split("_", 1)[1]) for key in attributes
                          if key.startswith("JOINTS_") and key.split("_", 1)[1].isdigit())
            weight_sets = sorted(int(key.split("_", 1)[1]) for key in attributes
                                 if key.startswith("WEIGHTS_") and key.split("_", 1)[1].isdigit())
            if not sets or sets != weight_sets or sets != list(range(len(sets))) or len(sets) > 8:
                raise ValueError("Skinned primitives need consecutive matching JOINTS_n/WEIGHTS_n sets (up to eight)")
            joints, weights = [[] for _ in range(count)], [[] for _ in range(count)]
            for group in sets:
                joint_rows, joint_meta = asset.accessor(attributes[f"JOINTS_{group}"])
                weight_rows, weight_meta = asset.accessor(attributes[f"WEIGHTS_{group}"])
                if (joint_meta.get("type") != "VEC4" or joint_meta.get("componentType") not in (5121, 5123)
                        or joint_meta.get("normalized", False) or len(joint_rows) != count):
                    raise ValueError("JOINTS must be unnormalized unsigned-byte/short VEC4 values")
                if (weight_meta.get("type") != "VEC4" or weight_meta.get("componentType") not in (5121, 5123, 5126)
                        or len(weight_rows) != count or (weight_meta.get("componentType") != 5126 and not weight_meta.get("normalized", False))):
                    raise ValueError("WEIGHTS must be float or normalized unsigned-byte/short VEC4 values")
                for index in range(count):
                    joints[index].extend(joint_rows[index])
                    weights[index].extend(weight_rows[index])
            measured = weight_statistics(joints, weights, len(skin["joints"]), thresholds, labels=labels)
            totals.update(measured["counts"])
            results.append({"node": node_index, "node_name": str(node.get("name", f"node_{node_index}")),
                            "mesh": mesh_index, "primitive": primitive_index, "skin": skin_index,
                            "joint_weight_sets": len(sets), **measured})
    if not results:
        raise ValueError("No mesh node with skin weights was found")
    fatal = bool(hierarchy["error_count"] or totals["invalid_joint_index"] or totals["nonfinite_weight"])
    return {"scope": "Original GLB accessors before importer normalization; vertex indices are primitive-local",
            "skinned_primitive_instances": len(results), "vertices": vertices, "triangles": triangles,
            "counts": dict(totals), "hierarchy": hierarchy, "primitives": results,
            "source_animations": len(document.get("animations", [])),
            "review_required": bool(hierarchy["error_count"] or any(totals.values())),
            "unsafe_to_pose": fatal}, asset


def _length(vector):
    return math.sqrt(sum(value * value for value in vector))


def _distance(a, b):
    return _length(tuple(x - y for x, y in zip(a, b)))


def triangle_area(points, triangle):
    a, b, c = (points[index] for index in triangle)
    u, v = tuple(b[i] - a[i] for i in range(3)), tuple(c[i] - a[i] for i in range(3))
    return .5 * _length((u[1]*v[2] - u[2]*v[1], u[2]*v[0] - u[0]*v[2], u[0]*v[1] - u[1]*v[0]))


def quantile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    location = (len(ordered) - 1) * fraction
    low, high = math.floor(location), math.ceil(location)
    return ordered[low] * (high - location) + ordered[high] * (location - low) if low != high else ordered[low]


def rest_geometry(points, triangles):
    if not 0 < len(points) <= MAX_VERTICES or not 0 < len(triangles) <= MAX_TRIANGLES:
        raise ValueError("Geometry exceeds the audit vertex/triangle bounds or is empty")
    if any(len(point) != 3 or not all(math.isfinite(value) for value in point) for point in points):
        raise ValueError("Geometry contains nonfinite positions")
    if any(len(face) != 3 or any(type(index) is not int or not 0 <= index < len(points) for index in face) for face in triangles):
        raise ValueError("Invalid triangle indices")
    low = tuple(min(point[axis] for point in points) for axis in range(3))
    high = tuple(max(point[axis] for point in points) for axis in range(3))
    # Blender stores/evaluates vertex coordinates in single precision. A long,
    # almost-collinear triangle can have an unreliable area even when its area
    # exceeds epsilon**2. Use minimum altitude as well as an absolute floor.
    epsilon = max(1.e-12, _distance(low, high) * 1.e-7)
    edges = sorted({tuple(sorted((face[i], face[(i + 1) % 3]))) for face in triangles for i in range(3)})
    area_tolerances = [max(epsilon * epsilon, .5 * epsilon * max(
        _distance(points[face[i]], points[face[(i + 1) % 3]]) for i in range(3))) for face in triangles]
    return {"points": points, "triangles": triangles, "edges": edges,
            "lengths": [_distance(points[a], points[b]) for a, b in edges],
            "areas": [triangle_area(points, face) for face in triangles],
            "area_tolerances": area_tolerances,
            "length_epsilon_m": epsilon, "area_epsilon_m2": epsilon * epsilon,
            "bounds_m": [low, high]}


def deformation_metrics(rest, posed, thresholds=Thresholds(), regions=None):
    """Rest-relative, rigid-transform invariant surface measurements.

    Triangle area is unsigned: a fold/reflection is not inferred as an inverted
    volume. Connectivity is held fixed. Already degenerate rest elements are
    counted separately and excluded from ratio denominators.
    """
    thresholds = validate_thresholds(thresholds)
    count = len(rest["points"])
    if len(posed) != count or any(len(point) != 3 or not all(math.isfinite(value) for value in point) for point in posed):
        raise ValueError("Posed geometry changes topology or has nonfinite coordinates")
    regions = regions or ["unassigned"] * count
    if len(regions) != count:
        raise ValueError("Region count must match imported vertices")
    edge_ratios, area_ratios, logs = [], [], []
    worst_edges, worst_faces = [], []
    edge_bad, stretch_count, compression_count, collapsed = 0, 0, 0, 0
    skipped_edges, skipped_faces = 0, 0
    vertex_flags = [0] * count
    affected = defaultdict(lambda: {"edge_outliers": 0, "collapsed_triangles": 0})
    for edge, original in zip(rest["edges"], rest["lengths"]):
        if original <= rest["length_epsilon_m"]:
            skipped_edges += 1
            continue
        length = _distance(posed[edge[0]], posed[edge[1]])
        ratio = length / original
        edge_ratios.append(ratio)
        logs.append(math.log(max(ratio, 1.e-12)) ** 2)
        stretched, compressed = ratio > thresholds.max_edge_ratio, ratio < thresholds.min_edge_ratio
        if stretched or compressed:
            edge_bad += 1
            stretch_count += int(stretched)
            compression_count += int(compressed)
            for vertex in edge:
                vertex_flags[vertex] |= 1
            for region in set(regions[index] for index in edge):
                affected[region]["edge_outliers"] += 1
            severity = max(ratio / thresholds.max_edge_ratio, thresholds.min_edge_ratio / max(ratio, 1.e-12))
            worst_edges.append({"vertices": list(edge), "rest_length_m": original, "posed_length_m": length,
                                "ratio": ratio, "severity": severity,
                                "regions": sorted(set(regions[index] for index in edge))})
    for index, (face, original) in enumerate(zip(rest["triangles"], rest["areas"])):
        if original <= rest["area_tolerances"][index]:
            skipped_faces += 1
            continue
        area = triangle_area(posed, face)
        ratio = area / original
        area_ratios.append(ratio)
        if ratio < thresholds.min_area_ratio:
            collapsed += 1
            for vertex in face:
                vertex_flags[vertex] |= 2
            for region in set(regions[vertex] for vertex in face):
                affected[region]["collapsed_triangles"] += 1
            worst_faces.append({"triangle": index, "vertices": list(face), "area_ratio": ratio,
                                "rest_area_m2": original, "posed_area_m2": area,
                                "regions": sorted(set(regions[vertex] for vertex in face))})
    edge_fraction = edge_bad / len(edge_ratios) if edge_ratios else 0.
    collapse_fraction = collapsed / len(area_ratios) if area_ratios else 0.
    displacements = [_distance(point, original) for point, original in zip(posed, rest["points"])]
    summary = {
        "vertices": count, "valid_edges": len(edge_ratios), "valid_triangles": len(area_ratios),
        "moved_vertices": sum(distance > rest["length_epsilon_m"] for distance in displacements),
        "vertex_displacement_max_m": max(displacements, default=0.),
        "rest_degenerate_edges": skipped_edges, "rest_degenerate_triangles": skipped_faces,
        "edge_ratio_min": min(edge_ratios, default=None), "edge_ratio_p50": quantile(edge_ratios, .5),
        "edge_ratio_p95": quantile(edge_ratios, .95), "edge_ratio_max": max(edge_ratios, default=None),
        "edge_log_strain_rms": math.sqrt(sum(logs) / len(logs)) if logs else None,
        "overstretched_edges": stretch_count, "compressed_edges": compression_count,
        "edge_outlier_fraction": edge_fraction,
        "area_ratio_min": min(area_ratios, default=None), "area_ratio_p01": quantile(area_ratios, .01),
        "area_ratio_p50": quantile(area_ratios, .5), "collapsed_triangles": collapsed,
        "area_collapse_fraction": collapse_fraction,
        "review_required": (edge_fraction > thresholds.max_outlier_fraction
                            or collapse_fraction > thresholds.max_outlier_fraction
                            or not edge_ratios or not area_ratios),
        "offending_regions": [{"region": name, **value} for name, value in
                              sorted(affected.items(), key=lambda pair: (-sum(pair[1].values()), pair[0]))[:MAX_DETAILS]],
        "worst_edges": sorted(worst_edges, key=lambda item: -item["severity"])[:MAX_DETAILS],
        "worst_triangles": sorted(worst_faces, key=lambda item: item["area_ratio"])[:MAX_DETAILS],
        "details_limit": MAX_DETAILS,
    }
    return summary, vertex_flags


def _audit_import_copy(asset, destination):
    """Keep geometry/bind data; avoid decoding decorative textures/animations."""
    document = json.loads(json.dumps(asset.document))
    for key in ("animations", "images", "textures", "samplers", "materials", "cameras"):
        document.pop(key, None)
    for mesh in document.get("meshes", []):
        for primitive in mesh.get("primitives", []):
            primitive.pop("material", None)
    for node in document.get("nodes", []):
        node.pop("camera", None)
        node.pop("extensions", None)  # lights and scene-only extensions are outside the skin audit
    # Material-only required extensions no longer apply to the derived copy.
    for key in ("extensionsRequired", "extensionsUsed"):
        if key in document:
            document[key] = [name for name in document[key] if not name.startswith("KHR_materials_")
                             and name not in ("KHR_lights_punctual", "KHR_texture_transform", "KHR_texture_basisu")]
            if not document[key]:
                document.pop(key)
    document.pop("extensions", None)
    payload = json.dumps(document, separators=(",", ":")).encode("utf-8")
    payload += b" " * (-len(payload) % 4)
    chunks = [struct.pack("<II", len(payload), 0x4E4F534A) + payload]
    if asset.binary is not None:
        chunks.append(struct.pack("<II", len(asset.binary), 0x004E4942) + asset.binary)
    body = b"".join(chunks)
    Path(destination).write_bytes(struct.pack("<4sII", b"glTF", 2, len(body) + 12) + body)


def run_audit(input_glb, output_root, blender_bin=None, render=True, gate=False,
              *, thresholds=Thresholds(), bend_degrees=45., twist_degrees=30.,
              max_targets=10, bones=None, threads=2, timeout=1200):
    """Return a completed audit with review/gate fields; never repair the input."""
    thresholds = validate_thresholds(thresholds)
    for name, value, low, high in (("bend_degrees", bend_degrees, 5., 90.),
                                   ("twist_degrees", twist_degrees, 5., 90.)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError(f"{name} must be between {low} and {high}")
    for name, value, low, high in (("max_targets", max_targets, 1, MAX_TARGETS),
                                   ("threads", threads, 1, 16), ("timeout", timeout, 30, 3600)):
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{name} must be an integer between {low} and {high}")
    bones = list(bones or [])
    if len(bones) > max_targets or any(not isinstance(name, str) or not 1 <= len(name) <= 128 or any(ord(c) < 32 for c in name) for name in bones):
        raise ValueError("Explicit bone names must be printable and fit max_targets")
    if len(set(bones)) != len(bones):
        raise ValueError("Explicit bone names must be unique")
    base, asset = inspect_skin(input_glb, thresholds)
    binary = None
    if not base["unsafe_to_pose"]:
        binary = shutil.which(str(blender_bin or "blender"))
        if not binary:
            raise ValueError("Blender 4.3+ is required; supply --blender-bin or put it on PATH")
    root = Path(output_root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    job = root / ("rig-audit-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8])
    job.mkdir()
    source = job / "source.glb"
    shutil.copy2(asset.path, source)
    source_hash = sha256(source)
    write_json(job / "source_skin.json", base)
    config = {"schema": "super-trellis-rig-audit-job-v1", "version": VERSION,
              "source_sha256": source_hash, "thresholds": asdict(thresholds),
              "bend_degrees": bend_degrees, "twist_degrees": twist_degrees,
              "max_targets": max_targets, "bones": bones, "render": bool(render), "threads": threads}
    write_json(job / "job.json", config)
    started = time.monotonic()
    report = {"schema": "super-trellis-rig-audit-v1", "version": VERSION, "status": "running",
              "job_dir": str(job), "input": {"file": "source.glb", "sha256": source_hash, "bytes": source.stat().st_size},
              "thresholds": asdict(thresholds), "base_asset": base, "gate": {"requested": bool(gate)}}
    try:
        if base["unsafe_to_pose"]:
            evaluated = {"status": "not_run", "reason": "Invalid joint hierarchy/indices or nonfinite weights; inspect raw skin data",
                         "coverage": {"status": "limited", "reason": "Unsafe base data was not passed to Blender"},
                         "review_required": True}
        else:
            _audit_import_copy(asset, job / "audit_input.glb")
            environment = dict(os.environ)
            for key in ("OPENAI_API_KEY", "HF_TOKEN", "PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"):
                environment.pop(key, None)
            environment["CUDA_VISIBLE_DEVICES"] = ""
            command = [binary, "--background", "--factory-startup", "--disable-autoexec", "--threads", str(threads),
                       "--python-exit-code", "17", "--python", str(Path(__file__).with_name("blender_rig_audit.py")),
                       "--", "--job", str(job / "job.json")]
            with (job / "blender.log").open("w", encoding="utf-8") as log:
                result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, env=environment,
                                        timeout=timeout, check=False)
            if result.returncode:
                raise RuntimeError(f"Blender audit exited {result.returncode}; inspect {job / 'blender.log'}")
            evaluated = json.loads((job / "pose_report.json").read_text())
            if evaluated.get("status") != "completed" or evaluated.get("source_sha256") != source_hash:
                raise RuntimeError("Blender did not produce a matching completed pose report")
        report["deformation"] = evaluated
        review = base["review_required"] or evaluated["review_required"] or evaluated["coverage"]["status"] != "named_major_humanoid"
        report.update(status="completed", decision="review" if review else "within_thresholds",
                      review_required=review, elapsed_seconds=round(time.monotonic() - started, 3))
        reasons = (["original_skin_or_hierarchy"] if base["review_required"] else [])
        reasons += [name for name, found in evaluated.get("finding_categories", {}).items() if found]
        if evaluated["coverage"]["status"] != "named_major_humanoid":
            reasons.append("limited_pose_coverage")
        report["gate"].update(passed=not review, would_block=review, reasons=reasons,
                             scope="Explicit engineering thresholds and declared pose coverage; not an anatomical or aesthetic certification")
        report["limitations"] = [
            "Raw GLB and imported Blender vertex indices are separate namespaces; importer merging can change indices.",
            "Only recorded local-axis stress poses are sampled. Source animations, facial morphs, cloth and collisions are not audited.",
            "Bends/twists are numerical stress tests, not verified anatomical ranges for an arbitrary rig.",
            "Area is unsigned. This does not detect volumetric inversion, self-intersection or changed triangle orientation.",
            "Intentional squash/stretch or stylized weights can exceed these thresholds; review the image and measurements.",
            "A low score or within-threshold result does not prove production-ready rigging or runtime engine compatibility.",
        ]
        if sha256(source) != source_hash or sha256(asset.path) != source_hash:
            raise RuntimeError("Source changed while auditing; retain this job and rerun from a stable copy")
        report["artifacts"] = {path.name: {"sha256": sha256(path), "bytes": path.stat().st_size}
                               for path in sorted(job.iterdir()) if path.is_file() and path.name != "audit.json"}
        write_json(job / "audit.json", report)
        preview = str(job / "contact_sheet.png") if (job / "contact_sheet.png").is_file() else None
        return {**report, "report": str(job / "audit.json"),
                "preview": preview, "contact_sheet": preview}
    except BaseException as exc:
        report.update(status="failed", error=str(exc), elapsed_seconds=round(time.monotonic() - started, 3))
        write_json(job / "audit.json", report)
        if isinstance(exc, Exception):
            raise RuntimeError(f"Rig audit failed; receipt and logs are in {job}: {exc}") from exc
        raise


def create_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, dest="input_glb")
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--blender-bin")
    parser.add_argument("--no-render", action="store_false", dest="render", default=True)
    parser.add_argument("--gate", action="store_true", help="Exit 3 if explicit thresholds or limited coverage require review")
    parser.add_argument("--bend-degrees", type=float, default=45.)
    parser.add_argument("--twist-degrees", type=float, default=30.)
    parser.add_argument("--max-targets", type=int, default=10)
    parser.add_argument("--bone", dest="bones", action="append", help="Exact imported bone name; repeat for custom targets")
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--timeout", type=int, default=1200)
    for name, default in asdict(Thresholds()).items():
        parser.add_argument("--" + name.replace("_", "-"), type=int if type(default) is int else float, default=default)
    return parser


def main(argv=None):
    parser = create_parser()
    args = vars(parser.parse_args(argv))
    limits = Thresholds(**{name: args.pop(name) for name in asdict(Thresholds())})
    try:
        result = run_audit(**args, thresholds=limits)
    except (ValueError, OSError, RuntimeError, json.JSONDecodeError) as exc:
        parser.exit(2, f"rig-audit: {exc}\n")
    print(json.dumps(result, indent=2, allow_nan=False))
    return 3 if args["gate"] and not result["gate"]["passed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
