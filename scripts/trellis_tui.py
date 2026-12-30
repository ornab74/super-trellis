#!/usr/bin/env python3
"""Trellis Forge local TUI. Optional encrypted history; no credentials saved."""
from __future__ import annotations
import argparse
import curses
import datetime as dt
import getpass
import os
import sqlite3
import re
import history_vault
import tui_update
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
    ("1", "Set SSH node", "Enter GPU username@host; opt-in local history"),
    ("2", "Check SSH + GPU", "Run nvidia-smi on the selected node"),
    ("3", "Run Hayabusa demo", "Muse/FLUX/TRELLIS -> Godot -> PNG/MP4"),
    ("4", "Create a unique world", "Write any prompt; generate a playable Godot world"),
    ("5", "Create neural asset pack", "FLUX/TRELLIS GLBs with references + receipts"),
    ("6", "Settings", "Memory profile, planner, quality, asset count, frames, setup"),
    ("7", "Hugging Face login", "Authorize model access on the node via browser"),
    ("8", "Hugging Face logout", "Remove token from node; revoke online separately"),
    ("9", "Live node logs", "Follow runtime logs over SSH (Ctrl+C exits)"),
    ("0", "Local results", "Show local screenshot, video and ZIP locations"),
    ("r", "Resume world render", "Reuse existing generated assets; capture + transfer only"),
    ("a", "Advanced neural demo", "New neural city variant + modular animated bike (GPU generation)"),
    ("g", "Muse Agent Studio", "Autonomous asset planning, component rigs, visual QA + repairs"),
    ("v", "Visual world review", "Review and tune a separate copy of an advanced city"),
    ("p", "Production control board", "Evidence-based progress by module, asset, rig, control and animation"),
    ("m", "Mesh mechanic", "Inspect or reconstruct a separate copy from source mesh components"),
    ("c", "Muse production cycle", "Supervised mechanic and presentation loops with evidence gates"),
    ("w", "List remote worlds", "Find exact existing world names before resume"),
    ("h", "Encrypted history", "Unlock local vault; recall prompts, nodes and settings"),
    ("u", "Update from GitHub", "Review and fast-forward local main"),
    ("q", "Quit", "Exit without stopping other terminal jobs"),
)

class Session:
    def __init__(self, memory_profile: str = "standard") -> None:
        self.target = ""
        self.vault = None
        self.muse_profile = "fast"
        self.prompt_layers = "auto"
        self.prompt_depth = "auto"
        self.quality = "quality"
        self.planner = "muse"
        self.assets = 3
        self.frames = 180
        self.skip_setup = False
        self.note = "Enter a node target, then select a workflow."
        self.selected = 0
        apply_memory_profile(self, memory_profile)


def apply_memory_profile(session: Session, profile: str) -> None:
    if profile not in ("standard", "16gb"):
        raise ValueError("Unknown memory profile")
    session.memory_profile = profile
    if profile == "16gb":
        if session.planner == "muse":
            session.planner = "deterministic"
        session.quality = "draft"
        session.muse_profile = "fast"


def execute(screen: curses.window, cmd: list[str], *, label: str, stdin_path: Path | None = None) -> int:
    """Suspend curses for subprocess and reconnect the terminal on return."""
    curses.def_prog_mode()
    curses.endwin()
    print("\n=== " + label + " ===", flush=True)
    try:
        if stdin_path is None:
            rc = subprocess.run(cmd, check=False).returncode
        else:
            with stdin_path.open("rb") as stream:
                rc = subprocess.run(cmd, stdin=stream, check=False).returncode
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
    put(3, f"Memory: {session.memory_profile}  |  Planner: {session.planner}  |  Muse: {session.muse_profile}  |  Quality: {session.quality}  |  Assets: {session.assets}  |  Frames: {session.frames}  |  Skip setup: {'ON' if session.skip_setup else 'OFF'}")
    put(4, "Results: " + str(OUTPUTS) + " | Vault: " + ("unlocked" if session.vault else "locked/off"))
    put(5, "-" * min(max(0, width - 2), 100))
    visible=max(1,height-10)
    first=max(0,min(session.selected-visible+1,len(MENU)-visible))
    for idx in range(first,min(len(MENU),first+visible)):
        key,name,detail=MENU[idx]
        marker=">" if idx==session.selected else " "
        label=f" {marker} [{key}] {name:<25} {detail}"
        put(7+idx-first,label,curses.A_REVERSE if idx==session.selected else curses.A_NORMAL)
    put(height-3,"Up/Down + Enter or shortcut key. Ctrl+C returns from log monitoring.")
    put(height - 2, session.note[:max(0, width - 3)], curses.A_BOLD)
    screen.refresh()


