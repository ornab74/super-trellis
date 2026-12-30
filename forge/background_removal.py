"""Pinned public BiRefNet ONNX preprocessing; no downloaded Python model code."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import tempfile

from memory_profile import selected_profile

REPO = "onnx-community/BiRefNet-ONNX"
REVISION = "8a33de56c04d57fa8411d9b3760682797dd4568c"
WEIGHTS = "onnx/model.onnx"
WEIGHTS_SHA256 = "58f621f00f5d756097615970a88a791584600dcf7c45b18a0a6267535a1ebd3c"
WEIGHTS_BYTES = 972666916
ORT_VERSION = "1.20.2"
ORT_SHA256 = "dfba508f110ec062dedfd3032e6eee8cde325026e9d7c5792884e8b9d4ebb9c3"
ORT_WHEEL = ("https://files.pythonhosted.org/packages/04/ad/"
             "4e5534dcaafe36f596792ebd0049177f7f0b7afa0f696505974ed1d6f72c/"
             "onnxruntime_gpu-1.20.2-cp310-cp310-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl")


# PyTorch CUDA 12 wheels install NVIDIA shared libraries under site-packages.
# ORT 1.20.2 has no preload_dlls helper (introduced in 1.21), and importing
# torch alone does not necessarily load every split cuDNN 9 component.
CUDA_WHEEL_LIBS = ("cudnn", "cublas", "cuda_runtime", "cufft", "curand",
                   "nvjitlink", "cuda_nvrtc", "cusolver", "cusparse", "nccl",
                   "nvtx", "cuda_cupti")


def cuda_library_dirs(prefix=None, package_dirs=None):
    """Find existing runtime libraries in this interpreter's environment only."""
    prefix = Path(sys.prefix if prefix is None else prefix).resolve()
    if package_dirs is None:
        package_dirs = [sysconfig.get_path(key) for key in ("purelib", "platlib")]
    candidates = []
    for site in package_dirs:
        if site:
            site = Path(site)
            candidates.extend(site / "nvidia" / name / "lib" for name in CUDA_WHEEL_LIBS)
            candidates.append(site / "torch" / "lib")
    candidates.extend((prefix / "lib", prefix / "targets/x86_64-linux/lib"))
    found = []
    for candidate in candidates:
        path = candidate.resolve()
        if (path.is_relative_to(prefix) and path.is_dir()
                and "stubs" not in path.parts and str(path) not in found):
            found.append(str(path))
    return found


def cuda_loader_env(environ, library_dirs):
    """Prefer this environment's real CUDA libraries, never link-only stubs."""
    env = dict(environ)
    paths = list(library_dirs)
    for entry in env.get("LD_LIBRARY_PATH", "").split(":"):
        if entry and Path(entry).is_absolute() and "stubs" not in Path(entry).resolve().parts:
            paths.append(entry)
    if paths:
        env["LD_LIBRARY_PATH"] = ":".join(dict.fromkeys(paths))
    else:
        env.pop("LD_LIBRARY_PATH", None)
    return env


def reexec_with_cuda_libraries():
    """Set the ELF loader path before Python starts, only in the mask CLI."""
    if selected_profile() == "16gb" or sys.platform != "linux":
        return
    dirs = cuda_library_dirs()
    env = cuda_loader_env(os.environ, dirs)
    if env.get("LD_LIBRARY_PATH") == os.environ.get("LD_LIBRARY_PATH"):
        return  # Idempotent: the replacement process already has these paths.
    print(f"[RMBG] Reusing {len(dirs)} existing CUDA/library directories (no package changes)", flush=True)
    if not any((Path(p) / "libcudnn_adv.so.9").is_file() for p in dirs):
        print("[RMBG] cuDNN 9 advanced library not found in Python environment; checking system loader/CPU fallback", flush=True)
    os.execve(sys.executable, [sys.executable, "-u", *sys.argv], env)


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for piece in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(piece)
    return h.hexdigest()


