"""Offline regression tests for both DINOv3 encoder layouts."""
from pathlib import Path
from contextlib import nullcontext
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "forge"))
import dino_compat as d


class DinoCompatTests(unittest.TestCase):
    def test_preflight_runs_only_requested_resolution(self):
        observed = []
        class Extractor:
            def __init__(self, model):
                self.model = NS(config=NS(patch_size=16, num_register_tokens=4, hidden_size=3))
            def cuda(self):
                observed.append("cuda")
            def cpu(self):
                observed.append("cpu")
            def __call__(self, images):
                observed.append(self.image_size)
                return NS(shape=(1, (self.image_size // 16) ** 2 + 5, 3), is_cuda=True)
        image = NS(convert=lambda _: object())
        modules = {
            "torch": NS(cuda=NS(is_available=lambda: True), no_grad=nullcontext,
                        isfinite=lambda _: NS(all=lambda: NS(item=lambda: True))),
            "transformers": NS(__version__="test"),
            "PIL": NS(Image=NS(open=lambda _: nullcontext(image))),
            "dino_weights": NS(verify=lambda _: Path("verified-model")),
            "trellis2.modules": NS(image_feature_extractor=NS(DinoV3FeatureExtractor=Extractor)),
        }
        with patch.dict(sys.modules, modules), patch.object(sys, "path", list(sys.path)), \
                patch.object(d.subprocess, "check_output", return_value=d.SOURCE_COMMIT):
            d.preflight("work", "source", "reference.png", sizes=(512,))
        self.assertEqual(observed, ["cuda", 512, "cpu"])

    def test_preflight_rejects_unsupported_resolution_before_loading_models(self):
        for sizes in ((), (2048,)):
            with self.assertRaisesRegex(ValueError, "preflight sizes"):
                d.preflight("work", "source", "reference.png", sizes=sizes)

    def test_old_and_new_layer_layouts(self):
        layers = [object(), object()]
        config = NS(num_hidden_layers=2)
        self.assertIs(d.encoder_layers(NS(config=config, layer=layers)), layers)
        self.assertIs(d.encoder_layers(NS(config=config, model=NS(layer=layers))), layers)

    def test_bad_layout_fails_closed(self):
        config = NS(num_hidden_layers=2)
        for model in (NS(config=config), NS(config=config, layer=[object()])):
            with self.assertRaisesRegex(RuntimeError, "encoder layout"):
                d.encoder_layers(model)

    def test_rotary_names(self):
        rope = lambda x: x
        self.assertIs(d.rotary_embedding(NS(rope_embeddings=rope)), rope)
        self.assertIs(d.rotary_embedding(NS(rotary_emb=rope)), rope)
        with self.assertRaisesRegex(RuntimeError, "rotary embedding"):
            d.rotary_embedding(NS())

    def test_install_and_pre_affine_normalization(self):
        try:
            import torch
            import torch.nn.functional as F
        except ImportError:
            self.skipTest("requires torch for synthetic tensor test")
        class Extractor:
            pass
        class Embeddings:
            patch_embeddings = NS(weight=torch.zeros(1, dtype=torch.float32))
            def __call__(self, image, bool_masked_pos=None):
                assert bool_masked_pos is None
                return image
        d.install(NS(DinoV3FeatureExtractor=Extractor))
        x = torch.tensor([[[1., 2., 4.]]])
        def layer(hidden, position_embeddings):
            self.assertEqual(position_embeddings, "rope")
            return hidden * torch.tensor([1., 2., 3.])
        layers = [layer, layer]
        for attrs in ({"layer": layers, "rope_embeddings": lambda _: "rope"},
                      {"model": NS(layer=layers), "rotary_emb": lambda _: "rope"}):
            e = Extractor()
            e.model = NS(config=NS(num_hidden_layers=2), embeddings=Embeddings(), **attrs)
            expected = F.layer_norm(x * torch.tensor([1., 4., 9.]), (3,))
            torch.testing.assert_close(e.extract_features(x), expected)


if __name__ == "__main__":
    unittest.main()