def remote_cmd(session: Session, shell_command: str) -> list[str]:
    return ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", session.target, shell_command]


def snapshot(session):
    return {k:getattr(session,k) for k in history_vault.SETTINGS}


def restore_settings(session,data):
    session.prompt_layers = session.prompt_depth = "auto"
    for key,value in history_vault.validate_settings(data).items():
        setattr(session,key,value)
    apply_memory_profile(session, session.memory_profile)


def remember(session,run=None):
    if session.vault is None:return
    try:
        session.vault.remember(session.target,snapshot(session),run)
    except (ValueError,RuntimeError,OSError,sqlite3.Error) as exc:
        session.note="Vault save failed: "+str(exc)


def history_menu(screen,session):
    curses.def_prog_mode()
    curses.endwin()
    replay=None
    try:
        if session.vault is None:
            path=history_vault.default_path()
            if not path.exists():
                print("Create encrypted local SQLite history? Prompts, settings and SSH targets are remembered while unlocked. Do not put passwords or tokens in prompts. Existing result logs remain outside this vault.")
                if input("Type CREATE to enable: ").strip()!="CREATE":return
            password=getpass.getpass("Vault passphrase (12+ characters): ")
            if not path.exists() and password!=getpass.getpass("Confirm passphrase: "):
                raise ValueError("Passphrases differ")
            session.vault=history_vault.Vault(path,password)
            del password
            restore_settings(session,session.vault.state["settings"])
            remember(session)
        while session.vault:
            state=session.vault.state
            print("\nN=choose node, P=recall run, S=restore settings, C=clear records, L=lock, Enter=back")
            choice=input("> ").strip().lower()
            if not choice:break
            if choice=="l":
                session.vault.close()
                session.vault=None
                session.target=""
                session.note="Vault locked; active target cleared."
                break
            if choice=="s":
                restore_settings(session,state["settings"])
                session.note="Settings restored."
            elif choice=="n":
                nodes=state["nodes"][:20]
                for i,node in enumerate(nodes,1):print(f"{i}. {node}")
                value=input("Node number: ").strip()
                if value.isdecimal() and 1<=int(value)<=len(nodes) and TARGET_PATTERN.fullmatch(nodes[int(value)-1]):
                    session.target=nodes[int(value)-1]
                    session.note="Saved node selected; normal SSH host-key checks still apply."
                    break
            elif choice=="p":
                rows=state["runs"][:20]
                for i,row in enumerate(rows,1):
                    preview="".join(c if c.isprintable() else " " for c in row["prompt"])
                    print(f"{i}. {row['mode']} | exit={row.get('return_code','?')} | {preview[:150]}")
                value=input("Run number: ").strip()
                if value.isdecimal() and 1<=int(value)<=len(rows):
                    row=rows[int(value)-1]
                    if row.get("mode") not in history_vault.MODES or not TARGET_PATTERN.fullmatch(row.get("target","")):continue
                    print("Prompt:", "".join(c if c.isprintable() else " " for c in row["prompt"]))
                    print("Target:",row["target"],"Settings:",row["settings"])
                    if input("Type RUN to approve this GPU workflow again: ").strip()=="RUN":
                        restore_settings(session,row["settings"])
                        session.target=row["target"]
                        replay=(row["mode"],row["prompt"])
                        break
            elif choice=="c" and input("Type CLEAR to erase saved history records: ").strip()=="CLEAR":
                session.vault.clear()
                session.note="Saved history cleared."
    except (EOFError,KeyboardInterrupt):
        pass
    except (ValueError,RuntimeError,OSError,sqlite3.Error) as exc:
        session.note="History: "+str(exc)
    finally:
        curses.reset_prog_mode()
        screen.clear()
        screen.refresh()
    if replay:launch(screen,session,*replay)


