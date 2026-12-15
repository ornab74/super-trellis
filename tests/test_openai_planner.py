"""Offline OpenAI contract tests; no API requests, credentials or GPU needed."""
from contextlib import redirect_stdout
import copy
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import urllib.error

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "forge"))
import openai_planner as hosted
import trellis_forge as forge


ASSET = {"name": "Ceramic teapot", "reference_prompt": "A small blue ceramic teapot, isolated three-quarter studio view on white.",
         "description": "One simple, rounded object", "limitations": ["512 geometry may lose fine surface details"]}


def response(value=ASSET):
    return {"id": "resp_offline_fixture", "model": "gpt-6.3-astra", "status": "completed",
            "output": [{"type": "reasoning", "summary": [{"text": "not a final plan"}]},
                       {"type": "message", "role": "assistant", "status": "completed", "phase": "final_answer",
                        "content": [{"type": "output_text", "text": json.dumps(value)}]}],
            "usage": {"input_tokens": 100, "output_tokens": 200, "total_tokens": 300}}


def only_schema_keys(value, schema):
    if schema["type"] == "object":
        return {key: only_schema_keys(value[key], child) for key, child in schema["properties"].items()}
    if schema["type"] == "array":
        return [only_schema_keys(item, schema["items"]) for item in value]
    return value


class OpenAIPlannerTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {"TRELLIS_MEMORY_PROFILE": "16gb", "OPENAI_MODEL": "gpt-6.3-astra"})
        environment.start()
        self.addCleanup(environment.stop)

    def test_responses_payload_uses_requested_model_strict_schema_and_bounded_budget(self):
        transport = Mock(return_value=response())
        result = hosted.asset_brief("Make a small teapot", transport=transport)
        self.assertEqual(result, ASSET)
        transport.assert_called_once()
        payload = transport.call_args.args[0]
        self.assertEqual(payload["model"], "gpt-6.3-astra")
        self.assertFalse(payload["store"])
        self.assertEqual(payload["max_output_tokens"], 4096)
        self.assertEqual(payload["reasoning"], {"effort": "low"})
        self.assertEqual(payload["text"]["format"]["schema"], hosted.ASSET_SCHEMA)
        self.assertTrue(payload["text"]["format"]["strict"])
        for unsupported in ("temperature", "top_k", "chat_template_kwargs", "tools"):
            self.assertNotIn(unsupported, payload)

    def test_receipt_contains_usage_and_no_credentials_or_reasoning(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"OPENAI_API_KEY": "offline-secret-must-not-appear"}):
            audit = Path(folder) / "asset.audit.json"
            hosted.asset_brief("A teapot", audit_path=audit, transport=lambda _: response())
            text = audit.read_text()
            data = json.loads(text)["attempts"][0]
            self.assertEqual(data["usage"]["total_tokens"], 300)
            self.assertEqual(data["proposal"], ASSET)
            self.assertNotIn("offline-secret-must-not-appear", text)
            self.assertNotIn("not a final plan", text)

    def test_incomplete_refusal_and_missing_final_output_fail_without_retry(self):
        invalid = []
        truncated = response(); truncated["status"] = "incomplete"; invalid.append(truncated)
        refusal = response(); refusal["output"][1]["content"] = [{"type": "refusal", "refusal": "declined"}]; invalid.append(refusal)
        commentary = response(); commentary["output"][1]["phase"] = "commentary"; invalid.append(commentary)
        for reply in invalid:
            transport = Mock(return_value=reply)
            with self.subTest(reply=reply), self.assertRaises(RuntimeError):
                hosted.asset_brief("A teapot", transport=transport)
            transport.assert_called_once()

    def test_local_schema_and_semantics_remain_enforced(self):
        for proposal in ({**ASSET, "extra": True}, {**ASSET, "reference_prompt": "short"}):
            with self.subTest(proposal=proposal), self.assertRaises(ValueError):
                hosted.asset_brief("A teapot", transport=lambda _: response(proposal))
        with self.assertRaisesRegex(ValueError, "semantic failure"):
            hosted.request_json("policy", "input", hosted.ASSET_SCHEMA, stage="test",
                semantic=Mock(side_effect=ValueError("semantic failure")), transport=lambda _: response())

    def test_duplicate_json_keys_are_not_accepted(self):
        reply = response()
        reply["output"][1]["content"][0]["text"] = '{"name":"a","name":"b"}'
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            hosted.asset_brief("A teapot", transport=lambda _: reply)

    def test_malformed_response_envelopes_fail_with_controlled_errors(self):
        replies = [None, {"status": "completed", "output": None}]
        for content in (None, [None], ["unexpected text"]):
            reply = response(); reply["output"][1]["content"] = content
            replies.append(reply)
        for reply in replies:
            with self.subTest(reply=reply), self.assertRaises(RuntimeError):
                hosted.asset_brief("A teapot", transport=lambda _: reply)

    def test_http_error_never_echoes_key_and_is_not_retried(self):
        error = urllib.error.HTTPError(hosted.API_ROOT + "/responses", 401,
                                      "invalid offline-private-key", {}, io.BytesIO(b"offline-private-key"))
        opener = Mock(); opener.open.side_effect = error
        with patch.dict(os.environ, {"OPENAI_API_KEY": "offline-private-key"}), \
                patch.object(hosted.urllib.request, "build_opener", return_value=opener):
            with self.assertRaises(RuntimeError) as caught:
                hosted._api_request("/responses", {"model": hosted.DEFAULT_MODEL})
        self.assertNotIn("offline-private-key", str(caught.exception))
        self.assertIn("401", str(caught.exception))
        opener.open.assert_called_once()
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.openai.com/v1/responses")

    def test_model_preflight_is_metadata_only_and_missing_key_fails_early(self):
        with patch.object(hosted, "_api_request", return_value={"id": hosted.DEFAULT_MODEL}) as request:
            result = hosted.verify_model()
        request.assert_called_once_with("/models/gpt-6.3-astra", timeout=30)
        self.assertEqual(result["status"], "model_metadata_accessible")
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}), \
                patch.object(hosted.urllib.request, "build_opener") as opener:
            with self.assertRaisesRegex(RuntimeError, "OPENAI_API_KEY"):
                hosted._api_request("/models/gpt-6.3-astra")
            opener.assert_not_called()

    def test_asset_cli_saves_brief_and_requires_approved_api_call(self):
        with tempfile.TemporaryDirectory() as folder:
            base = ["--home", folder, "--memory-profile", "16gb", "openai-asset-brief", "--prompt", "A teapot"]
            with patch.object(hosted, "asset_brief", return_value=ASSET) as brief:
                with self.assertRaises(PermissionError):
                    forge.dispatch(forge.create_parser().parse_args(base))
                brief.assert_not_called()
                result = forge.dispatch(forge.create_parser().parse_args(base + ["--approve"]))
                self.assertEqual(result, ASSET)
                self.assertEqual(json.loads((Path(folder) / "assets/openai-asset-brief.json").read_text()), ASSET)

    def test_openai_world_on_16gb_uses_hosted_plan_and_blueprint_only(self):
        raw_plan = only_schema_keys(forge.fallback_plan("A courtyard exploration game"), hosted.contracts.PLAN_SCHEMA)
        clean_plan = forge.validate_plan(raw_plan, "A courtyard exploration game")
        blueprint = only_schema_keys(forge.validate_blueprint(
                                    forge.default_blueprint("A courtyard exploration game", clean_plan),
                                    "A courtyard exploration game", clean_plan),
                                    hosted.contracts.blueprint_schema(forge.IMPLEMENTED_CAPS, forge.CONTROLLERS))
        blueprint["objectives"] = [
            {"action": "reach", "target": "", "description": "Travel through the courtyard"},
            {"action": "reach", "target": "", "description": "Continue to the second distance milestone"},
        ]
        # Fixture validates locally before the fake transport is used.
        hosted.contracts.check_schema(blueprint, hosted.contracts.blueprint_schema(forge.IMPLEMENTED_CAPS, forge.CONTROLLERS))
        hosted.contracts.blueprint_semantics(blueprint)
        calls = []

        def api(path, payload=None, **kwargs):
            self.assertEqual(path, "/responses")
            calls.append(payload)
            return response(raw_plan if len(calls) == 1 else blueprint)

        with tempfile.TemporaryDirectory() as folder, patch.object(hosted, "_api_request", side_effect=api), \
                patch.object(forge, "muse_serve", side_effect=AssertionError("Must not start Muse")), \
                patch.object(forge, "muse_plan", side_effect=AssertionError("Must not call Muse")):
            args = forge.create_parser().parse_args(["--home", folder, "--memory-profile", "16gb", "one-shot",
                "--prompt", "A courtyard exploration game", "--planner", "openai", "--quality", "ultra", "--approve"])
            result = forge.dispatch(args)
            self.assertEqual(result["planner"], "openai")
            self.assertEqual(result["quality_preset"], "draft")
            world = json.loads((Path(result["world"]) / "world.json").read_text())
            self.assertEqual(world["planner"], "openai")
            self.assertEqual(world["blueprint"]["source"], "openai_responses:gpt-6.3-astra")
            self.assertEqual(len(calls), 2)
            self.assertTrue((Path(result["world"]) / "openai_blueprint_audit.json").exists())


if __name__ == "__main__":
    unittest.main()
