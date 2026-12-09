"""Offline fixtures; no downloading real weights or running a GPU."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "forge"))
import dino_weights as d


class DinoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.data = {"config.json": b'{"model_type":"dinov3_vit"}',
                     "model.safetensors": b"synthetic model fixture",
                     "LICENSE.md": b"# DINOv3 License\n" + b"test " * 300}
        canonical = (json.dumps(json.loads(self.data["config.json"]), sort_keys=True, indent=2) + "\n").encode()
        p = patch.multiple(d, WEIGHTS_BYTES=len(self.data["model.safetensors"]),
                           WEIGHTS_SHA256=hashlib.sha256(self.data["model.safetensors"]).hexdigest(),
                           CONFIG_SHA256=hashlib.sha256(canonical).hexdigest())
        p.start(); self.addCleanup(p.stop)
        self.calls = []

    def download(self, **kwargs):
        self.calls.append(kwargs)
        folder = Path(kwargs["local_dir"])
        (folder / kwargs["filename"]).write_bytes(self.data[kwargs["filename"]])
        (folder / ".cache").mkdir(exist_ok=True)

    def test_pinned_download_and_cache(self):
        folder = d.prepare(self.root, approve=True, download=self.download)
        self.assertEqual({x.name for x in folder.iterdir()}, d.FILES)
        self.assertEqual(len(self.calls), 3)
        for args in self.calls:
            self.assertEqual(args["repo_id"], d.MIRROR)
            self.assertEqual(args["revision"], d.REVISION)
            self.assertIs(args["token"], False)
        self.assertEqual(d.prepare(self.root, download=self.download), folder)
        self.assertEqual(len(self.calls), 3)

    def test_corrupt_cache_rejected_not_redownloaded(self):
        folder = d.prepare(self.root, approve=True, download=self.download)
        p = folder / "model.safetensors"
        p.write_bytes(b"X" * d.WEIGHTS_BYTES)
        with self.assertRaisesRegex(RuntimeError, "SHA-256"):
            d.prepare(self.root, approve=True, download=self.download)
        self.assertEqual(len(self.calls), 3)

    def test_bad_new_weights_never_installed(self):
        self.data["model.safetensors"] = b"X" * d.WEIGHTS_BYTES
        with self.assertRaisesRegex(RuntimeError, "SHA-256"):
            d.prepare(self.root, approve=True, download=self.download)
        self.assertFalse((self.root / "models/dinov3-vitl16-pinned").exists())

    def test_config_and_extra_files_rejected(self):
        folder = d.prepare(self.root, approve=True, download=self.download)
        p = folder / "config.json"
        p.write_text('{"model_type":"dinov3_vit","auto_map":{}}')
        with self.assertRaisesRegex(RuntimeError, "configuration"):
            d.verify(folder)
        p.write_bytes(self.data["config.json"])
        (folder / "untrusted.py").write_text("raise Exception()")
        with self.assertRaisesRegex(RuntimeError, "unexpected files"):
            d.verify(folder)

    def test_symlink_and_approval_rejected(self):
        with self.assertRaises(PermissionError):
            d.prepare(self.root, download=self.download)
        folder = d.prepare(self.root, approve=True, download=self.download)
        file = folder / "model.safetensors"
        target = self.root / "other"
        file.rename(target)
        file.symlink_to(target)
        with self.assertRaisesRegex(RuntimeError, "ordinary local files"):
            d.verify(folder)

    def test_local_pipeline_keeps_original_unchanged(self):
        folder = d.prepare(self.root, approve=True, download=self.download)
        model = self.root / "models/trellis"
        model.mkdir()
        config = model / "pipeline.json"
        original = {"name":"Trellis2ImageTo3DPipeline", "args":{"models":{"shape":"ckpts/shape"},
                    "image_cond_model":{"name":"DinoV3FeatureExtractor","args":{"model_name":d.OFFICIAL}},
                    "rembg_model":{"name":"BiRefNet","args":{"model_name":"briaai/RMBG-2.0"}}}}
        config.write_text(json.dumps(original))
        saved = config.read_bytes()
        with d.local_pipeline_config(model, folder) as relative:
            effective = model / relative
            actual = json.loads(effective.read_text())
            self.assertEqual(actual["args"]["image_cond_model"]["args"]["model_name"], str(folder))
            actual["args"]["image_cond_model"]["args"]["model_name"] = d.OFFICIAL
            self.assertEqual(actual, original)
            self.assertEqual(config.read_bytes(), saved)
        self.assertFalse(effective.exists())
        original["args"]["image_cond_model"]["args"]["model_name"] = "unknown/replacement"
        config.write_text(json.dumps(original))
        with self.assertRaisesRegex(RuntimeError, "Unexpected TRELLIS"):
            with d.local_pipeline_config(model, folder): pass


if __name__ == "__main__":
    unittest.main()