def update_menu(screen,session):
    curses.def_prog_mode()
    curses.endwin()
    updated=False
    try:
        plan=tui_update.check(BASE)
        print("Local:",plan["local"],"\nGitHub:",plan["remote"])
        if plan["local"]==plan["remote"]:
            session.note="Already up to date."
        else:
            print(plan["changes"])
            if input("Type UPDATE to fast-forward and exit the TUI: ").strip()=="UPDATE":
                tui_update.apply(BASE,plan)
                remember(session)
                updated=True
                print("Update complete. Start again with bash start.sh. Do not start another GPU job until the current one exits.")
                input("Press Enter to exit...")
    except (EOFError,KeyboardInterrupt):
        pass
    except (ValueError,RuntimeError,OSError,subprocess.TimeoutExpired) as exc:
        session.note="Update: "+str(exc)
    finally:
        curses.reset_prog_mode()
        screen.clear()
        screen.refresh()
    return not updated


def launch(screen: curses.window, session: Session, mode: str, prompt: str) -> None:
    apply_memory_profile(session, session.memory_profile)
    if session.memory_profile == "16gb" and mode in ("advanced", "agent", "review", "mechanic", "cycle"):
        session.note = "16gb mode supports demo, world, assets, resume and inspect. This workflow requires the standard profile."
        return
    if not session.target:
        session.note = "Set your SSH node first using option 1."
        return
    if not LAUNCHER.is_file():
        session.note = "Missing scripts/run-everything.sh in this checkout."
        return
    limit=12000 if mode in ("agent","world") else 3000
    if not 1 <= len(prompt) <= limit:
        session.note = f"Prompt must contain 1 to {limit} characters."
        return
    planner = "muse" if mode in ("agent", "review", "mechanic", "cycle") else ("deterministic" if mode == "assets" and session.planner == "muse" else session.planner)
    args = ["bash", str(LAUNCHER), "--ssh", session.target,
            "--mode", mode, "--prompt", prompt,
            "--memory-profile", session.memory_profile,
            "--planner", planner,
            "--muse-profile",session.muse_profile,
            "--prompt-layers",session.prompt_layers,"--prompt-depth",session.prompt_depth,
            "--quality", session.quality, "--assets", str(session.assets),
            "--frames", str(session.frames), "--out", str(OUTPUTS)]
    if session.skip_setup or mode in ("resume", "advanced", "agent", "review", "inspect", "mechanic", "cycle"):
        args.append("--skip-setup")
    workflow = {"demo": "Hayabusa demo", "world": "custom world", "assets": "neural asset pack", "resume": "render-only recovery", "advanced": "advanced neural world production", "agent": "Muse Agent Studio", "review": "Muse visual world refinement", "inspect": "source geometry inspection", "mechanic": "source-preserving wheel reconstruction", "cycle": "bounded Muse production supervisor"}[mode]
    result = execute(screen, args, label=f"Running {workflow} | memory: {session.memory_profile}, quality: {session.quality}, planner: {planner}")
    session.note = f"Workflow exited {result}. See {OUTPUTS} for results or failure reports."
    remember(session,{"mode":mode,"prompt":prompt,"target":session.target,"settings":snapshot(session),
        "timestamp":dt.datetime.now(dt.timezone.utc).isoformat(),"return_code":result})


