#!/usr/bin/env python3
"""Offline regression for Hugging Face hidden snapshot files and model integrity."""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile

REPO = Path(__file__).resolve().parents[1]
FORGE = REPO / "forge" / "trellis_forge.py"
module_spec = importlib.util.spec_from_file_location("trellis_forge_fixture", FORGE)
assert module_spec and module_spec.loader
forge = importlib.util.module_from_spec(module_spec)
sys.modules[module_spec.name] = forge
module_spec.loader.exec_module(forge)

with tempfile.TemporaryDirectory(prefix="trellis-hf-inventory-test-") as temp:
    root = Path(temp)
    name = "microsoft/TRELLIS.2-4B"
    base = root / "models" / "microsoft--TRELLIS.2-4B"
    (base / "transformer").mkdir(parents=True)
    original_files = {
        ".gitattributes": b"*.safetensors filter=lfs diff=lfs merge=lfs -text\n",
        "README.md": b"fixture model repo\n",
        "transformer/diffusion_pytorch_model.safetensors": b"fixture bytes only",
    }
    for rel, body in original_files.items():
        path = base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    cache = base / ".cache" / "huggingface" / "download"
    cache.mkdir(parents=True)
    (cache / "temporary.lock").write_text("download state")
    lock = {
        "repo": name,
        "revision": "a" * 40,
        "files": {rel: {"sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body)}
                  for rel, body in original_files.items()},
    }
    (root / "models" / "microsoft--TRELLIS.2-4B.lock.json").write_text(json.dumps(lock))

    report = forge.verify_download(root, name)
    assert report["ok"] is True and report["verified"] == 3, report
    cli = [sys.executable, str(FORGE), "--home", str(root), "verify", "trellis"]
    assert subprocess.run(cli, capture_output=True).returncode == 0

    (base / "transformer/diffusion_pytorch_model.safetensors").write_bytes(b"altered")
    report = forge.verify_download(root, name)
    assert report["ok"] is False and "transformer/diffusion_pytorch_model.safetensors" in report["errors"], report
    assert subprocess.run(cli, capture_output=True).returncode != 0, "CLI silently accepted a corrupt model"
    (base / "transformer/diffusion_pytorch_model.safetensors").write_bytes(original_files["transformer/diffusion_pytorch_model.safetensors"])

    (base / ".unexpected_hidden").write_bytes(b"unexpected")
    report = forge.verify_download(root, name)
    assert report["ok"] is False and "extra: .unexpected_hidden" in report["errors"], report
    (base / ".unexpected_hidden").unlink()

    (base / ".gitattributes").unlink()
    report = forge.verify_download(root, name)
    assert report["ok"] is False and "missing: .gitattributes" in report["errors"], report
    (base / ".gitattributes").write_bytes(original_files[".gitattributes"])

    (base / "extra_link").symlink_to("README.md")
    report = forge.verify_download(root, name)
    assert report["ok"] is False and "extra: extra_link" in report["errors"], report
    (base / "extra_link").unlink()
    assert forge.verify_download(root, name)["ok"] is True

print("PASS: locked .gitattributes, ignored .cache, corruption, missing/extra files, symlink and CLI exit status")
