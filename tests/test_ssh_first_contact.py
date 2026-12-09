#!/usr/bin/env python3
"""Offline regression: first SSH trust requires interactive fingerprint check."""
from unittest.mock import patch
import importlib.util
from pathlib import Path

path = Path(__file__).resolve().parents[1] / "scripts" / "trellis_tui.py"
spec = importlib.util.spec_from_file_location("trellis_tui_trust_test", path)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

session = mod.Session()
with patch.object(mod, "execute") as execute:
    mod.action(None, session, "2")
    execute.assert_not_called()

session.target = "user@gpu.example.invalid"
with patch.object(mod, "execute", return_value=0) as execute:
    mod.action(None, session, "2")
    execute.assert_called_once()
    cmd = execute.call_args.args[1]
    assert cmd[0] == "ssh" and "-tt" in cmd and session.target in cmd, cmd
    assert cmd[cmd.index("StrictHostKeyChecking=ask") - 1] == "-o"
    assert cmd[cmd.index("BatchMode=no") - 1] == "-o"
    assert not any("StrictHostKeyChecking=no" in x or "accept-new" in x for x in cmd)
    assert cmd[-1].startswith("nvidia-smi")
    assert "0" in session.note

with patch.object(mod, "execute", return_value=255):
    mod.action(None, session, "2")
    assert "host key failed" in session.note.lower()

assert "user@gpu.example.invalid" not in path.read_text()
print("PASS: TUI checks SSH fingerprint interactively; no auto-accept and no network")
