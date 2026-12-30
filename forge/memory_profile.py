"""Shared memory settings for Forge and its isolated inference processes.

The 16gb profile is an experimental operating configuration, not a measured
upper bound. CUDA extensions allocate outside PyTorch's memory counters.
"""
from __future__ import annotations

import os
import sys

ENVIRONMENT_KEY = "TRELLIS_MEMORY_PROFILE"
PROFILES = ("standard", "16gb")
GIB = 1024 ** 3
MIB = 1024 ** 2


def selected_profile(value=None, *, environ=None):
    env = os.environ if environ is None else environ
    profile = env.get(ENVIRONMENT_KEY, "standard") if value is None else value
    if profile not in PROFILES:
        raise ValueError("Memory profile must be standard or 16gb (" + ENVIRONMENT_KEY + ")")
    return profile


def generation_settings(resolution, texture, decimation, profile=None):
    if resolution not in (512, 1024, 1536) or texture not in (1024, 2048, 4096):
        raise ValueError("bad quality preset")
    if type(decimation) is not int or not 50000 <= decimation <= 1000000:
        raise ValueError("target triangles outside safety range")
    if selected_profile(profile) == "16gb":
        return 512, 1024, min(decimation, 100000)
    return resolution, texture, decimation


def effective_quality(quality, profile=None):
    if quality not in ("draft", "quality", "ultra"):
        raise ValueError("quality must be draft quality ultra")
    if selected_profile(profile) == "16gb" and quality != "draft":
        print("[memory] 16gb profile: using draft geometry and textures", file=sys.stderr, flush=True)
        return "draft"
    return quality


def effective_planner(planner, profile=None):
    if planner not in ("deterministic", "muse", "openai"):
        raise ValueError("planner must be deterministic, muse or openai")
    if selected_profile(profile) == "16gb" and planner == "muse":
        print("[memory] 16gb profile: using deterministic planning; Muse 30B is disabled", file=sys.stderr, flush=True)
        return "deterministic"
    return planner


def require_muse(profile=None):
    if selected_profile(profile) == "16gb":
        raise RuntimeError("Muse 30B is disabled by the 16gb memory profile; use deterministic or OpenAI planning")


def cuda_preflight(torch, profile=None, *, trellis=False):
    """Check capacity before loading weights; never terminate another process."""
    profile = selected_profile(profile)
    if not torch.cuda.is_available():
        raise RuntimeError("A CUDA GPU is required for neural generation")
    total = torch.cuda.get_device_properties(0).total_memory
    # A nominal 16 GB T4 exposes about 15109 MiB with ECC enabled. Requiring
    # 15 GiB (15360 MiB) would incorrectly reject the target card.
    minimum = 14500 * MIB if profile == "16gb" else (23.5 * GIB if trellis else 0)
    if total < minimum:
        raise RuntimeError(f"GPU memory {total / MIB:.0f} MiB is below the {minimum / MIB:g} MiB minimum for {profile}")
    if profile == "16gb":
        free, _ = torch.cuda.mem_get_info(0)
        if free < 14000 * MIB:
            raise RuntimeError(
                f"16gb profile needs at least 14000 MiB free before inference; found {free / MIB:.0f} MiB. "
                "Close other GPU applications and retry."
            )
        print("[memory] Experimental 16gb profile: sequential stages, 512 generation, CPU offload", file=sys.stderr, flush=True)
    torch.cuda.reset_peak_memory_stats(0)
    return total / GIB


def cuda_hardware(torch):
    """Use native hardware capability; BF16 emulation does not enable kernels."""
    major, minor = torch.cuda.get_device_capability(0)
    if (major, minor) < (7, 5):
        raise RuntimeError("This inference configuration requires a Turing (SM 7.5) or newer CUDA GPU")
    return {"compute_capability": f"{major}.{minor}", "native_bfloat16": major >= 8}


def configure_trellis_hardware(torch, profile=None):
    """Set the pinned upstream's attention environment before importing it."""
    selected_profile(profile)
    hardware = cuda_hardware(torch)
    if not hardware["native_bfloat16"]:
        # The pinned sparse attention implementation does not support SDPA.
        # xFormers' CUTLASS implementation supports Turing with FP16/FP32.
        os.environ["ATTN_BACKEND"] = "xformers"
        os.environ["SPARSE_ATTN_BACKEND"] = "xformers"
        print("[memory] SM 7.5: using xFormers attention and FP16 flow computation", file=sys.stderr, flush=True)
    dense = os.environ.get("ATTN_BACKEND", "flash_attn")
    sparse = os.environ.get("SPARSE_ATTN_BACKEND", dense)
    if dense not in ("xformers", "flash_attn", "flash_attn_3", "sdpa", "naive"):
        raise ValueError("Unsupported TRELLIS dense attention backend: " + dense)
    if sparse not in ("xformers", "flash_attn", "flash_attn_3"):
        # This mirrors the pinned sparse config's default for a dense-only
        # backend such as SDPA when no separate sparse backend was selected.
        if "SPARSE_ATTN_BACKEND" in os.environ:
            raise ValueError("Unsupported TRELLIS sparse attention backend: " + sparse)
        sparse = "flash_attn"
    hardware.update(attention_backend=dense, sparse_attention_backend=sparse,
                    flow_compute_dtype="checkpoint" if hardware["native_bfloat16"] else "float16")
    return hardware


def configure_flex_gemm(hardware):
    """Disable FlexGEMM's own TF32 setting on hardware without TF32 support."""
    if hardware["native_bfloat16"]:
        return
    import importlib
    config = importlib.import_module("flex_gemm.kernels.triton.spconv.config")
    if not hasattr(config, "allow_tf32"):
        raise RuntimeError("Unsupported FlexGEMM configuration; cannot select T4-compatible math")
    config.allow_tf32 = False
    hardware["flex_gemm_allow_tf32"] = False


def apply_trellis_precision(pipeline, torch, hardware):
    """Use each flow model's native conversion, preserving its FP32 boundaries."""
    converted = []
    if hardware["native_bfloat16"]:
        return converted
    for name, model in pipeline.models.items():
        if getattr(model, "dtype", None) != torch.bfloat16:
            continue
        convert = getattr(model, "convert_to", None)
        if not callable(convert):
            raise RuntimeError("Cannot convert BF16 model for T4: " + name)
        convert(torch.float16)
        if model.dtype != torch.float16:
            raise RuntimeError("Model did not switch to FP16 for T4: " + name)
        converted.append(name)
    return converted


def torch_memory_stats(torch):
    """Actual allocator peaks for this process, excluding non-PyTorch CUDA use."""
    torch.cuda.synchronize(0)
    return {
        "peak_allocated_gib": round(torch.cuda.max_memory_allocated(0) / GIB, 3),
        "peak_reserved_gib": round(torch.cuda.max_memory_reserved(0) / GIB, 3),
        "scope": "PyTorch CUDA allocator in this process only; excludes CUDA extensions and other processes",
    }