def settings(screen: curses.window, session: Session) -> None:
    while True:
        response = prompt_line(screen,
            "SETTINGS: 1=toggle planner  2=cycle quality  3=asset count  4=frames  5=toggle skip setup  6=cycle Muse profile  7=prompt layer ceiling  8=prompt depth  9=toggle standard/16gb memory  Enter=done")
        if not response:
            return
        if session.memory_profile == "16gb" and response in ("2", "6"):
            session.note = "16gb keeps draft quality and Fast prompts; planner 1 selects deterministic/OpenAI. Use setting 9 for standard."
            continue
        if response == "1":
            planners = ("deterministic", "openai") if session.memory_profile == "16gb" else ("muse", "deterministic", "openai")
            session.planner = planners[(planners.index(session.planner) + 1) % len(planners)]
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
        elif response == "6":
            profiles=("fast","studio","deep")
            session.muse_profile=profiles[(profiles.index(session.muse_profile)+1)%len(profiles)]
        elif response == "7":
            value=prompt_line(screen,"PromptMesh layer ceiling: auto or 3..40 (context may lower it)",default=session.prompt_layers).lower()
            if re.fullmatch(r"auto|[3-9]|[1-3][0-9]|40",value):
                session.prompt_layers=value
        elif response == "8":
            value=prompt_line(screen,"PromptMesh depth ceiling: auto or 2..8",default=session.prompt_depth).lower()
            if re.fullmatch(r"auto|[2-8]",value):
                session.prompt_depth=value
        elif response == "9":
            apply_memory_profile(session, "16gb" if session.memory_profile == "standard" else "standard")
        session.note = f"Settings: {session.memory_profile}, {session.muse_profile}, {session.quality}, prompt layers={session.prompt_layers}, depth={session.prompt_depth}."
        remember(session)


