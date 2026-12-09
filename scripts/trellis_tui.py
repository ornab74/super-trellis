#!/usr/bin/env python3
"""Trellis Forge terminal control center. SSH targets live in process memory only.

Use on the local machine. All GPU work stays on the selected remote node.
No remote address, username, token or SSH key path is persisted to a repo file.
"""
from __future__ import annotations
import argparse
import curses
import re
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
LAUNCHER = BASE / "scripts" / "run-everything.sh"
OUTPUTS = Path.home() / "trellis" / "Trellis-Results"
TARGET_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*@(?:[A-Za-z0-9._-]+|\[[0-9a-fA-F:]+\])$")
DEFAULT_PROMPT = (
    "A white and red Hayabusa doing a smoky burnout in rainy Times Square at midnight, "
    "cinematic night racing, neon reflections, usable Xbox driving controls, "
    "interactive garage, story objective, animated 3D menus"
)
MENU = (
    ("1", "Set SSH node", "Enter the current GPU username@host (not saved)"),
    ("2", "Check SSH + GPU", "Run nvidia-smi on the selected node"),
    ("3", "Run Hayabusa demo", "Muse/FLUX/TRELLIS -> Godot -> PNG/MP4"),
    ("4", "Create a unique world", "Write any prompt; generate a playable Godot world"),
    ("5", "Create neural asset pack", "FLUX/TRELLIS GLBs with references + receipts"),
    ("6", "Settings", "Planner, quality, asset count, frames, setup"),
    ("7", "Hugging Face login", "Authorize model access on the node via browser"),
    ("8", "Hugging Face logout", "Remove token from node; revoke online separately"),
    ("9", "Live node logs", "Follow runtime logs over SSH (Ctrl+C exits)"),
    ("0", "Local results", "Show local screenshot, video and ZIP locations"),
    ("r", "Resume world render", "Reuse existing generated assets; capture + transfer only"),
    ("a", "Advanced neural demo", "New neural city variant + modular animated bike (GPU generation)"),
    ("q", "Quit", "Exit without stopping other terminal jobs"),
)

class Session:
    def __init__(self) -> None:
        self.target = ""       # deliberately NEVER written to disk
        self.quality = "quality"
        self.planner = "muse"
        self.assets = 3
        self.frames = 180
        self.skip_setup = False
        self.note = "Enter a node target, then select a workflow."
        self.selected = 0


def execute(screen: curses.window, cmd: list[str], *, label: str) -> int:
    """Suspend curses for subprocess and reconnect the terminal on return."""
    curses.def_prog_mode()
    curses.endwin()
    print("\n=== " + label + " ===", flush=True)
    try:
        rc = subprocess.run(cmd, check=False).returncode
        print("\nReturn code:", rc, flush=True)
    except KeyboardInterrupt:
        rc = 130
        print("\nCommand interrupted. A launched remote job may still be running.")
    except OSError as exc:
        rc = 127
        print("Unable to start command:", exc)
    try:
        input("Press Enter to return to Trellis Forge... ")
    except (EOFError, KeyboardInterrupt):
        pass
    curses.reset_prog_mode()
    screen.clear()
    screen.refresh()
    return rc


def prompt_line(screen: curses.window, question: str, *, default: str = "") -> str:
    """Use a regular terminal input line to support long free-form world prompts."""
    curses.def_prog_mode()
    curses.endwin()
    try:
        print("\n" + question, flush=True)
        if default:
            print("Current/default: " + default, flush=True)
        return input("> ").strip()
    except (EOFError, KeyboardInterrupt):
        return ""
    finally:
        curses.reset_prog_mode()
        screen.clear()
        screen.refresh()


def draw(screen: curses.window, session: Session) -> None:
    screen.erase()
    height, width = screen.getmaxyx()
    def put(y: int, line: str, attr: int = 0) -> None:
        if 0 <= y < height and width >= 2:
            try: screen.addnstr(y, 1, line, width - 2, attr)
            except curses.error: pass
    put(1, "TRELLIS FORGE   |   NEURAL WORLD FOUNDRY", curses.A_BOLD)
    put(2, "Node: " + (session.target if session.target else "NOT SET (runtime only; never saved to GitHub)"))
    put(3, f"Mode: {session.planner}  |  Quality: {session.quality}  |  Assets: {session.assets}  |  Frames: {session.frames}  |  Skip setup: {'ON' if session.skip_setup else 'OFF'}")
    put(4, "Results: " + str(OUTPUTS))
    put(5, "-" * min(max(0, width - 2), 100))
    for idx, (key, name, detail) in enumerate(MENU):
        marker = ">" if idx == session.selected else " "
        label = f" {marker} [{key}] {name:<25} {detail}"
        attr = curses.A_REVERSE if idx == session.selected else curses.A_NORMAL
        put(7 + idx, label, attr)
    put(7 + len(MENU) + 1, "Up/Down + Enter or the shortcut key. Ctrl+C returns from log monitoring.")
    put(height - 2, session.note[:max(0, width - 3)], curses.A_BOLD)
    screen.refresh()


