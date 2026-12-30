"""Hosted GPT-6.3 Astra planning through the OpenAI Responses API.

Only validated JSON plans are returned. No local LLM, SDK, or CUDA allocation is
required. Credentials stay in the environment and are never written to receipts.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import muse_engine as contracts  # Schemas/validators only; no Muse process starts.

DEFAULT_MODEL = "gpt-6.3-astra"
API_ROOT = "https://api.openai.com/v1"
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_API_RESPONSE_BYTES = 32 * 1024 * 1024


def model_name():
    model = os.environ.get("OPENAI_MODEL", DEFAULT_MODEL).strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", model):
        raise ValueError("OPENAI_MODEL must contain a valid API model identifier")
    return model


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _api_request(path, payload=None, *, timeout=300, max_response_bytes=MAX_RESPONSE_BYTES):
    if type(max_response_bytes) is not int or not 1 <= max_response_bytes <= MAX_API_RESPONSE_BYTES:
        raise ValueError("OpenAI response limit must be between 1 byte and 32 MiB")
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key or any(char.isspace() for char in key):
        raise RuntimeError("Set OPENAI_API_KEY in Colab Secrets or the process environment before OpenAI requests")
    body = None if payload is None else json.dumps(payload, allow_nan=False).encode("utf-8")
    request = urllib.request.Request(
        API_ROOT + path, data=body,
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        method="GET" if payload is None else "POST",
    )
    try:
        with urllib.request.build_opener(_NoRedirect()).open(request, timeout=timeout) as response:
            raw = response.read(max_response_bytes + 1)
    except urllib.error.HTTPError as exc:
        # Error bodies can echo an invalid key. Never include them in logs.
        hints = {401: "Check the OPENAI_API_KEY secret",
                 403: "Check this API project's model permissions and organization verification",
                 404: "Check OPENAI_MODEL or OPENAI_IMAGE_MODEL and this project's access to the selected model",
                 429: "Check API quota/rate limits and billing before retrying"}
        raise RuntimeError("OpenAI API HTTP " + str(exc.code) + ". " + hints.get(exc.code,
                           "Check API availability and the request settings") + ". No automatic retry was sent.") from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise RuntimeError("OpenAI connection failed or timed out. No automatic retry was sent; check the API dashboard before retrying.") from None
    if len(raw) > max_response_bytes:
        raise RuntimeError("OpenAI response exceeded the configured size limit")
    try:
        result = contracts.strict_plan_json(raw.decode("utf-8"))
    except (ValueError, UnicodeError):
        raise RuntimeError("OpenAI returned an invalid JSON response") from None
    if not isinstance(result, dict):
        raise RuntimeError("OpenAI response must be an object")
    return result


def verify_model():
    """Read model access before installing or downloading GPU components."""
    requested = model_name()
    result = _api_request("/models/" + urllib.parse.quote(requested, safe=""), timeout=30)
    if not isinstance(result.get("id"), str):
        raise RuntimeError("OpenAI model metadata did not contain an identifier")
    return {"provider": "openai", "requested_model": requested, "model_id": result["id"],
            "status": "model_metadata_accessible",
            "note": "Metadata access checked; generation still requires sufficient API quota."}


def _output_json(reply):
    if not isinstance(reply, dict):
        raise RuntimeError("OpenAI returned an invalid response envelope")
    if reply.get("status") != "completed":
        raise RuntimeError("OpenAI planning did not complete; no partial plan was accepted")
    output = reply.get("output")
    if not isinstance(output, list):
        raise RuntimeError("OpenAI returned an invalid output collection")
    parts = []
    for item in output:
        if not isinstance(item, dict) or item.get("type") != "message":
            continue
        if item.get("role") != "assistant" or item.get("phase") not in (None, "final_answer"):
            continue
        if item.get("status", "completed") != "completed":
            raise RuntimeError("OpenAI returned an incomplete final message")
        contents = item.get("content")
        if not isinstance(contents, list):
            raise RuntimeError("OpenAI returned invalid message content")
        for content in contents:
            if not isinstance(content, dict):
                raise RuntimeError("OpenAI returned invalid message content")
            if content.get("type") == "refusal":
                raise RuntimeError("OpenAI declined this planning request; no plan was accepted")
            if content.get("type") == "output_text" and isinstance(content.get("text"), str):
                parts.append(content["text"])
    if not parts:
        raise RuntimeError("OpenAI returned no final JSON plan")
    return contracts.strict_plan_json("".join(parts))


def request_json(policy, user, schema, *, stage, budget=8192, timeout=300,
                 semantic=None, audit_path=None, transport=None):
    """One bounded Responses call per stage; fail explicitly on invalid output."""
    if not isinstance(user, str) or not user.strip() or len(user.encode("utf-8")) > 128 * 1024:
        raise ValueError("OpenAI planning input is empty or exceeds 128 KiB")
    if type(budget) is not int or not 1024 <= budget <= 16384:
        raise ValueError("OpenAI completion budget must be between 1024 and 16384 tokens")
    if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,63}", stage):
        raise ValueError("Invalid planning stage name")
    requested_model = model_name()
    payload = {
        "model": requested_model, "instructions": policy, "input": user,
        "max_output_tokens": budget, "reasoning": {"effort": "low"}, "store": False,
        "text": {"format": {"type": "json_schema", "name": stage, "schema": schema, "strict": True}},
    }
    start = time.monotonic()
    reply = transport(payload) if transport is not None else _api_request("/responses", payload, timeout=timeout)
    proposal = _output_json(reply)
    contracts.check_schema(proposal, schema)
    if semantic is not None:
        semantic(proposal)
    if audit_path is not None:
        usage = reply.get("usage") if isinstance(reply.get("usage"), dict) else {}
        token_counts = {key: usage[key] for key in ("input_tokens", "output_tokens", "total_tokens")
                        if type(usage.get(key)) is int and usage[key] >= 0}
        record = {"provider": "openai", "requested_model": requested_model,
                  "response_model": reply.get("model"), "response_id": reply.get("id"),
                  "status": "validated", "store": False, "max_output_tokens": budget,
                  "reasoning_effort": "low", "usage": token_counts,
                  "input_sha256": hashlib.sha256(user.encode("utf-8")).hexdigest(),
                  "elapsed_seconds": round(time.monotonic() - start, 2), "proposal": proposal}
        contracts.write_planning_audit(Path(audit_path), stage, [record])
    return proposal


ASSET_SCHEMA = contracts.obj({
    "name": contracts.string(80),
    "reference_prompt": contracts.string(1250, 25),
    "description": contracts.string(200),
    "limitations": contracts.array(contracts.string(160), 0, 4),
})
ASSET_POLICY = """Design one 3D asset for a T4/16 GB image-to-3D workflow.
Preserve the user's subject and materials, with a readable silhouette, bounded
detail and one isolated object. The reference_prompt must describe a complete
three-quarter studio image on a plain background, without text, scenery or a
collage. It will be used only if the user chooses text-to-image generation.
For a supplied image this is a planning brief; it does not edit that image or
change TRELLIS's image-only conditioning. List material limitations honestly.
Return only the requested JSON fields. Do not emit commands, paths or URLs."""


def asset_brief(prompt, *, audit_path=None, transport=None):
    return request_json(ASSET_POLICY, prompt, ASSET_SCHEMA, stage="asset_brief",
                        budget=4096, audit_path=audit_path, transport=transport)
