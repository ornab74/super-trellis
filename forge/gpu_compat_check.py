"""Run small CUDA kernels before downloading TRELLIS weights.

Passing this check establishes compatibility for the operations tested here.
It does not measure full inference memory, model quality, or GLB export peaks.
All GPU libraries are imported lazily so offline tests require no CUDA stack.
"""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
from importlib import metadata
import json
from pathlib import Path
import subprocess
import sys
import time

from dino_compat import SOURCE_COMMIT
from memory_profile import (
    PROFILES, configure_flex_gemm, configure_trellis_hardware,
    cuda_preflight, selected_profile, torch_memory_stats,
)

T4_VERSIONS = {
    "torch": "2.6.0", "cuda": "12.4", "triton": "3.2.0",
    "xformers": "0.0.29.post3",
}
LIMITATION = (
    "Small CUDA kernel compatibility only. No model weights are loaded. "
    "Full TRELLIS inference, DINO extraction, GLB export, host RAM and peak "
    "device memory must still be validated on this machine."
)


class CheckFailure(RuntimeError):
    def __init__(self, stage, error):
        self.stage = stage
        super().__init__(f"{stage}: {type(error).__name__}: {error}")


def verify_source(source):
    source = Path(source).resolve()
    if not (source / "trellis2/modules/sparse").is_dir():
        raise RuntimeError("--source must point to the pinned TRELLIS.2 checkout")
    commit = subprocess.check_output(
        ["git", "-C", str(source), "rev-parse", "HEAD"], text=True,
    ).strip()
    if commit != SOURCE_COMMIT:
        raise RuntimeError(f"Unexpected TRELLIS source commit: {commit}; expected {SOURCE_COMMIT}")
    return source