def remote_cmd(session: Session, shell_command: str) -> list[str]:
    return ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", session.target, shell_command]


def launch(screen: curses.window, session: Session, mode: str, prompt: str) -> None:
    if not session.target:
        session.note = "Set your SSH node first using option 1."
        return
    if not LAUNCHER.is_file():
        session.note = "Missing scripts/run-everything.sh in this checkout."
        return
    if not 1 <= len(prompt) <= 3000:
        session.note = "Prompt must contain 1 to 3000 characters."
        return
    args = ["bash", str(LAUNCHER), "--ssh", session.target,
            "--mode", mode, "--prompt", prompt,
            "--planner", "deterministic" if mode == "assets" else session.planner,
            "--quality", session.quality, "--assets", str(session.assets),
            "--frames", str(session.frames), "--out", str(OUTPUTS)]
    if session.skip_setup or mode in ("resume", "advanced"):
        args.append("--skip-setup")
    result = execute(screen, args, label="Running " + {"demo": "Hayabusa demo", "world": "custom world", "assets": "neural asset pack", "resume": "render-only recovery", "advanced": "advanced neural world production"}[mode])
    session.note = f"Workflow exited {result}. See {OUTPUTS} for results or failure reports."


def settings(screen: curses.window, session: Session) -> None:
    while True:
        response = prompt_line(screen,
            "SETTINGS: 1=toggle planner  2=cycle quality  3=asset count  4=frames  5=toggle skip setup  Enter=done")
        if not response:
            return
        if response == "1":
            session.planner = "deterministic" if session.planner == "muse" else "muse"
        elif response == "2":
            levels = ("draft", "quality", "ultra")
            session.quality = levels[(levels.index(session.quality) + 1) % len(levels)]
        elif response == "3":
            value = prompt_line(screen, "How many distinct world assets or asset-pack objects? (1 to 18)")
            if value.isascii() and value.isdecimal() and 1 <= int(value) <= 18:
                session.assets = int(value)
        elif response == "4":
            value = prompt_line(screen, "How many frames for each demo capture? (1 to 900)")
            if value.isascii() and value.isdecimal() and 1 <= int(value) <= 900:
                session.frames = int(value)
        elif response == "5":
            session.skip_setup = not session.skip_setup
        session.note = f"Settings: {session.planner}, {session.quality}, {session.assets} assets, {session.frames} frames; skip={session.skip_setup}."