def verify(folder):
    folder = Path(folder)
    if folder.is_symlink() or not folder.is_dir() or {p.name for p in folder.iterdir()} != {"model.onnx"}:
        raise RuntimeError("BiRefNet cache must contain only the pinned ONNX file")
    path = folder / "model.onnx"
    if path.is_symlink() or not path.is_file() or path.stat().st_size != WEIGHTS_BYTES or digest(path) != WEIGHTS_SHA256:
        raise RuntimeError("BiRefNet ONNX size/SHA-256 mismatch; refusing model substitution")
    return path.resolve()


def prepare(root, *, approve=False, download=None):
    models = Path(root) / "models"
    models.mkdir(parents=True, exist_ok=True)
    target = models / "birefnet-onnx-pinned"
    if target.exists() or target.is_symlink():
        path = verify(target)
        print("[RMBG] Verified cached public BiRefNet ONNX weights", flush=True)
        return path
    if not approve:
        raise PermissionError("BiRefNet download requires --approve")
    if download is None:
        from huggingface_hub import hf_hub_download
        download = hf_hub_download
    print("[RMBG] Downloading pinned public BiRefNet ONNX (973 MB; MIT model card)", flush=True)
    with tempfile.TemporaryDirectory(prefix=".birefnet-", dir=models) as tmp:
        downloaded = Path(tmp) / "download"
        clean = Path(tmp) / "verified"
        clean.mkdir()
        download(repo_id=REPO, revision=REVISION, filename=WEIGHTS, local_dir=str(downloaded), token=False)
        path = downloaded / WEIGHTS
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(downloaded.resolve()):
            raise RuntimeError("Unexpected BiRefNet download path")
        os.replace(path, clean / "model.onnx")
        verify(clean)
        os.replace(clean, target)
    print("[RMBG] Model SHA-256 verified", flush=True)
    return target.resolve() / "model.onnx"


def prepare_runtime(root, *, approve=False):
    """Install an exact official CPython 3.10 wheel outside the Conda environment."""
    tools = Path(root) / "tools"
    tools.mkdir(parents=True, exist_ok=True)
    target = tools / ("rembg-ort-gpu-" + ORT_VERSION)
    marker = target / "forge-wheel.json"
    expected = {"version": ORT_VERSION, "wheel_sha256": ORT_SHA256}
    if target.exists() or target.is_symlink():
        if target.is_symlink() or marker.is_symlink() or not marker.is_file() or json.loads(marker.read_text()) != expected:
            raise RuntimeError("Background-removal runtime cache has an invalid wheel receipt")
        return target.resolve()
    if not approve:
        raise PermissionError("ONNX Runtime installation requires --approve")
    print("[RMBG] Installing hash-pinned ONNX Runtime CUDA 12 wheel in a private tools directory", flush=True)
    with tempfile.TemporaryDirectory(prefix=".rembg-ort-", dir=tools) as tmp:
        stage = Path(tmp) / "runtime"
        # This inference-only subprocess uses the existing environment's numpy
        # and does not upgrade torch, CUDA, numpy or other Conda dependencies.
        subprocess.run([sys.executable, "-m", "pip", "--isolated", "install", "--disable-pip-version-check",
                        "--no-deps", "--only-binary=:all:", "--target", str(stage),
                        ORT_WHEEL + "#sha256=" + ORT_SHA256], check=True, timeout=900)
        (stage / marker.name).write_text(json.dumps(expected) + "\n")
        os.replace(stage, target)
    return target.resolve()


def load_runtime(folder, *, cuda=True):
    # CPU masking in the 16 GB profile must not initialize a CUDA runtime.
    # Standard mode imports torch to load its compatible CUDA/cuDNN libraries.
    if cuda:
        import torch
    sys.path.insert(0, str(folder))
    import onnxruntime as ort
    if ort.__version__ != ORT_VERSION or not Path(ort.__file__).resolve().is_relative_to(Path(folder).resolve()):
        raise RuntimeError("Wrong ONNX Runtime imported; isolated pinned runtime required")
    return ort


def new_session(ort, path, cuda):
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = min(12, os.cpu_count() or 1)
    opts.inter_op_num_threads = 1
    # Do not write an optimized graph into the locked model directory.
    providers = ["CUDAExecutionProvider", "CPUExecutionProvider"] if cuda else ["CPUExecutionProvider"]
    session = ort.InferenceSession(str(path), sess_options=opts, providers=providers)
    session.disable_fallback()
    return session