def installed_versions(torch):
    versions = {"torch": str(torch.__version__), "cuda": torch.version.cuda}
    for package in ("triton", "xformers", "nvdiffrast", "cumesh", "flex-gemm"):
        try:
            versions[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            versions[package] = None
    return versions


def require_supported_versions(versions, hardware):
    """Keep Turing on the stack whose source retains its MMA implementation."""
    if hardware["native_bfloat16"]:
        return
    mismatches = []
    for package, expected in T4_VERSIONS.items():
        actual = versions.get(package)
        if package == "torch" and actual:
            actual = actual.split("+", 1)[0]
        if actual != expected:
            mismatches.append(f"{package}={actual!r} (required {expected})")
    if mismatches:
        raise RuntimeError("Unsupported T4 CUDA stack; rerun setup: " + "; ".join(mismatches))


def run_checks(checks, synchronize, results):
    """Mark a check passed only after CUDA reports asynchronous errors."""
    for name, check in checks:
        record = {"name": name, "status": "running"}
        results.append(record)
        started = time.monotonic()
        print(f"[GPU check] {name}", file=sys.stderr, flush=True)
        try:
            detail = check()
            synchronize()
        except Exception as error:
            record.update(status="failed", error=f"{type(error).__name__}: {error}")
            raise CheckFailure(name, error) from error
        else:
            record.update(status="passed", detail=detail)
        finally:
            record["seconds"] = round(time.monotonic() - started, 3)


def expect_tensor(torch, actual, expected):
    if not actual.is_cuda or not torch.isfinite(actual).all().item():
        raise RuntimeError("Kernel returned a non-CUDA or nonfinite tensor")
    torch.testing.assert_close(actual, expected, rtol=2e-3, atol=2e-3)


def dense_attention(torch, dtype, hardware):
    from trellis2.modules.attention import config, scaled_dot_product_attention
    if config.BACKEND != hardware["attention_backend"]:
        raise RuntimeError("Dense attention was imported before hardware configuration")
    q = torch.zeros((1, 16, 12, 128), dtype=dtype, device="cuda")
    v = torch.ones_like(q)
    expect_tensor(torch, scaled_dot_product_attention(q, q, v), v)
    return {"backend": config.BACKEND, "dtype": str(dtype), "shape": list(q.shape)}


def sparse_attention(torch, dtype, hardware):
    from trellis2.modules import sparse as sp
    if sp.config.ATTN != hardware["sparse_attention_backend"]:
        raise RuntimeError("Sparse attention was imported before hardware configuration")
    feats = torch.zeros((16, 3, 12, 128), dtype=dtype, device="cuda")
    feats[:, 2] = 1
    packed = sp.VarLenTensor(feats, layout=[slice(0, 8), slice(8, 16)])
    out = sp.sparse_scaled_dot_product_attention(packed).feats
    expect_tensor(torch, out, torch.ones((16, 12, 128), dtype=dtype, device="cuda"))
    return {"backend": sp.config.ATTN, "dtype": str(dtype), "tokens": 16}


def fp32_sdpa(torch):
    # The pinned DINO loader uses FP32. This tests its attention primitive;
    # dino_compat.py separately tests the actual encoder after weight setup.
    q = torch.zeros((1, 16, 16, 64), dtype=torch.float32, device="cuda")
    v = torch.ones_like(q)
    out = torch.nn.functional.scaled_dot_product_attention(q, q, v)
    expect_tensor(torch, out, v)
    return {"dtype": "float32", "scope": "PyTorch SDPA primitive, not the full DINO model"}


def grid_coords(torch):
    return torch.tensor(
        [[0, x, y, z] for x in range(3) for y in range(3) for z in range(3)],
        dtype=torch.int32, device="cuda",
    )


def sparse_convolution(torch, dtype):
    from trellis2.modules import sparse as sp
    if sp.config.CONV != "flex_gemm":
        raise RuntimeError("This kernel check requires SPARSE_CONV_BACKEND=flex_gemm")
    feats = torch.ones((27, 32), dtype=dtype, device="cuda")
    tensor = sp.SparseTensor(feats=feats, coords=grid_coords(torch))
    conv = sp.SparseConv3d(32, 32, 3, bias=False).to(device="cuda", dtype=dtype)
    # Pinned FlexGEMM wrapper stores [out, depth, height, width, in].
    conv.weight.zero_()
    conv.weight[:, 1, 1, 1, :].copy_(torch.eye(32, dtype=dtype, device="cuda"))
    expect_tensor(torch, conv(tensor).feats, feats)
    return {"backend": "flex_gemm", "dtype": str(dtype), "voxels": 27}


def sparse_grid_sample(torch):
    from flex_gemm.ops.grid_sample import grid_sample_3d
    feats = torch.ones((27, 3), dtype=torch.float32, device="cuda")
    queries = torch.tensor([[[1.25, 1.25, 1.25], [0.75, 0.75, 0.75]]], device="cuda")
    out = grid_sample_3d(feats, grid_coords(torch), torch.Size([1, 3, 3, 3, 3]),
                         queries, mode="trilinear")
    expect_tensor(torch, out, torch.ones((1, 2, 3), device="cuda"))
    return {"mode": "trilinear", "dtype": "float32", "query_points": 2}


def mesh_operations(torch):
    import cumesh
    vertices = torch.tensor([
        [-.25, -.25, -.25], [.25, -.25, -.25], [.25, .25, -.25], [-.25, .25, -.25],
        [-.25, -.25, .25], [.25, -.25, .25], [.25, .25, .25], [-.25, .25, .25],
    ], dtype=torch.float32, device="cuda")
    faces = torch.tensor([
        [0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
        [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7],
    ], dtype=torch.int32, device="cuda")
    mesh = cumesh.CuMesh()
    mesh.init(vertices, faces)
    mesh.get_edges()
    if tuple(mesh.read_edges().shape) != (18, 2):
        raise RuntimeError("CuMesh returned unexpected cube topology")
    mesh.compute_face_normals()
    normals = mesh.read_face_normals()
    expect_tensor(torch, normals.norm(dim=-1), torch.ones(12, device="cuda"))
    # cuBVH requires more than eight triangles; the closed cube has twelve.
    bvh = cumesh.cuBVH(vertices, faces)
    query = torch.tensor([[1., 0., 0.], [0., 0., 0.]], device="cuda")
    distances, face_ids, barycentric = bvh.unsigned_distance(query, return_uvw=True)
    expect_tensor(torch, distances, torch.tensor([.75, .25], device="cuda"))
    if not ((face_ids >= 0) & (face_ids < 12)).all().item():
        raise RuntimeError("CuBVH returned invalid face indices")
    expect_tensor(torch, barycentric.sum(dim=-1), torch.ones(2, device="cuda"))
    return {"vertices": 8, "triangles": 12, "operations": ["edges", "normals", "bvh_distance"]}


def rasterizer(torch):
    import nvdiffrast.torch as dr
    context = dr.RasterizeCudaContext()
    positions = torch.tensor(
        [[[-.6, -.6, 0., 1.], [.6, -.6, 0., 1.], [0., .6, 0., 1.]]], device="cuda")
    faces = torch.tensor([[0, 1, 2]], dtype=torch.int32, device="cuda")
    colors = torch.ones((1, 3, 3), device="cuda")
    raster, _ = dr.rasterize(context, positions, faces, resolution=[16, 16])
    interpolated, _ = dr.interpolate(colors, raster, faces)
    mask = raster[..., 3] > 0
    if not mask.any().item() or tuple(interpolated.shape) != (1, 16, 16, 3):
        raise RuntimeError("CUDA rasterizer produced no covered pixels or an invalid shape")
    expect_tensor(torch, interpolated[mask], torch.ones_like(interpolated[mask]))
    return {"backend": "CUDA", "resolution": [16, 16]}


def preflight(source, profile, receipt):
    receipt["stage"] = "source"
    source = verify_source(source)
    receipt["source_commit"] = SOURCE_COMMIT
    receipt["stage"] = "cuda_runtime"
    import torch
    total = cuda_preflight(torch, profile, trellis=True)
    hardware = configure_trellis_hardware(torch, profile)
    receipt.update(device=torch.cuda.get_device_name(0), total_vram_gib=total,
                   hardware=hardware, versions=installed_versions(torch))
    require_supported_versions(receipt["versions"], hardware)
    sys.path.insert(0, str(source))
    receipt["stage"] = "flex_gemm_configuration"
    configure_flex_gemm(hardware)
    dtypes = [torch.float16] + ([torch.bfloat16] if hardware["native_bfloat16"] else [])
    checks = []
    for dtype in dtypes:
        suffix = str(dtype).split(".")[-1]
        checks.extend([
            ("dense_attention_" + suffix, lambda dtype=dtype: dense_attention(torch, dtype, hardware)),
            ("sparse_attention_" + suffix, lambda dtype=dtype: sparse_attention(torch, dtype, hardware)),
        ])
    checks.extend([
        ("fp32_sdpa_primitive", lambda: fp32_sdpa(torch)),
        ("flex_gemm_convolution_fp16", lambda: sparse_convolution(torch, torch.float16)),
        ("flex_gemm_convolution_fp32", lambda: sparse_convolution(torch, torch.float32)),
        ("flex_gemm_trilinear_sample", lambda: sparse_grid_sample(torch)),
        ("cumesh_and_bvh", lambda: mesh_operations(torch)),
        ("nvdiffrast_cuda", lambda: rasterizer(torch)),
    ])
    receipt["stage"] = "kernels"
    with torch.no_grad():
        run_checks(checks, lambda: torch.cuda.synchronize(0), receipt["checks"])
    receipt["torch_memory"] = torch_memory_stats(torch)
    receipt.update(status="passed", stage="complete")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--memory-profile", choices=PROFILES)
    args = parser.parse_args(argv)
    receipt = {"format": "trellis-gpu-compat-v1", "status": "failed", "stage": "profile",
               "checks": [], "limitation": LIMITATION}
    try:
        profile = selected_profile(args.memory_profile)
        receipt["memory_profile"] = profile
        # Upstream imports print backend banners. Keep the receipt on stdout
        # and send Python progress messages to the setup log's stderr stream.
        with redirect_stdout(sys.stderr):
            preflight(args.source, profile, receipt)
    except Exception as error:
        if isinstance(error, CheckFailure):
            receipt["stage"] = error.stage
        receipt["error"] = f"{type(error).__name__}: {error}"
    serialized = json.dumps(receipt, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized, encoding="utf-8")
    print(serialized, end="")
    return 0 if receipt["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