def action(screen: curses.window, session: Session, key: str) -> bool:
    if key == "q": return False
    if key == "1":
        value = prompt_line(screen, "SSH connection (username@IP-or-hostname). This is never saved:")
        if value and TARGET_PATTERN.fullmatch(value):
            session.target = value
            session.note = "Node loaded in memory. Use option 2 to test connection."
        elif value:
            session.note = "Invalid SSH target. Expected USER@HOST or USER@IP."
    elif key == "2":
        if not session.target: session.note = "Set the node first (1)."
        else:
            # The very first connection needs a human to verify the host key.
            # BatchMode=yes (used by unattended jobs) cannot ask for consent.
            # Never auto-accept or disable SSH host-key verification.
            cmd = ["ssh", "-tt", "-o", "BatchMode=no", "-o", "StrictHostKeyChecking=ask",
                   "-o", "ConnectTimeout=20", session.target,
                   "nvidia-smi --query-gpu=name,memory.total,memory.used,utilization.gpu --format=csv,noheader"]
            rc = execute(screen, cmd, label="SSH trust and GPU status (verify SSH fingerprint)")
            if rc == 255:
                session.note = "SSH host key failed. Verify fingerprint in cloud console; remove stale known_hosts entry only after checking."
            else:
                session.note = f"GPU query exited {rc}."
    elif key == "3":
        launch(screen, session, "demo", DEFAULT_PROMPT)
    elif key == "4":
        prompt = prompt_line(screen, "Describe the game world, controls, weather, actors, and 3D interface:")
        if prompt: launch(screen, session, "world", prompt)
    elif key == "5":
        prompt = prompt_line(screen, "Describe the unique 3D object(s), materials, and style:")
        if prompt: launch(screen, session, "assets", prompt)
    elif key == "r":
        slug = prompt_line(screen, "Existing remote world slug (for example neon-burnout-midnight-times-square):")
        if re.fullmatch(r"[a-z0-9-]{1,64}", slug):
            launch(screen, session, "resume", slug)
        elif slug:
            session.note = "Invalid world slug."
    elif key == "a":
        slug = prompt_line(screen, "Existing original Stage 1 vehicle world slug:",default="neon-burnout-midnight-times-square")
        slug = slug or "neon-burnout-midnight-times-square"
        if not re.fullmatch(r"[a-z0-9-]{1,64}", slug):
            session.note = "Invalid source world slug."
        else:
            quality = prompt_line(screen, "Neural quality: draft / quality / ultra (default ultra; additional GPU compute):",default="ultra").lower() or "ultra"
            if quality not in ("draft","quality","ultra"):
                session.note = "Invalid advanced quality."
            elif len(slug+"-adv-"+quality)>64:
                session.note = "Advanced variant slug too long."
            else:
                confirm = prompt_line(screen, "Generate 10 new neural meshes + 2 surfaces + missing assets? Enter YES to approve GPU work (existing models reused).")
                if confirm.upper()=="YES":
                    saved_quality = session.quality
                    try:
                        session.quality = quality
                        launch(screen,session,"advanced",slug)
                    finally:
                        session.quality = saved_quality
    elif key == "6": settings(screen, session)
    elif key == "7":
        if not session.target: session.note = "Set the node first (1)."
        else:
            cmd = ['ssh', '-tt', '-o', 'ConnectTimeout=20', session.target,
                'umask 077; export HF_HOME="$HOME/trellis-forge/huggingface-cache"; '
                '"$HOME/miniforge3/envs/trellis2/bin/hf" auth login']
            execute(screen, cmd, label="Hugging Face browser login (on GPU node)")
            session.note = "Hugging Face login completed; model terms also require website approval."
    elif key == "8":
        if not session.target: session.note = "Set the node first (1)."
        else:
            confirmation = prompt_line(screen, "Delete locally saved Hugging Face login on this node? Type LOGOUT:")
            if confirmation == "LOGOUT":
                cmd = remote_cmd(session,
                    'umask 077; export HF_HOME="$HOME/trellis-forge/huggingface-cache"; '
                    '"$HOME/miniforge3/envs/trellis2/bin/hf" auth logout')
                execute(screen, cmd, label="Hugging Face logout on GPU node")
                session.note = "Local login removed. Revoke the token online for global invalidation."
    elif key == "9":
        if not session.target: session.note = "Set the node first (1)."
        else:
            cmd = ['ssh', '-tt', '-o', 'ConnectTimeout=20', session.target,
                'tail -n 80 -F "$HOME"/trellis-forge/logs/*.log']
            execute(screen, cmd, label="Live GPU logs (Ctrl+C exits)")
            session.note = "Returned from remote logs."
    elif key == "0":
        if OUTPUTS.exists():
            folders = sorted((p for p in OUTPUTS.iterdir() if p.is_dir()), key=lambda p:p.stat().st_mtime,reverse=True)
            lines = [str(p) for p in folders[:12]]
            cmd = [sys.executable, '-c',
                   'import sys; print("Recent local result folders:"); print("\\n".join(sys.argv[1:]) or "None yet")', *lines]
            execute(screen, cmd, label="Local results")
            session.note = "Results are on your Chromebook; none are uploaded to GitHub."
        else:
            session.note = "No local results folder yet."
    return True


def main(screen: curses.window) -> None:
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    screen.keypad(True)
    session = Session()
    while True:
        draw(screen, session)
        c = screen.getch()
        if c in (curses.KEY_UP, ord('k')): session.selected = (session.selected - 1) % len(MENU)
        elif c in (curses.KEY_DOWN, ord('j')): session.selected = (session.selected + 1) % len(MENU)
        elif c in (10, 13, curses.KEY_ENTER):
            if not action(screen, session, MENU[session.selected][0]): return
        elif 0 <= c < 256:
            ch = chr(c).lower()
            if ch in {row[0] for row in MENU}:
                session.selected = next(i for i,row in enumerate(MENU) if row[0] == ch)
                if not action(screen, session, ch): return


if __name__ == '__main__':
    argp = argparse.ArgumentParser(description="Interactive, local-only SSH front end for Trellis Forge")
    argp.add_argument('--check', action='store_true', help='Validate TUI entry point without needing a terminal')
    args = argp.parse_args()
    if args.check:
        assert LAUNCHER.exists(), LAUNCHER
        assert TARGET_PATTERN.fullmatch('worker@gpu.example.invalid')
        assert not TARGET_PATTERN.fullmatch('root@node;rm -rf /')
        assert len({key for key, _, _ in MENU}) == len(MENU)
        print('PASS: Trellis Forge TUI registered', len(MENU), 'menu actions; address memory-only')
    else:
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            raise SystemExit('The TUI needs an interactive terminal; run bash start.sh inside penguin or SSH.')
        curses.wrapper(main)