def apply_mask(image, session):
    import numpy as np
    from PIL import Image
    rgb = image.convert("RGB")
    arr = np.asarray(rgb.resize((1024, 1024), Image.Resampling.BILINEAR), dtype=np.float32) / 255.0
    mean = np.array([.485, .456, .406], dtype=np.float32)
    std = np.array([.229, .224, .225], dtype=np.float32)
    x = np.ascontiguousarray(((arr - mean) / std).transpose(2, 0, 1)[None], dtype=np.float32)
    if [i.name for i in session.get_inputs()] != ["input_image"] or "output_image" not in [o.name for o in session.get_outputs()]:
        raise RuntimeError("Unexpected BiRefNet ONNX input/output contract")
    logits = np.asarray(session.run(["output_image"], {"input_image": x})[0]).squeeze()
    if logits.shape != (1024, 1024) or not np.isfinite(logits).all():
        raise RuntimeError("BiRefNet returned an invalid mask tensor")
    alpha = (255 / (1 + np.exp(-np.clip(logits.astype(np.float32), -80, 80)))).astype(np.uint8)
    matte = Image.fromarray(alpha).resize(rgb.size, Image.Resampling.BILINEAR)
    lo, hi = matte.getextrema()
    if hi <= 204 or lo >= 204:
        raise RuntimeError("BiRefNet mask has no usable foreground or background")
    rgb.putalpha(matte)
    return rgb


def prepare_reference(root, source, output, *, approve=False, force_mask=False):
    from PIL import Image
    profile = selected_profile()
    use_cuda = profile != "16gb"
    source, output = Path(source), Path(output)
    if source.resolve() == output.resolve():
        raise ValueError("Mask output must not overwrite the original reference")
    with Image.open(source) as im:
        image = im.convert("RGBA")
    lo, hi = image.getchannel("A").getextrema()
    if not force_mask and lo < 255 and hi > 204:
        provider = "source_alpha"
        result = image
    else:
        path = prepare(root, approve=approve)
        ort = load_runtime(prepare_runtime(root, approve=approve), cuda=use_cuda)
        session = None
        if use_cuda and "CUDAExecutionProvider" in ort.get_available_providers():
            try:
                session = new_session(ort, path, True)
                if session.get_providers()[0] != "CUDAExecutionProvider":
                    session = None
                    print("[RMBG] CUDA provider unavailable; using CPU for background removal only", flush=True)
                else:
                    result = apply_mask(image, session)
            except Exception as exc:
                session = None
                print("[RMBG] CUDA mask attempt failed (" + type(exc).__name__ + "); retrying mask on CPU only", flush=True)
        if session is None:
            if not use_cuda:
                print("[RMBG] 16 GB profile: CPU mask inference to preserve GPU memory", flush=True)
            else:
                print("[RMBG] CPU mask inference; TRELLIS and Muse remain GPU-only", flush=True)
            session = new_session(ort, path, False)
            result = apply_mask(image, session)
        provider = session.get_providers()[0]
        del session
    output.parent.mkdir(parents=True, exist_ok=True)
    result.save(output, format="PNG")
    report = {"source_sha256": digest(source), "output_sha256": digest(output), "provider": provider,
              "memory_profile": profile,
              "model": REPO if provider != "source_alpha" else None,
              "revision": REVISION if provider != "source_alpha" else None,
              "weights_sha256": WEIGHTS_SHA256 if provider != "source_alpha" else None,
              "note": "Public BiRefNet alternative, not BRIA RMBG-2.0"}
    output.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n")
    print("[RMBG] Reference alpha ready: " + provider, flush=True)
    return report


class PreMaskedOnly:
    """TRELLIS adapter: input must already have usable alpha; no network fallback."""
    def to(self, device):
        return self

    def cuda(self):
        return self

    def cpu(self):
        return self

    def __call__(self, image):
        raise RuntimeError("TRELLIS expected a verified alpha-masked reference; BRIA fallback prohibited")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--approve", action="store_true")
    parser.add_argument("--force-mask", action="store_true")
    args = parser.parse_args()
    reexec_with_cuda_libraries()
    prepare_reference(args.home, args.image, args.output, approve=args.approve, force_mask=args.force_mask)
