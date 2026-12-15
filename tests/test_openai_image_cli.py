"""Exercise the hosted-image CLI with real local PNG handling and a fake API."""
import base64
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "forge"))
import openai_images
import trellis_forge as forge


def png_response():
    output = io.BytesIO()
    image = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    image.paste((60, 120, 180, 255), (256, 256, 768, 768))
    image.save(output, format="PNG")
    return {"created": 1234567890,
            "data": [{"b64_json": base64.b64encode(output.getvalue()).decode("ascii")}],
            "usage": {"input_tokens": 10, "output_tokens": 20, "total_tokens": 30}}


class OpenAIImageCLITests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {
            "TRELLIS_MEMORY_PROFILE": "16gb", "OPENAI_MODEL": "gpt-6.3-astra",
            "OPENAI_IMAGE_MODEL": "gpt-image-2.6-flare",
        })
        environment.start()
        self.addCleanup(environment.stop)

    def test_image_request_requires_approval_before_adapter_call(self):
        with tempfile.TemporaryDirectory() as folder:
            args = forge.create_parser().parse_args([
                "--home", folder, "openai-image", "--prompt", "A blue teapot",
            ])
            with patch.object(openai_images, "generate_reference") as generate:
                with self.assertRaises(PermissionError):
                    forge.dispatch(args)
                generate.assert_not_called()

    def test_image_quality_is_independent_of_16gb_mesh_quality_and_needs_no_gpu(self):
        real_generate = openai_images.generate_reference
        for quality in ("low", "medium", "high"):
            with self.subTest(quality=quality), tempfile.TemporaryDirectory() as folder:
                transport = Mock(return_value=png_response())

                def generate(prompt, **kwargs):
                    return real_generate(prompt, transport=transport, **kwargs)

                args = forge.create_parser().parse_args([
                    "--home", folder, "--memory-profile", "16gb", "openai-image",
                    "--prompt", "A blue teapot", "--quality", quality, "--approve",
                ])
                with patch.object(openai_images, "generate_reference", side_effect=generate), \
                        patch.object(forge, "image_from_prompt", side_effect=AssertionError("Local FLUX called")), \
                        patch.object(forge, "gpu_report", side_effect=AssertionError("GPU accessed")):
                    result = forge.dispatch(args)
                transport.assert_called_once()
                self.assertEqual(transport.call_args.args[0]["quality"], quality)
                self.assertEqual(transport.call_args.args[0]["model"], "gpt-image-2.6-flare")
                image_path = Path(result["image"])
                self.assertEqual(image_path, Path(folder) / "assets" / "openai_reference.png")
                with Image.open(image_path) as image:
                    self.assertEqual(image.size, (1024, 1024))
                    self.assertEqual(image.getchannel("A").getextrema(), (0, 255))
                self.assertTrue(Path(result["receipt"]).is_file())
                self.assertEqual(args.memory_profile, "16gb")

    def test_output_outside_workspace_is_rejected_before_api_call(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "work"
            args = forge.create_parser().parse_args([
                "--home", str(root), "openai-image", "--prompt", "A teapot", "--approve",
                "--output", str(Path(folder) / "outside.png"),
            ])
            with patch.object(openai_images, "generate_reference") as generate:
                with self.assertRaisesRegex(ValueError, "outside workspace"):
                    forge.dispatch(args)
                generate.assert_not_called()

    def test_image_model_check_returns_clean_json_without_generation(self):
        with tempfile.TemporaryDirectory() as folder:
            result = {"provider": "openai", "requested_model": "gpt-image-2.6-flare",
                      "status": "model_metadata_accessible"}
            output = io.StringIO()
            arguments = ["forge", "--home", folder, "openai-image-check"]
            with patch.object(sys, "argv", arguments), \
                    patch.object(openai_images, "verify_model", return_value=result) as verify, \
                    patch.object(openai_images, "generate_reference") as generate, redirect_stdout(output):
                self.assertEqual(forge.main(), 0)
            self.assertEqual(json.loads(output.getvalue()), result)
            verify.assert_called_once_with()
            generate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
