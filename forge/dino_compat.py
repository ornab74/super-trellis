"""Adapt the pinned TRELLIS.2 DINOv3 feature extractor across Transformers APIs."""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys

SOURCE_COMMIT = "75fbf0183001ed9876c8dbb35de6b68552ee08bd"


def encoder_layers(model):
    """Transformers 4.x exposes layer; newer 5.x nests it under model."""
    layers = getattr(model, "layer", None)
    if layers is None:
        layers = getattr(getattr(model, "model", None), "layer", None)
    if layers is None or len(layers) != model.config.num_hidden_layers:
        raise RuntimeError("Unsupported DINOv3 encoder layout or unexpected layer count")
    return layers


def rotary_embedding(model):
    rope = getattr(model, "rope_embeddings", None)
    if rope is None:
        rope = getattr(model, "rotary_emb", None)
    if not callable(rope):
        raise RuntimeError("Unsupported DINOv3 rotary embedding API")
    return rope


def extract_features(self, image):
    import torch.nn.functional as F
    model = self.model
    layers = encoder_layers(model)
    rope = rotary_embedding(model)
    image = image.to(model.embeddings.patch_embeddings.weight.dtype)
    hidden_states = model.embeddings(image, bool_masked_pos=None)
    position_embeddings = rope(image)
    for layer in layers:
        hidden_states = layer(hidden_states, position_embeddings=position_embeddings)
    # Preserve TRELLIS's pre-affine final normalization. Do not replace this
    # with Transformers' last_hidden_state, which applies learned model.norm.
    return F.layer_norm(hidden_states, hidden_states.shape[-1:])


def install(module):
    """Replace only the method in this process; keep pinned source on disk intact."""
    module.DinoV3FeatureExtractor.extract_features = extract_features


def preflight(home, source, image, sizes=(512, 1024)):
    sizes = tuple(sizes)
    if not sizes or any(size not in (512, 1024) for size in sizes):
        raise ValueError("DINOv3 preflight sizes must be 512 or 1024")
    import torch
    import transformers
    from PIL import Image
    import dino_weights

    source = Path(source).resolve()
    commit = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    if commit != SOURCE_COMMIT:
        raise RuntimeError("Unexpected TRELLIS source commit")
    sys.path.insert(0, str(source))
    from trellis2.modules import image_feature_extractor
    if not torch.cuda.is_available():
        raise RuntimeError("DINOv3 GPU preflight requires CUDA")
    dino = dino_weights.verify(Path(home) / "models/dinov3-vitl16-pinned")
    install(image_feature_extractor)
    print(f"[DINOv3] Testing Transformers {transformers.__version__} feature extraction on CUDA", flush=True)
    extractor = image_feature_extractor.DinoV3FeatureExtractor(str(dino))
    extractor.cuda()
    with Image.open(image) as opened:
        reference = opened.convert("RGB")
    config = extractor.model.config
    with torch.no_grad():
        for size in sizes:
            extractor.image_size = size
            features = extractor([reference])
            expected = (1, (size // config.patch_size) ** 2 + 1 + config.num_register_tokens, config.hidden_size)
            if tuple(features.shape) != expected or not features.is_cuda or not torch.isfinite(features).all().item():
                raise RuntimeError(f"DINOv3 invalid features at {size}: {tuple(features.shape)}; expected {expected}")
            print(f"[DINOv3] CUDA feature extraction OK: {size}px, {tuple(features.shape)}", flush=True)
            del features
    extractor.cpu()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--sizes", type=int, nargs="+", choices=(512, 1024), default=(512, 1024),
                        help="Conditioning sizes to validate; use 512 for the 16gb memory profile")
    args = parser.parse_args()
    preflight(args.home, args.source, args.image, args.sizes)
