"""Hosted reference images through the OpenAI Images API, without local models.

Each generation sends one paid request. Only a validated 1024x1024 PNG replaces
the destination; failures are surfaced without a retry or a model fallback.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import os
from pathlib import Path
import re
import tempfile
import time
import urllib.parse
import warnings

import openai_planner as api

DEFAULT_MODEL = "gpt-image-2.6-flare"
MAX_RESPONSE_BYTES = 32 * 1024 * 1024
MAX_IMAGE_BYTES = 16 * 1024 * 1024
MAX_PROMPT_CHARACTERS = 32000
QUALITIES = ("low", "medium", "high", "auto")
BACKGROUNDS = ("transparent", "opaque", "auto")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MODEL_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")


def _safe_model_id(value):
    if not isinstance(value, str) or not MODEL_IDENTIFIER.fullmatch(value):
        return None
    # Optional remote metadata never needs to contain a credential. Do not
    # retain one even if an unexpected response echoes it in a model field.
    for name in ("OPENAI_API_KEY", "HF_TOKEN"):
        secret = os.environ.get(name, "").strip()
        if secret and secret in value:
            return None
    return value


def model_name():
    model = os.environ.get("OPENAI_IMAGE_MODEL", DEFAULT_MODEL).strip()
    if _safe_model_id(model) is None:
        raise ValueError("OPENAI_IMAGE_MODEL must contain a valid API model identifier")
    return model


def verify_model():
    """Check model metadata access without generating or downloading an image."""
    requested = model_name()
    result = api._api_request("/models/" + urllib.parse.quote(requested, safe=""), timeout=30)
    actual = _safe_model_id(result.get("id"))
    if actual is None:
        raise RuntimeError("OpenAI image model metadata did not contain a valid identifier")
    return {"provider": "openai", "requested_model": requested, "model_id": actual,
            "status": "model_metadata_accessible",
            "note": "Metadata access checked; image generation still requires API quota."}


def _pillow():
    try:
        from PIL import Image
    except ImportError:
        raise RuntimeError("Install Pillow before requesting an OpenAI reference image") from None
    return Image


def _validated_png(reply, Image):
    if not isinstance(reply, dict):
        raise RuntimeError("OpenAI returned an invalid image response envelope")
    rows = reply.get("data")
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        raise RuntimeError("OpenAI must return exactly one reference image")
    encoded = rows[0].get("b64_json")
    if not isinstance(encoded, str) or not encoded:
        raise RuntimeError("OpenAI returned no base64 reference image")
    if len(encoded) > 4 * ((MAX_IMAGE_BYTES + 2) // 3):
        raise RuntimeError("OpenAI reference image exceeds the decoded size limit")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise RuntimeError("OpenAI returned invalid base64 image data") from None
    if len(raw) > MAX_IMAGE_BYTES:
        raise RuntimeError("OpenAI reference image exceeds the decoded size limit")
    if not raw.startswith(PNG_SIGNATURE):
        raise RuntimeError("OpenAI reference image must be PNG")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as picture:
                if picture.format != "PNG" or picture.size != (1024, 1024):
                    raise RuntimeError("OpenAI reference image must be a 1024x1024 PNG")
                if getattr(picture, "n_frames", 1) != 1:
                    raise RuntimeError("OpenAI reference image must be a single static PNG")
                picture.verify()
            # verify() checks the container; decode the pixels as a separate
            # step so a malformed raster cannot be recorded as a valid image.
            with Image.open(io.BytesIO(raw)) as picture:
                picture.load()
                mode = picture.mode
                alpha = picture.convert("RGBA").getchannel("A").getextrema()
    except RuntimeError:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError,
            Image.DecompressionBombWarning):
        raise RuntimeError("OpenAI returned an invalid or truncated PNG image") from None
    if alpha[1] == 0:
        raise RuntimeError("OpenAI returned a fully transparent PNG with no visible reference")
    return raw, {"width": 1024, "height": 1024, "image_mode": mode,
                 "has_transparency": alpha[0] < 255, "alpha_extrema": list(alpha)}


def _token_usage(reply):
    usage = reply.get("usage")
    if not isinstance(usage, dict):
        return {}
    def counts(value, keys):
        if not isinstance(value, dict):
            return {}
        return {key: value[key] for key in keys
                if type(value.get(key)) is int and 0 <= value[key] <= 2**63 - 1}
    clean = counts(usage, ("input_tokens", "output_tokens", "total_tokens"))
    for key in ("input_tokens_details", "output_tokens_details"):
        detail = counts(usage.get(key), ("text_tokens", "image_tokens"))
        if detail:
            clean[key] = detail
    return clean


def _stage_bytes(destination, raw):
    fd, name = tempfile.mkstemp(dir=destination.parent, prefix=".openai-image-")
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return temporary


def generate_reference(prompt, *, output: Path, quality="medium",
                       background="transparent", transport=None):
    """Generate one hosted PNG; retain existing outputs on API/validation failure."""
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > MAX_PROMPT_CHARACTERS:
        raise ValueError("Image prompt must contain between 1 and 32000 characters")
    if quality not in QUALITIES or background not in BACKGROUNDS:
        raise ValueError("Unsupported image quality or background setting")
    requested = model_name()
    output = Path(output)
    if output.suffix.lower() != ".png":
        raise ValueError("OpenAI reference output must have a .png extension")
    receipt = output.with_suffix(".image-generation.json")
    for path in (output, receipt):
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError("Image output and receipt must be ordinary files")
    Image = _pillow()  # Missing local validation support must fail before billing.
    output.parent.mkdir(parents=True, exist_ok=True)
    payload = {"model": requested, "prompt": prompt, "n": 1, "size": "1024x1024",
               "quality": quality, "background": background, "output_format": "png"}
    started = time.monotonic()
    reply = (transport(payload) if transport is not None else api._api_request(
        "/images/generations", payload, timeout=300, max_response_bytes=MAX_RESPONSE_BYTES))
    raw, properties = _validated_png(reply, Image)
    record = {"format": "trellis-openai-image-v1", "status": "generated_by_openai_images",
              "provider": "openai", "requested_model": requested,
              "settings": {key: payload[key] for key in ("n", "size", "quality", "background", "output_format")},
              **properties, "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
              "result_sha256": hashlib.sha256(raw).hexdigest(), "result_bytes": len(raw),
              "usage": _token_usage(reply), "elapsed_seconds": round(time.monotonic() - started, 2),
              "provenance": "Hosted OpenAI image generation; no local image model or GPU inference"}
    actual = _safe_model_id(reply.get("model"))
    if actual is not None:
        record["response_model"] = actual
    if type(reply.get("created")) is int and 0 <= reply["created"] <= 2**63 - 1:
        record["api_created"] = reply["created"]
    receipt_bytes = (json.dumps(record, indent=2, allow_nan=False) + "\n").encode("utf-8")
    staged = []
    try:
        staged.append(_stage_bytes(output, raw))
        staged.append(_stage_bytes(receipt, receipt_bytes))
        os.replace(staged[0], output)
        os.replace(staged[1], receipt)
    finally:
        for path in staged:
            path.unlink(missing_ok=True)
    return {"image": str(output), "receipt": str(receipt), "provider": "openai",
            "requested_model": requested, "status": record["status"],
            "result_sha256": record["result_sha256"], "has_transparency": record["has_transparency"]}
