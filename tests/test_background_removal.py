"""Offline fixtures for pinned ONNX files, alpha conversion and pipeline adapter."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

try:
    import numpy as np
    from PIL import Image
except ImportError:
    np = Image = None
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "forge"))
import background_removal as b
import dino_weights as d


class FakeSession:
    def get_inputs(self): return [SimpleNamespace(name="input_image")]
    def get_outputs(self): return [SimpleNamespace(name="output_image")]
    def run(self, outputs, inputs):
        assert outputs == ["output_image"]
        assert inputs["input_image"].shape == (1, 3, 1024, 1024)
        assert inputs["input_image"].dtype == np.float32
        result = np.full((1, 1, 1024, 1024), -10, dtype=np.float32)
        result[:, :, 256:768, 256:768] = 10
        return [result]


class TestBackgroundRemoval(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bytes = b"fixture ONNX"
        pin = patch.multiple(b, WEIGHTS_BYTES=len(self.bytes), WEIGHTS_SHA256=hashlib.sha256(self.bytes).hexdigest())
        pin.start(); self.addCleanup(pin.stop)
        self.calls = []

    def download(self, **kwargs):
        self.calls.append(kwargs)
        path = Path(kwargs["local_dir"]) / kwargs["filename"]
        path.parent.mkdir(parents=True)
        path.write_bytes(self.bytes)

    def test_download_and_cache(self):
        result = b.prepare(self.root, approve=True, download=self.download)
        self.assertEqual(result.read_bytes(), self.bytes)
        self.assertEqual(self.calls[0]["repo_id"], b.REPO)
        self.assertEqual(self.calls[0]["revision"], b.REVISION)
        self.assertIs(self.calls[0]["token"], False)
        self.assertEqual(b.prepare(self.root, download=self.download), result)
        self.assertEqual(len(self.calls), 1)

    def test_bad_weights_rejected(self):
        self.bytes = b"tampered!!!"
        with self.assertRaisesRegex(RuntimeError, "SHA-256"):
            b.prepare(self.root, approve=True, download=self.download)
        self.assertFalse((self.root / "models/birefnet-onnx-pinned").exists())

    def test_cache_extra_and_symlink(self):
        path = b.prepare(self.root, approve=True, download=self.download)
        extra = path.parent / "untrusted.py"
        extra.write_text("raise Exception()")
        with self.assertRaises(RuntimeError): b.verify(path.parent)
        extra.unlink()
        outside = self.root / "outside"
        path.rename(outside); path.symlink_to(outside)
        with self.assertRaises(RuntimeError): b.verify(path.parent)

    @unittest.skipUnless(np is not None and Image is not None, "requires numpy and Pillow")
    def test_mask_contract(self):
        rgb = Image.new("RGB", (200, 100), (100, 120, 200))
        out = b.apply_mask(rgb, FakeSession())
        self.assertEqual(out.mode, "RGBA")
        self.assertEqual(out.size, rgb.size)
        self.assertEqual(out.getchannel("A").getextrema(), (0, 254))
        with patch.object(FakeSession, "run", return_value=[np.zeros((1, 1, 1024, 1024), dtype=np.float32)]):
            with self.assertRaisesRegex(RuntimeError, "foreground"):
                b.apply_mask(rgb, FakeSession())

    @unittest.skipUnless(np is not None and Image is not None, "requires numpy and Pillow")
    def test_existing_alpha_preserved(self):
        src = self.root / "original.png"; dst = self.root / "masked.png"
        im = Image.new("RGBA", (16, 16), (255, 0, 0, 0)); im.putpixel((5, 5), (255, 0, 0, 255)); im.save(src)
        with patch.object(b, "prepare", side_effect=AssertionError("unexpected model download")):
            receipt = b.prepare_reference(self.root, src, dst)
        self.assertEqual(receipt["provider"], "source_alpha")
        self.assertEqual(Image.open(dst).getchannel("A").getextrema(), (0, 255))
        self.assertEqual(json.loads(dst.with_suffix(".json").read_text())["source_sha256"], b.digest(src))

    def test_pipeline_config_and_fail_closed_adapter(self):
        model = self.root / "trellis"; model.mkdir()
        encoder = self.root / "dino"; encoder.mkdir()
        cfg = {"name": "Trellis2ImageTo3DPipeline", "args": {"image_cond_model": {"name": "DinoV3FeatureExtractor", "args": {"model_name": d.OFFICIAL}}, "rembg_model": {"name": "BiRefNet", "args": {"model_name": "briaai/RMBG-2.0"}}}}
        original = model / "pipeline.json"; original.write_text(json.dumps(cfg))
        with d.local_pipeline_config(model, encoder, pre_masked=True) as relative:
            parsed = json.loads((model / relative).read_text())
            self.assertEqual(parsed["args"]["rembg_model"], {"name": "ForgePreMasked", "args": {}})
            self.assertEqual(json.loads(original.read_text()), cfg)
        self.assertFalse((model / relative).exists())
        adapter = b.PreMaskedOnly()
        self.assertIs(adapter.cuda().cpu(), adapter)
        with self.assertRaisesRegex(RuntimeError, "alpha-masked"):
            adapter(object())


if __name__ == "__main__": unittest.main()
