"""Pinned Meta DINOv3 weights from a public licensed redistribution."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

OFFICIAL = "facebook/dinov3-vitl16-pretrain-lvd1689m"
MIRROR = "kryveil/dinov3-vitl16-pretrain-lvd1689m"
REVISION = "0658766cb92e89327fc31e799debb4655a7a9a6f"
WEIGHTS_SHA256 = "dcb2e45127cccbf1601e5f42fef165eea275c8e5213197e8dcf3f48822718179"
WEIGHTS_BYTES = 1212559808
# Canonical JSON (sorted keys, two-space indentation, final newline) from the
# pinned mirror's published config.json. All fields, not just dimensions.
CONFIG_SHA256 = "135ecd23e34a70b6fbed8b083fdecb319b7e3a54e3d849258bbe4ddcf1783bb5"
FILES = {"config.json", "model.safetensors", "LICENSE.md"}
LICENSE_URL = "https://github.com/facebookresearch/dinov3/blob/main/LICENSE.md"


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate key in DINO configuration")
        result[key] = value
    return result


def verify(folder):
    folder = Path(folder)
    if folder.is_symlink() or not folder.is_dir() or {p.name for p in folder.iterdir()} != FILES:
        raise RuntimeError("DINOv3 directory is missing or contains unexpected files")
    for name in FILES:
        p = folder / name
        if p.is_symlink() or not p.is_file():
            raise RuntimeError("DINOv3 requires ordinary local files: " + name)
    config = folder / "config.json"
    if config.stat().st_size > 8192:
        raise RuntimeError("DINOv3 config exceeds size cap")
    canonical = (json.dumps(json.loads(config.read_text(), object_pairs_hook=unique_object),
                            sort_keys=True, indent=2, allow_nan=False) + "\n").encode()
    if hashlib.sha256(canonical).hexdigest() != CONFIG_SHA256:
        raise RuntimeError("DINOv3 configuration differs from pinned configuration")
    weights = folder / "model.safetensors"
    if weights.stat().st_size != WEIGHTS_BYTES or digest(weights) != WEIGHTS_SHA256:
        raise RuntimeError("DINOv3 weight SHA-256 or size mismatch; refusing substitute weights")
    license_file = folder / "LICENSE.md"
    if not 1000 <= license_file.stat().st_size <= 32000 or not license_file.read_text().startswith("# DINOv3 License"):
        raise RuntimeError("DINOv3 license missing or invalid")
    return folder.resolve()


def prepare(root, *, approve=False, download=None):
    models = Path(root) / "models"
    models.mkdir(parents=True, exist_ok=True)
    target = models / "dinov3-vitl16-pinned"
    if target.exists() or target.is_symlink():
        result = verify(target)
        print("[DINOv3] Verified cached pinned Meta weights", flush=True)
        return result
    if not approve:
        raise PermissionError("DINOv3 installation requires --approve and compliance with " + LICENSE_URL)
    if download is None:
        from huggingface_hub import hf_hub_download
        download = hf_hub_download
    print("[DINOv3] Downloading pinned licensed mirror (1.21 GB); terms: " + LICENSE_URL, flush=True)
    with tempfile.TemporaryDirectory(prefix=".dino-stage-", dir=models) as tmp:
        stage = Path(tmp) / "model"
        stage.mkdir()
        for name in ("LICENSE.md", "config.json", "model.safetensors"):
            download(repo_id=MIRROR, revision=REVISION, filename=name, local_dir=str(stage), token=False)
        cache = stage / ".cache"
        if cache.is_symlink():
            raise RuntimeError("Unexpected symlink in DINOv3 download")
        if cache.exists():
            shutil.rmtree(cache)
        verify(stage)
        os.replace(stage, target)
    print("[DINOv3] Pinned weight SHA-256 and configuration verified", flush=True)
    return target.resolve()


@contextmanager
def local_pipeline_config(model, dino, *, pre_masked=False):
    """Use upstream config_file API without modifying the locked model snapshot."""
    model, dino = Path(model).resolve(), Path(dino).resolve()
    config = json.loads((model / "pipeline.json").read_text(), object_pairs_hook=unique_object)
    extractor = config["args"]["image_cond_model"]
    if (config.get("name") != "Trellis2ImageTo3DPipeline" or extractor.get("name") != "DinoV3FeatureExtractor"
            or extractor["args"].get("model_name") != OFFICIAL):
        raise RuntimeError("Unexpected TRELLIS image encoder configuration; refusing replacement")
    extractor["args"]["model_name"] = str(dino)
    if pre_masked:
        rembg = config["args"]["rembg_model"]
        if rembg.get("name") != "BiRefNet" or rembg.get("args", {}).get("model_name") != "briaai/RMBG-2.0":
            raise RuntimeError("Unexpected TRELLIS background-removal contract")
        config["args"]["rembg_model"] = {"name": "ForgePreMasked", "args": {}}
    with tempfile.TemporaryDirectory(prefix=".trellis-pipeline-", dir=model.parent) as tmp:
        file = Path(tmp) / "pipeline.json"
        file.write_text(json.dumps(config, indent=2) + "\n")
        yield os.path.relpath(file, model)


def preflight_bria():
    from huggingface_hub import hf_hub_download
    repo = "briaai/RMBG-2.0"
    try:
        hf_hub_download(repo_id=repo, filename="config.json", token=True)
    except Exception as exc:
        raise RuntimeError("BRIA background-removal access check failed. Check authorization/network at https://huggingface.co/briaai/RMBG-2.0; existing HF token needs read access. " + type(exc).__name__) from exc
    print("[preflight] BRIA RMBG-2.0 config access verified", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--approve", action="store_true")
    parser.add_argument("--check-bria", action="store_true")
    args = parser.parse_args()
    try:
        prepare(args.home, approve=args.approve)
        if args.check_bria:
            preflight_bria()
    except (RuntimeError, ValueError, OSError) as exc:
        parser.exit(9, "DINOv3/dependency preflight failed: " + str(exc) + "\n")