def action(screen: curses.window, session: Session, key: str) -> bool:
    if key=="q":
        if session.vault:session.vault.close()
        return False
    if key=="h":history_menu(screen,session);return True
    if session.memory_profile == "16gb" and key in ("a", "g", "v", "c"):
        session.note = "This workflow requires the standard memory profile. Use 3/4/5 for 16gb generation or M for inspection."
        return True
    if key=="u":
        running=update_menu(screen,session)
        if not running and session.vault:session.vault.close()
        return running
    if key == "1":
        value = prompt_line(screen, "SSH connection (username@IP-or-hostname). Saved only to unlocked local vault:")
        if value and TARGET_PATTERN.fullmatch(value):
            session.target = value
            session.note = "Node selected. Use option 2 to test connection."
            remember(session)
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
                profile=(prompt_line(screen,"Muse profile: fast / studio / deep (Studio/Deep generate nested prompt trees; more reasoning work):",default=session.muse_profile) or session.muse_profile).lower()
                if profile not in ("fast","studio","deep"):
                    session.note="Invalid Muse profile."
                    return True
                confirm = prompt_line(screen, "Generate 10 new neural meshes + 2 surfaces + missing assets? Enter YES to approve GPU work (existing models reused).")
                if confirm.upper()=="YES":
                    saved_quality,saved_profile = session.quality,session.muse_profile
                    try:
                        session.quality = quality
                        session.muse_profile = profile
                        launch(screen,session,"advanced",slug)
                    finally:
                        session.quality = saved_quality
                        session.muse_profile = saved_profile
    elif key == "g":
        brief=prompt_line(screen,"Describe the interactive assets you want. Muse chooses objects, names, components, lights, motion drivers and part prompts.")
        if not brief:return True
        count=prompt_line(screen,"Initial visual-part budget 1..18 (default 8); up to two extra generation attempts across the job:",default="8") or "8"
        quality=(prompt_line(screen,"Mesh quality: draft / quality / ultra (default ultra):",default="ultra") or "ultra").lower()
        profile=(prompt_line(screen,"Muse profile: fast / studio / deep (default deep):",default="deep") or "deep").lower()
        if not count.isascii() or not count.isdecimal() or not 1<=int(count)<=18 or quality not in ("draft","quality","ultra") or profile not in ("fast","studio","deep"):
            session.note="Invalid agent budget, quality or Muse profile."
        elif prompt_line(screen,"Type YES to approve GPU production and the pinned 1.4 GB vision encoder download:")=="YES":
            before=snapshot(session)
            try:
                session.assets=int(count)
                session.quality=quality
                session.muse_profile=profile
                session.frames=min(180,max(30,session.frames))
                launch(screen,session,"agent",brief)
            finally:
                restore_settings(session,before)
                remember(session)
    elif key=="v":
        slug=prompt_line(screen,"Completed advanced world slug to copy and review:",default="neon-burnout-midnight-times-square-adv-ultra") or "neon-burnout-midnight-times-square-adv-ultra"
        if not re.fullmatch(r"[a-z0-9-]{1,60}",slug) or slug.endswith("-qa"):
            session.note="Select the original advanced world, not its QA copy."
        elif prompt_line(screen,"Type YES to authorize vision review and at most three gameplay/rig capture rounds. Original meshes and world remain unchanged:")=="YES":
            before=session.frames
            try:
                session.frames=min(180,max(30,session.frames))
                launch(screen,session,"review",slug)
            finally:
                session.frames=before
                remember(session)
    elif key=="p":
        if not session.target:
            session.note="Select the GPU node first."
            return True
        slug=prompt_line(screen,"World or agent job slug (W lists existing worlds):",default="neon-burnout-midnight-times-square-adv-ultra") or "neon-burnout-midnight-times-square-adv-ultra"
        scope=prompt_line(screen,"Scope: all / prompts / exact module or asset ID (default all):",default="all") or "all"
        if not re.fullmatch(r"[a-z0-9-]{1,64}",slug) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}",scope):
            session.note="Invalid world or scope."
            return True
        watch=prompt_line(screen,"Watch live progress? Enter YES, otherwise take one snapshot:")=="YES"
        command="TRELLIS_COLOR=always python3 - --world "+slug+" --scope "+scope+(" --watch" if watch else "")
        execute(screen,remote_cmd(session,command),label="Read-only production board",stdin_path=BASE/"forge"/"production_board.py")
    elif key in ("m","c"):
        slug=prompt_line(screen,"Original completed advanced world slug:",default="neon-burnout-midnight-times-square-adv-ultra") or "neon-burnout-midnight-times-square-adv-ultra"
        limit=56 if key=="c" else 59
        if not re.fullmatch(r"[a-z0-9-]{1,64}",slug) or len(slug)>limit or slug.endswith(("-mech","-qa")):
            session.note="Choose the original advanced world, not an existing derivative."
            return True
        mode="cycle"
        if key=="m":
            choice=prompt_line(screen,"I = inspect source topology only; R = reconstruct + render + Muse vision QA:",default="I").upper() or "I"
            if choice not in ("I","R"):
                session.note="Invalid mechanic action."
                return True
            mode="inspect" if choice=="I" else "mechanic"
            if mode == "mechanic" and session.memory_profile == "16gb":
                session.note = "Muse reconstruction requires the standard memory profile; source inspection is available in 16gb."
                return True
        question=("Type YES to create a separate inspection copy; no model inference:"
                  if mode=="inspect" else "Type YES to authorize bounded GPU captures and Muse vision review on separate copies; original remains unchanged:")
        if prompt_line(screen,question)=="YES":
            before=snapshot(session)
            try:
                session.frames=min(180,max(30,session.frames))
                if mode=="cycle":
                    session.muse_profile="deep"
                launch(screen,session,mode,slug)
            finally:
                restore_settings(session,before)
                remember(session)
    elif key=="w":
        if not session.target:session.note="Select the GPU node first."
        else:
            cmd=remote_cmd(session,'for d in "$HOME"/trellis-forge/worlds/*; do [ -d "$d" ] || continue; [ -f "$d/world.json" ] || continue; if [ -f "$d/run_receipt.json" ]; then printf "%s\\n" "$(basename "$d")"; fi; done')
            execute(screen,cmd,label="Existing generated world names")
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


def main(screen: curses.window, memory_profile: str = "standard") -> None:
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    screen.keypad(True)
    session = Session(memory_profile)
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
    argp.add_argument('--memory-profile', choices=('standard', '16gb'),
                      default=os.environ.get('TRELLIS_MEMORY_PROFILE', 'standard'),
                      help='16gb selects draft quality and CPU offload; supports deterministic or OpenAI planning')
    args = argp.parse_args()
    if args.memory_profile not in ('standard', '16gb'):
        argp.error('TRELLIS_MEMORY_PROFILE must be standard or 16gb')
    if args.check:
        assert LAUNCHER.exists(), LAUNCHER
        assert TARGET_PATTERN.fullmatch('worker@gpu.example.invalid')
        assert not TARGET_PATTERN.fullmatch('root@node;rm -rf /')
        assert len({key for key, _, _ in MENU}) == len(MENU)
        print('PASS: Trellis Forge TUI registered', len(MENU), 'menu actions; optional encrypted history')
    else:
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            raise SystemExit('The TUI needs an interactive terminal; run bash start.sh inside penguin or SSH.')
        curses.wrapper(main, args.memory_profile)
