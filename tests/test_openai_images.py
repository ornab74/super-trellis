"""Offline hosted-image tests: real PNG decoding, fake HTTP, no model loads."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import urllib.error

from PIL import Image

FORGE_DIR = Path(__file__).resolve().parents[1] / "forge"
sys.path.insert(0, str(FORGE_DIR))
import openai_images as hosted
import openai_planner as api


def image_bytes(*, mode="RGBA", size=(1024, 1024), image_format="PNG"):
    picture = Image.new(mode, size, (30, 70, 110, 255) if mode == "RGBA" else (30, 70, 110))
    if mode == "RGBA":
        picture.putpixel((0, 0), (0, 0, 0, 0))
    buffer = io.BytesIO()
    picture.save(buffer, format=image_format)
    return buffer.getvalue()


def response(raw=None):
    raw = image_bytes() if raw is None else raw
    return {"created": 1800000000, "model": "gpt-image-2.6-flare",
            "data": [{"b64_json": base64.b64encode(raw).decode("ascii")}],
            "usage": {"input_tokens": 15, "output_tokens": 20, "total_tokens": 35,
                      "input_tokens_details": {"text_tokens": 15, "image_tokens": 0}}}


class OpenAIImageTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {"OPENAI_IMAGE_MODEL": hosted.DEFAULT_MODEL,
                                               "OPENAI_MODEL": "gpt-6.3-astra"})
        environment.start()
        self.addCleanup(environment.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.output = Path(folder.name) / "reference.png"
        self.receipt = self.output.with_suffix(".image-generation.json")

    def preserve_existing(self, transport):
        self.output.write_bytes(b"old image bytes")
        self.receipt.write_bytes(b"old receipt bytes")
        with self.assertRaises(RuntimeError):
            hosted.generate_reference("An isolated teapot", output=self.output, transport=transport)
        self.assertEqual(self.output.read_bytes(), b"old image bytes")
        self.assertEqual(self.receipt.read_bytes(), b"old receipt bytes")
        self.assertFalse(list(self.output.parent.glob(".openai-image-*")))
        transport.assert_called_once()

    def test_one_paid_request_uses_image_api_settings_and_preserves_png_alpha(self):
        original = image_bytes()
        transport = Mock(return_value=response(original))
        result = hosted.generate_reference("An isolated teapot", output=self.output, transport=transport)
        transport.assert_called_once_with({"model": hosted.DEFAULT_MODEL, "prompt": "An isolated teapot",
            "n": 1, "size": "1024x1024", "quality": "medium", "background": "transparent", "output_format": "png"})
        for unsupported in ("seed", "store", "response_format", "style", "output_compression"):
            self.assertNotIn(unsupported, transport.call_args.args[0])
        self.assertEqual(self.output.read_bytes(), original)
        with Image.open(self.output) as picture:
            self.assertEqual(picture.mode, "RGBA")
            self.assertEqual(picture.getchannel("A").getextrema(), (0, 255))
        receipt = json.loads(self.receipt.read_text())
        self.assertEqual(receipt["result_sha256"], hashlib.sha256(original).hexdigest())
        self.assertEqual(receipt["prompt_sha256"], hashlib.sha256(b"An isolated teapot").hexdigest())
        self.assertEqual(receipt["usage"]["total_tokens"], 35)
        self.assertEqual(receipt["alpha_extrema"], [0, 255])
        self.assertTrue(result["has_transparency"])
        self.assertEqual(result["image"], str(self.output))
        self.assertEqual(result["receipt"], str(self.receipt))
        self.assertFalse(list(self.output.parent.glob(".openai-image-*")))

    def test_opaque_return_is_not_misrepresented_as_transparent(self):
        original = image_bytes(mode="RGB")
        reply = response(original)
        reply.pop("model")
        reply.pop("usage")
        result = hosted.generate_reference("A teapot", output=self.output, transport=lambda _: reply)
        receipt = json.loads(self.receipt.read_text())
        self.assertFalse(result["has_transparency"])
        self.assertEqual(receipt["alpha_extrema"], [255, 255])
        self.assertEqual(receipt["settings"]["background"], "transparent")
        self.assertEqual(receipt["usage"], {})
        self.assertNotIn("response_model", receipt)
        self.assertEqual(self.output.read_bytes(), original)

    def test_metadata_and_usage_are_bounded_and_do_not_copy_secrets_or_base64(self):
        secret = "offline-private-key"
        reply = response()
        reply.update(model=secret, id=secret, created=True, extra=secret,
                     usage={"input_tokens": secret, "output_tokens": True, "total_tokens": -1,
                            "input_tokens_details": {"text_tokens": 5, "image_tokens": secret, "key": secret},
                            "output_tokens_details": {"image_tokens": 2**80, "text_tokens": 2}})
        reply["data"][0]["revised_prompt"] = secret
        with patch.dict(os.environ, {"OPENAI_API_KEY": secret}):
            hosted.generate_reference("A teapot", output=self.output, transport=lambda _: reply)
        raw = self.receipt.read_text()
        record = json.loads(raw)
        self.assertNotIn(secret, raw)
        self.assertNotIn("b64_json", raw)
        self.assertNotIn(reply["data"][0]["b64_json"], raw)
        self.assertNotIn("api_created", record)
        self.assertNotIn("response_model", record)
        self.assertEqual(record["usage"], {"input_tokens_details": {"text_tokens": 5},
                                            "output_tokens_details": {"text_tokens": 2}})
        self.assertLess(len(raw), 4096)

    def test_image_model_environment_is_independent_from_text_model(self):
        with patch.dict(os.environ, {"OPENAI_IMAGE_MODEL": "gpt-image-custom", "OPENAI_MODEL": "text-model"}):
            transport = Mock(return_value=response())
            result = hosted.generate_reference("A teapot", output=self.output, transport=transport)
            self.assertEqual(transport.call_args.args[0]["model"], "gpt-image-custom")
            self.assertEqual(result["requested_model"], "gpt-image-custom")
        with patch.dict(os.environ, {"OPENAI_IMAGE_MODEL": "invalid/model"}):
            with self.assertRaisesRegex(ValueError, "OPENAI_IMAGE_MODEL"):
                hosted.model_name()

    def test_model_access_check_is_metadata_only(self):
        with patch.object(api, "_api_request", return_value={"id": hosted.DEFAULT_MODEL}) as request:
            record = hosted.verify_model()
        request.assert_called_once_with("/models/" + hosted.DEFAULT_MODEL, timeout=30)
        self.assertEqual(record["status"], "model_metadata_accessible")
        for value in (None, [], "", "invalid/model"):
            with self.subTest(value=value), patch.object(api, "_api_request", return_value={"id": value}):
                with self.assertRaises(RuntimeError):
                    hosted.verify_model()

    def test_bad_envelopes_base64_and_image_count_keep_existing_outputs(self):
        replies = [None, [], {}, {"data": None}, {"data": []}, {"data": [None]},
                   {"data": [{}, {}]}, {"data": [{"url": "https://example.com/image.png"}]},
                   {"data": [{"b64_json": 7}]}, {"data": [{"b64_json": ""}]},
                   {"data": [{"b64_json": "%%%"}]}, {"data": [{"b64_json": "é"}]},
                   {"data": [{"b64_json": "YWJj\n"}]}]
        for reply in replies:
            with self.subTest(reply=reply):
                self.preserve_existing(Mock(return_value=reply))

    def test_wrong_format_dimensions_and_truncated_images_keep_existing_outputs(self):
        bad_images = [image_bytes(mode="RGB", image_format="JPEG"),
                      image_bytes(size=(512, 512)), image_bytes()[:100],
                      hosted.PNG_SIGNATURE + b"not a PNG container"]
        for raw in bad_images:
            with self.subTest(size=len(raw)):
                self.preserve_existing(Mock(return_value=response(raw)))

    def test_animated_png_is_rejected(self):
        pictures = [Image.new("RGBA", (1024, 1024), color) for color in ("red", "blue")]
        buffer = io.BytesIO()
        pictures[0].save(buffer, format="PNG", save_all=True, append_images=pictures[1:], duration=100)
        self.preserve_existing(Mock(return_value=response(buffer.getvalue())))

    def test_fully_transparent_png_fails_without_replacing_existing_outputs(self):
        buffer = io.BytesIO()
        Image.new("RGBA", (1024, 1024), (0, 0, 0, 0)).save(buffer, format="PNG")
        self.preserve_existing(Mock(return_value=response(buffer.getvalue())))

    def test_encoded_and_decoded_limits_are_checked_before_image_loading(self):
        with patch.object(hosted, "MAX_IMAGE_BYTES", 17), patch.object(hosted.base64, "b64decode") as decode:
            self.preserve_existing(Mock(return_value={"data": [{"b64_json": "A" * 28}]}))
            decode.assert_not_called()
        # Eighteen bytes encode into the same 24 base64 characters as the
        # seventeen-byte bound; decoded length therefore needs its own check.
        with patch.object(hosted, "MAX_IMAGE_BYTES", 17):
            self.preserve_existing(Mock(return_value=response(hosted.PNG_SIGNATURE + b"x" * 10)))

    def test_http_failure_never_retries_or_replaces_existing_outputs(self):
        secret = "offline-private-key"
        error = urllib.error.HTTPError(api.API_ROOT + "/images/generations", 429,
                                      secret, {}, io.BytesIO(secret.encode()))
        opener = Mock()
        opener.open.side_effect = error
        self.output.write_bytes(b"existing image")
        self.receipt.write_bytes(b"existing receipt")
        with patch.dict(os.environ, {"OPENAI_API_KEY": secret}), \
                patch.object(api.urllib.request, "build_opener", return_value=opener):
            with self.assertRaises(RuntimeError) as caught:
                hosted.generate_reference("A teapot", output=self.output)
        opener.open.assert_called_once()
        self.assertNotIn(secret, str(caught.exception))
        self.assertIn("429", str(caught.exception))
        self.assertEqual(self.output.read_bytes(), b"existing image")
        self.assertEqual(self.receipt.read_bytes(), b"existing receipt")

    def test_real_transport_selects_images_endpoint_and_larger_response_cap(self):
        with patch.object(api, "_api_request", return_value=response()) as request:
            hosted.generate_reference("A teapot", output=self.output, quality="high", background="opaque")
        request.assert_called_once()
        self.assertEqual(request.call_args.args[0], "/images/generations")
        self.assertEqual(request.call_args.args[1]["quality"], "high")
        self.assertEqual(request.call_args.kwargs["max_response_bytes"], 32 * 1024**2)

    def test_local_validation_errors_fail_before_any_paid_request(self):
        for prompt, options in [("", {}), ("x" * 32001, {}), ("teapot", {"quality": "unknown"}),
                                ("teapot", {"background": "unknown"})]:
            transport = Mock()
            with self.subTest(options=options), self.assertRaises(ValueError):
                hosted.generate_reference(prompt, output=self.output, transport=transport, **options)
            transport.assert_not_called()
        transport = Mock()
        with self.assertRaises(ValueError):
            hosted.generate_reference("A teapot", output=self.output.with_suffix(".jpeg"), transport=transport)
        with patch.object(hosted, "_pillow", side_effect=RuntimeError("Pillow missing")):
            with self.assertRaisesRegex(RuntimeError, "Pillow"):
                hosted.generate_reference("A teapot", output=self.output, transport=transport)
        transport.assert_not_called()

    def test_generation_imports_no_local_inference_frameworks(self):
        program = '''
import base64,io,json,pathlib,sys,tempfile
sys.path.insert(0,sys.argv[1])
from PIL import Image
import openai_images
out=io.BytesIO();Image.new('RGBA',(1024,1024),(1,2,3,255)).save(out,format='PNG')
reply={'data':[{'b64_json':base64.b64encode(out.getvalue()).decode('ascii')}]}
with tempfile.TemporaryDirectory() as folder:
    openai_images.generate_reference('A teapot',output=pathlib.Path(folder)/'ref.png',transport=lambda _:reply)
assert all(name not in sys.modules for name in ('torch','diffusers','transformers','accelerate'))
'''
        result = subprocess.run([sys.executable, "-c", program, str(FORGE_DIR)],
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")


class SharedHTTPBoundsTests(unittest.TestCase):
    def test_model_access_hints_are_actionable_without_echoing_remote_errors(self):
        for status, hint in ((403, "organization verification"), (404, "OPENAI_IMAGE_MODEL")):
            error = urllib.error.HTTPError(api.API_ROOT + "/images/generations", status,
                                          "offline-secret", {}, io.BytesIO(b"offline-secret"))
            opener = Mock()
            opener.open.side_effect = error
            with self.subTest(status=status), patch.dict(os.environ, {"OPENAI_API_KEY": "offline-secret"}), \
                    patch.object(api.urllib.request, "build_opener", return_value=opener):
                with self.assertRaises(RuntimeError) as caught:
                    api._api_request("/images/generations", {})
            self.assertIn(hint, str(caught.exception))
            self.assertNotIn("offline-secret", str(caught.exception))
            opener.open.assert_called_once()

    def test_planner_retains_small_default_and_image_can_request_a_larger_bound(self):
        body = json.dumps({"value": "x" * (2 * 1024**2)}).encode()
        opener = Mock()
        opener.open.side_effect = lambda *args, **kwargs: io.BytesIO(body)
        with patch.dict(os.environ, {"OPENAI_API_KEY": "offline-key"}), \
                patch.object(api.urllib.request, "build_opener", return_value=opener):
            with self.assertRaisesRegex(RuntimeError, "size limit"):
                api._api_request("/responses", {})
            self.assertEqual(api._api_request("/images/generations", {}, max_response_bytes=32 * 1024**2),
                             {"value": "x" * (2 * 1024**2)})
        self.assertEqual(opener.open.call_count, 2)

    def test_response_limit_cannot_be_disabled_or_increased_without_bound(self):
        with patch.object(api.urllib.request, "build_opener") as opener:
            for limit in (None, False, 0, -1, 1.5, 32 * 1024**2 + 1):
                with self.subTest(limit=limit), self.assertRaises(ValueError):
                    api._api_request("/images/generations", {}, max_response_bytes=limit)
            opener.assert_not_called()


if __name__ == "__main__":
    unittest.main()
