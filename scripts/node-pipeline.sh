#!/usr/bin/env bash
# Uploaded to the GPU via stdin by run-everything.sh; does not require a remote agent.
set -Eeuo pipefail
if (($#<9 || $#>14)); then echo 'Expected 9 to 14 vetted launcher parameters' >&2; exit 2; fi
SOURCE_COMMIT="$1"; RUN_ID="$2"; PROMPT64="$3"; PLANNER="$4"
QUALITY="$5"; ASSETS="$6"; FRAMES="$7"; SKIP_SETUP="$8"; ALL_FRAMES="$9"; MODE="${10:-demo}"; MUSE_PROFILE="${11:-fast}"; PROMPT_LAYERS="${12:-auto}"; PROMPT_DEPTH="${13:-auto}"
MEMORY_PROFILE="${14:-standard}"
[[ "$SOURCE_COMMIT" =~ ^[0-9a-f]{40}$ || "$SOURCE_COMMIT" =~ ^[0-9a-f]{64}$ ]] || exit 2
[[ "$RUN_ID" =~ ^tx-[0-9]{8}-[0-9]{6}-[0-9a-f]{8}$ ]] || exit 2
[[ "$PLANNER" == muse || "$PLANNER" == deterministic || "$PLANNER" == openai ]] || exit 2
[[ "$QUALITY" == draft || "$QUALITY" == quality || "$QUALITY" == ultra ]] || exit 2
[[ "$ASSETS" =~ ^[1-9][0-9]?$ ]] && ((ASSETS<=18)) || exit 2
[[ "$FRAMES" =~ ^[1-9][0-9]{0,2}$ ]] && ((FRAMES<=900)) || exit 2
[[ "$SKIP_SETUP" == 0 || "$SKIP_SETUP" == 1 ]] || exit 2
[[ "$ALL_FRAMES" == 0 || "$ALL_FRAMES" == 1 ]] || exit 2
[[ "$MODE" == demo || "$MODE" == world || "$MODE" == assets || "$MODE" == resume || "$MODE" == advanced || "$MODE" == agent || "$MODE" == review || "$MODE" == inspect || "$MODE" == mechanic || "$MODE" == cycle || "$MODE" == setup ]] || exit 2
[[ "$MUSE_PROFILE" == fast || "$MUSE_PROFILE" == studio || "$MUSE_PROFILE" == deep ]] || exit 2
[[ "$PROMPT_LAYERS" =~ ^(auto|[3-9]|[1-3][0-9]|40)$ ]] || exit 2
[[ "$PROMPT_DEPTH" =~ ^(auto|[2-8])$ ]] || exit 2
[[ "$MEMORY_PROFILE" == standard || "$MEMORY_PROFILE" == 16gb ]] || { echo 'Invalid memory profile' >&2; exit 2; }
if [[ "$MEMORY_PROFILE" == 16gb ]]; then
  case "$MODE" in
    advanced|agent|review|mechanic|cycle)
      echo "Mode '$MODE' is unavailable in the 16gb memory profile." >&2; exit 2;;
  esac
  [[ "$PLANNER" != muse ]] || PLANNER=deterministic
  QUALITY=draft; MUSE_PROFILE=fast
fi
export TRELLIS_MEMORY_PROFILE="$MEMORY_PROFILE"
export TRELLIS_MUSE_PROFILE="$MUSE_PROFILE" TRELLIS_RUN_ID="$RUN_ID"
export TRELLIS_PROMPT_MAX_LAYERS="$PROMPT_LAYERS" TRELLIS_PROMPT_MAX_DEPTH="$PROMPT_DEPTH"
if [[ "$MUSE_PROFILE" == studio || "$MUSE_PROFILE" == deep ]]; then export TRELLIS_QUANTUM_PROMPTS=1; else export TRELLIS_QUANTUM_PROMPTS=0; fi
PROMPT="$(printf '%s' "$PROMPT64" | base64 -d)"
MAX_PROMPT=3000
[[ "$MODE" != agent && "$MODE" != world ]] || MAX_PROMPT=12000
[[ ${#PROMPT} -gt 0 && ${#PROMPT} -le MAX_PROMPT ]] || exit 2

WORK="${TRELLIS_FORGE_HOME:-$HOME/trellis-forge}"; REPO="${TRELLIS_REPO_DIR:-$HOME/super-trellis}"
EXPORT="$WORK/exports/$RUN_ID"; STAGE='preflight'; WORLD_SLUG=''
mkdir -p "$WORK/logs" "$WORK/exports" "$EXPORT"
RUN_START_MARKER="$EXPORT/.started"
touch "$RUN_START_MARKER"
# Serialize jobs from this revision before touching the shared checkout.
# Older launcher revisions do not participate; finish those first.
if ! command -v flock >/dev/null || ! command -v python3 >/dev/null; then
  echo 'flock and python3 are required for serialized node jobs' >&2; exit 8
fi
exec 9>"$WORK/.pipeline.lock"
if ! flock -n 9; then
  python3 - "$EXPORT" <<'PY_BUSY'
import hashlib,json,pathlib,sys
d=pathlib.Path(sys.argv[1])
status=d/'STATUS.json'
status.write_text(json.dumps({'status':'failed','stage':'node_busy','return_code':8})+'\n')
(d/'WORLD_SLUG').write_text('\n')
(d/'SHA256_MANIFEST.json').write_text(json.dumps({'format':'trellis-forge-transfer-v1','files':{p.name:{'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'bytes':p.stat().st_size} for p in (status,d/'WORLD_SLUG')}})+'\n')
PY_BUSY
  echo 'Another launcher owns the node; refusing to alter its checkout or server' >&2
  exit 8
fi

# Always transfer the exact failure stage and whatever genuine artifacts exist.
finish() {
  local rc=$?; trap - EXIT
  set +e
  mkdir -p "$EXPORT/captures" "$EXPORT/logs" "$EXPORT/worlds"
  if [[ -f "$REPO/forge/trellis_forge.py" && -f "$WORK/jobs/muse.pid.json" ]] && python3 -c 'import json,sys;sys.exit(json.load(open(sys.argv[1])).get("run_id") != sys.argv[2])' "$WORK/jobs/muse.pid.json" "$RUN_ID"; then
    python3 "$REPO/forge/trellis_forge.py" --home "$WORK" muse-stop || true
  fi
  # On partial failures, preserve the freshly created world even without a
  # completed run_receipt.json; never accidentally export an old run.
  if [[ -z "$WORLD_SLUG" && -d "$WORK/worlds" ]]; then
    local candidate
    candidate="$(find "$WORK/worlds" -mindepth 2 -maxdepth 2 -type f -name world.json -newer "$RUN_START_MARKER" -printf '%T@ %p\n' | sort -nr | head -1 | cut -d' ' -f2-)"
    if [[ -n "$candidate" ]]; then WORLD_SLUG="$(basename "$(dirname "$candidate")")"; fi
  fi
  if [[ -n "$WORLD_SLUG" && "$WORLD_SLUG" =~ ^[a-z0-9-]{1,64}$ && -d "$WORK/worlds/$WORLD_SLUG" ]]; then
    if command -v rsync >/dev/null; then
      rsync -a --exclude '.godot/' --exclude '__pycache__/' \
        "$WORK/worlds/$WORLD_SLUG/" "$EXPORT/worlds/$WORLD_SLUG/" || true
    else
      cp -a "$WORK/worlds/$WORLD_SLUG" "$EXPORT/worlds/" || true
    fi
    if [[ -f "$WORK/worlds/$WORLD_SLUG.zip" ]]; then
      cp -- "$WORK/worlds/$WORLD_SLUG.zip" "$EXPORT/worlds/" || true
    fi
    if [[ -d "$WORK/captures/$WORLD_SLUG" ]]; then
      if command -v rsync >/dev/null; then
        if [[ "$ALL_FRAMES" == 1 ]]; then
          rsync -a "$WORK/captures/$WORLD_SLUG/" "$EXPORT/captures/$WORLD_SLUG/" || true
        else
          rsync -a --exclude 'frames/' "$WORK/captures/$WORLD_SLUG/" \
            "$EXPORT/captures/$WORLD_SLUG/" || true
        fi
      else
        cp -a "$WORK/captures/$WORLD_SLUG" "$EXPORT/captures/" || true
      fi
    fi
  fi
  if [[ -d "$WORK/logs" ]]; then
    if command -v rsync >/dev/null; then rsync -a --exclude '*.part' "$WORK/logs/" "$EXPORT/logs/" || true
    else cp -a "$WORK/logs/." "$EXPORT/logs/" || true; fi
  fi
  printf '%s\n' "$WORLD_SLUG" > "$EXPORT/WORLD_SLUG"
  python3 - "$EXPORT" "$STAGE" "$rc" "$SOURCE_COMMIT" "$ALL_FRAMES" "$MEMORY_PROFILE" <<'PY'
import datetime,hashlib,json,pathlib,sys
root=pathlib.Path(sys.argv[1]); stage=sys.argv[2]; rc=int(sys.argv[3]); commit=sys.argv[4]
state={'run_id':root.name,'stage':stage,'return_code':rc,'status':'success' if rc==0 else 'failed',
       'source_commit':commit,'created_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
       'memory_profile':sys.argv[6],
       'limitation':'Actual neural/Godot results must be checked from generation and capture receipts.'}
(root/'STATUS.json').write_text(json.dumps(state,indent=2)+'\n')
rows={}
for path in sorted(root.rglob('*')):
    if not path.is_file() or path.is_symlink() or path.name=='SHA256_MANIFEST.json' or ('frames' in path.parts and sys.argv[5]=='0'):continue
    relative=path.relative_to(root).as_posix()
    h=hashlib.sha256()
    with path.open('rb') as f:
        for piece in iter(lambda:f.read(4*1024*1024),b''):h.update(piece)
    rows[relative]={'sha256':h.hexdigest(),'bytes':path.stat().st_size}
(root/'SHA256_MANIFEST.json').write_text(json.dumps({'format':'trellis-forge-transfer-v1','files':rows},indent=2)+'\n')
PY
  echo "Remote status=$rc stage=$STAGE export=$EXPORT"
  exit "$rc"
}
trap finish EXIT

echo "START $RUN_ID on $(hostname)"
command -v nvidia-smi >/dev/null || { echo 'No NVIDIA driver; run on a real GPU Droplet.' >&2; exit 3; }
nvidia-smi --query-gpu=name,memory.total,memory.free --format=csv,noheader
GPU_MIB="$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | head -1 | tr -d ' ')"
if [[ "$MEMORY_PROFILE" == 16gb ]]; then
  # T4 ECC/driver reservations commonly leave about 15109 MiB addressable.
  [[ "$GPU_MIB" =~ ^[0-9]+$ ]] && ((GPU_MIB>=14500)) || { echo 'The 16gb profile requires a 16 GB class NVIDIA GPU (at least 14500 MiB visible, allowing T4 ECC reservations).' >&2; exit 3; }
  if [[ -e "$WORK/jobs/muse.pid.json" ]]; then
    echo 'A Muse process is recorded in this workspace. Stop it before running the 16gb profile, using the Forge ownership checks:' >&2
    echo 'python3 ~/super-trellis/forge/trellis_forge.py --home ~/trellis-forge muse-stop' >&2
    exit 3
  fi
  GPU_FREE_MIB="$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits | head -1 | tr -d ' ')"
  [[ "$GPU_FREE_MIB" =~ ^[0-9]+$ ]] && ((GPU_FREE_MIB>=14000)) || { echo "The 16gb profile needs at least 14000 MiB free before starting (reported: $GPU_FREE_MIB). Stop other GPU jobs and close GPU-heavy applications." >&2; exit 3; }
  echo '[memory] 16gb profile: CPU offload, 512px generation, no Muse. Allow ample system RAM; successful GPU inference must still be measured.'
else
  [[ "$GPU_MIB" =~ ^[0-9]+$ ]] && ((GPU_MIB>=24000)) || { echo 'At least 24GB NVIDIA VRAM is required for the standard profile. Use --memory-profile 16gb for a 16 GB card.' >&2; exit 3; }
fi
command -v git >/dev/null || { echo 'git missing on GPU node; install git first' >&2; exit 3; }
command -v curl >/dev/null || { echo 'curl missing on GPU node; install curl first' >&2; exit 3; }
command -v python3 >/dev/null || { echo 'python3 missing on GPU node' >&2; exit 3; }

[[ "$(uname -m)" == x86_64 ]] || { echo 'This release targets Linux x86_64' >&2; exit 3; }

STAGE='clone_source'
if [[ ! -d "$REPO/.git" ]]; then
  git clone --filter=blob:none https://github.com/ornab74/super-trellis.git "$REPO"
fi
if [[ -n "$(git -C "$REPO" status --porcelain --untracked-files=no)" ]]; then
  echo 'Remote repository has modified tracked files; refusing forced checkout' >&2; exit 3
fi
git -C "$REPO" fetch --depth 1 origin "$SOURCE_COMMIT"
git -C "$REPO" checkout --detach "$SOURCE_COMMIT"
[[ "$(git -C "$REPO" rev-parse HEAD)" == "$SOURCE_COMMIT" ]] || exit 3
FORGE="$REPO/forge/trellis_forge.py"
[[ -f "$FORGE" && -f "$REPO/forge/hayabusa_reference.png" ]] || { echo 'Source or Hayabusa image absent from repo' >&2; exit 3; }
if [[ "$PLANNER" == openai && "$MODE" != resume && "$MODE" != inspect ]]; then
  # Check account/model access before expensive CUDA setup or model downloads.
  # API credentials are read from this node's environment, never SSH arguments.
  STAGE='openai_access_preflight'
  python3 "$FORGE" --home "$WORK" openai-check > "$EXPORT/openai-check.json"
fi

validate_render_project() {
  python "$FORGE" --home "$WORK" godot-validate --world "$WORLD_DIR" > "$EXPORT/godot-validation.json" || return
  python3 - "$EXPORT/godot-validation.json" <<'PY_VALID'
import json,sys
if json.load(open(sys.argv[1])).get('status')!='passed':raise SystemExit('Godot validation failed; see godot-import.log')
PY_VALID
}
repair_render_stage() {
  [[ "$PLANNER" == muse ]] || { echo 'Muse diagnosis disabled for deterministic planner' >&2; return 1; }
  python -u "$FORGE" --home "$WORK" muse-repair-godot --world "$WORLD_DIR" --log "$1" --approve
}
render_world() {
  STAGE='validate_actual_godot'
  local advanced=0
  local -a capture_size=(--width 1600 --height 900)
  if [[ -f "$WORLD_DIR/advanced/identity.json" ]]; then
    advanced=1
    capture_size=(--width 1920 --height 1080)
    python "$FORGE" --home "$WORK" advanced-audit --world "$WORLD_DIR" > "$EXPORT/advanced-audit.json"
  fi
  python "$FORGE" --home "$WORK" audit-world --world "$WORLD_DIR" > "$EXPORT/world-audit.json"
  python "$FORGE" --home "$WORK" menu-audit --world "$WORLD_DIR" > "$EXPORT/menu-audit.json"
  python3 - "$EXPORT" <<'PY_AUDIT'
import json,pathlib,sys
base=pathlib.Path(sys.argv[1])
for name in ('world-audit.json','menu-audit.json'):
    if json.loads((base/name).read_text()).get('ok') is not True:raise SystemExit(name+' failed')
PY_AUDIT
  if ! validate_render_project; then
    repair_render_stage godot-import.log
    validate_render_project
  fi
  echo 'World, interface and actual Godot script checks passed'
  STAGE='capture_real_playthrough'
  if ! python -u "$FORGE" --home "$WORK" capture --world "$WORLD_DIR" --frames "$FRAMES" --fps 30 "${capture_size[@]}"; then
    repair_render_stage godot-capture.log
    validate_render_project
    python -u "$FORGE" --home "$WORK" capture --world "$WORLD_DIR" --frames "$FRAMES" --fps 30 "${capture_size[@]}"
  fi
  STAGE='capture_real_neural_interface'
  if ! python -u "$FORGE" --home "$WORK" menu-capture --world "$WORLD_DIR" --frames "$FRAMES" --fps 30 "${capture_size[@]}"; then
    repair_render_stage menu-capture.log
    validate_render_project
    python -u "$FORGE" --home "$WORK" menu-capture --world "$WORLD_DIR" --frames "$FRAMES" --fps 30 "${capture_size[@]}"
  fi
  if (( advanced )); then
    (( FRAMES >= 30 )) || { echo "Advanced motion verification requires at least 30 frames" >&2; exit 2; }
    STAGE='capture_modular_motorcycle'
    python -u "$FORGE" --home "$WORK" advanced-rig-capture --world "$WORLD_DIR" --frames "$FRAMES"
  fi
  STAGE='package_project'
  python "$FORGE" --home "$WORK" package --world "$WORLD_DIR"
  STAGE='complete'
  [[ -f "$WORK/captures/$WORLD_SLUG/screenshot.png" ]] || { echo 'Gameplay screenshot absent' >&2; exit 6; }
  [[ -f "$WORK/captures/$WORLD_SLUG/playthrough.mp4" ]] || { echo 'Gameplay MP4 absent' >&2; exit 6; }
  [[ -f "$WORK/captures/$WORLD_SLUG/neural-interface/interface_screenshot.png" ]] || { echo 'Menu screenshot absent' >&2; exit 6; }
  [[ -f "$WORK/captures/$WORLD_SLUG/neural-interface/interface_video.mp4" ]] || { echo 'Menu MP4 absent' >&2; exit 6; }
  [[ -f "$WORLD_DIR/menus/portal.generation.json" ]] || { echo 'Real neural menu provenance absent' >&2; exit 6; }
  [[ -f "$WORLD_DIR/menus/selector.generation.json" ]] || { echo 'Real neural menu provenance absent' >&2; exit 6; }
  [[ -f "$WORLD_DIR/menus/emblem.generation.json" ]] || { echo 'Real neural menu provenance absent' >&2; exit 6; }
  if (( advanced )); then
    [[ -s "$WORK/captures/$WORLD_SLUG/rigged-preview/playthrough.mp4" ]] || { echo 'Verified modular bike capture absent' >&2; exit 6; }
  fi
  echo "ALL STAGES PASSED: $RUN_ID ($WORLD_SLUG)."
}

# Source-preserving mechanic and bounded production supervisor.
if [[ "$MODE" == inspect || "$MODE" == mechanic || "$MODE" == cycle ]]; then
  STAGE='production_mechanic'
  [[ "$SKIP_SETUP" == 1 && "$PROMPT" =~ ^[a-z0-9-]{1,59}$ && "$PROMPT" != *-mech && "$PROMPT" != *-qa ]] && (( FRAMES >= 30 && FRAMES <= 180 )) || exit 2
  if [[ "$MODE" == cycle ]]; then
    [[ "$PROMPT" =~ ^[a-z0-9-]{1,56}$ && "$PLANNER" == muse ]] || exit 2
    WORLD_SLUG="$PROMPT"
    STAGE='production_cycle'
  else
    WORLD_SLUG="$PROMPT-mech"
  fi
  WORLD_DIR="$WORK/worlds/$WORLD_SLUG"
  export HF_HOME="$WORK/huggingface-cache"
  export PATH="$HOME/miniforge3/bin:$PATH"
  [[ -f "$HOME/miniforge3/etc/profile.d/conda.sh" && -x "$HOME/miniforge3/envs/trellis2/bin/python" ]] || { echo 'Existing trellis2 setup required' >&2; exit 4; }
  set +u
  source "$HOME/miniforge3/etc/profile.d/conda.sh"
  conda activate trellis2
  set -u
  if [[ "$MODE" == cycle ]]; then
    python -u "$FORGE" --home "$WORK" production-cycle --world-slug "$PROMPT" --frames "$FRAMES" --profile "$MUSE_PROFILE" --receipt "$EXPORT/production-cycle.json" --approve
    WORLD_SLUG="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["selected"])' "$EXPORT/production-cycle.json")"
    [[ "$WORLD_SLUG" =~ ^[a-z0-9-]{1,64}$ ]] || exit 5
    WORLD_DIR="$WORK/worlds/$WORLD_SLUG"
    python3 - "$EXPORT/production-cycle.json" <<'PY_CYCLE'
import json,sys
r=json.load(open(sys.argv[1]))
print('Production cycle outcome:',r.get('status'),'selected:',r.get('selected'))
if r.get('status')!='cycle_finished':raise SystemExit(7)
PY_CYCLE
  else
    flags=()
    if [[ "$MODE" == inspect ]]; then flags+=(--inspect-only); fi
    python -u "$FORGE" --home "$WORK" mechanic-build --world-slug "$PROMPT" --frames "$FRAMES" "${flags[@]}" --approve
    python3 - "$WORLD_DIR/mechanic/summary.json" "$MODE" <<'PY_MECHANIC'
import json,sys
r=json.load(open(sys.argv[1]))
print('Mechanic outcome:',r.get('status'))
if sys.argv[2]=='inspect':
    if r.get('status') not in ('inspected','needs_segmentation','accepted','needs_review'):raise SystemExit(7)
elif r.get('status')!='accepted':raise SystemExit(7)
PY_MECHANIC
  fi
  STAGE='complete'
  echo "SELECTED PRODUCTION WORKFLOW FINISHED: $RUN_ID ($WORLD_SLUG)"
  exit 0
fi

# Screenshot-guided review of a separate copy of a generated advanced world.
if [[ "$MODE" == review ]]; then
  STAGE='world_visual_refinement'
  [[ "$PLANNER" == muse && "$SKIP_SETUP" == 1 && "$PROMPT" =~ ^[a-z0-9-]{1,60}$ && "$PROMPT" != *-qa ]] && (( FRAMES >= 30 && FRAMES <= 180 )) || exit 2
  WORLD_SLUG="$PROMPT-qa"
  WORLD_DIR="$WORK/worlds/$WORLD_SLUG"
  export HF_HOME="$WORK/huggingface-cache"
  export PATH="$HOME/miniforge3/bin:$PATH"
  [[ -f "$HOME/miniforge3/etc/profile.d/conda.sh" && -x "$HOME/miniforge3/envs/trellis2/bin/python" ]] || { echo 'Existing trellis2 setup required' >&2; exit 4; }
  set +u
  source "$HOME/miniforge3/etc/profile.d/conda.sh"
  conda activate trellis2
  set -u
  python -u "$FORGE" --home "$WORK" world-review --world-slug "$PROMPT" --frames "$FRAMES" --approve
  STAGE='world_review_outcome'
  python3 - "$WORLD_DIR/qa/summary.json" <<'PY_REVIEW'
import json,sys
report=json.load(open(sys.argv[1]))
print('World review:',json.dumps(report))
if report.get('status')!='accepted':raise SystemExit(7)
PY_REVIEW
  STAGE='complete'
  echo "ALL WORLD REVIEW STAGES PASSED: $RUN_ID ($WORLD_SLUG)."
  exit 0
fi

# Muse Agent is a separate opt-in asset lab; reuse the pinned runtime.
if [[ "$MODE" == agent ]]; then
  STAGE='agent_neural_production'
  [[ "$PLANNER" == muse && "$SKIP_SETUP" == 1 ]] && (( FRAMES >= 30 && FRAMES <= 180 )) || exit 2
  WORLD_SLUG="agent-$(printf '%s\0%s\0%s\0%s\0%s' "$PROMPT" "$QUALITY" "$ASSETS" "$MUSE_PROFILE" "$FRAMES" | sha256sum | cut -c1-16)"
  WORLD_DIR="$WORK/worlds/$WORLD_SLUG"
  export HF_HOME="$WORK/huggingface-cache"
  export PATH="$HOME/miniforge3/bin:$PATH"
  [[ -f "$HOME/miniforge3/etc/profile.d/conda.sh" && -x "$HOME/miniforge3/envs/trellis2/bin/python" ]] || { echo 'Existing trellis2 setup required' >&2; exit 4; }
  set +u
  source "$HOME/miniforge3/etc/profile.d/conda.sh"
  conda activate trellis2
  set -u
  python -u "$FORGE" --home "$WORK" agent-build --job "$WORLD_SLUG" --prompt "$PROMPT" --quality "$QUALITY" --budget "$ASSETS" --profile "$MUSE_PROFILE" --frames "$FRAMES" --approve
  STAGE='agent_visual_review'
  python3 - "$WORLD_DIR/agent/summary.json" <<'PY_AGENT'
import json,sys
report=json.load(open(sys.argv[1]))
print('Agent asset outcomes:',json.dumps(report['results']))
if report.get('status')!='accepted':raise SystemExit(7)
PY_AGENT
  STAGE='complete'
  echo "ALL AGENT STAGES PASSED: $RUN_ID ($WORLD_SLUG)."
  exit 0
fi

# Advanced production reuses the installed environment and builds a separate
# checkpointed world. No modifications to the original world or model weights.
if [[ "$MODE" == advanced ]]; then
  STAGE='advanced_neural_world'
  (( FRAMES >= 30 )) || { echo "Advanced mode requires at least 30 frames" >&2; exit 2; }
  [[ "$PROMPT" =~ ^[a-z0-9-]{1,64}$ && "$SKIP_SETUP" == 1 ]] || { echo 'Advanced mode requires source world slug and existing setup' >&2; exit 2; }
  WORLD_SLUG="$PROMPT-adv-$QUALITY"
  [[ "$WORLD_SLUG" =~ ^[a-z0-9-]{1,64}$ ]] || exit 2
  WORLD_DIR="$WORK/worlds/$WORLD_SLUG"
  export HF_HOME="$WORK/huggingface-cache"
  export PATH="$HOME/miniforge3/bin:$PATH"
  [[ -f "$HOME/miniforge3/etc/profile.d/conda.sh" && -x "$HOME/miniforge3/envs/trellis2/bin/python" ]] || { echo 'Existing trellis2 setup required' >&2; exit 4; }
  set +u
  source "$HOME/miniforge3/etc/profile.d/conda.sh"
  conda activate trellis2
  set -u
  python -u "$FORGE" --home "$WORK" advanced-build --world-slug "$PROMPT" --quality "$QUALITY" --planner "$PLANNER" --approve
  render_world
  exit 0
fi

# Resume bypasses all neural generation, setup and downloads.
if [[ "$MODE" == resume ]]; then
  STAGE='resume_existing_world'
  [[ "$PROMPT" =~ ^[a-z0-9-]{1,64}$ && "$SKIP_SETUP" == 1 ]] || { echo 'Resume requires an existing world slug and --skip-setup' >&2; exit 2; }
  WORLD_SLUG="$PROMPT"
  WORLD_DIR="$WORK/worlds/$WORLD_SLUG"
  [[ -d "$WORLD_DIR/godot" && -f "$WORLD_DIR/run_receipt.json" ]] || { echo 'Completed world receipt not found' >&2; exit 5; }
  export HF_HOME="$WORK/huggingface-cache"
  [[ -x "$HOME/miniforge3/envs/trellis2/bin/python" ]] || { echo 'Existing trellis2 interpreter missing' >&2; exit 4; }
  python() { "$HOME/miniforge3/envs/trellis2/bin/python" "$@"; }
  python -u "$FORGE" --home "$WORK" refresh-godot-scripts --world "$WORLD_DIR"
  render_world
  exit 0
fi

STAGE='system_packages'
if ((SKIP_SETUP==0)); then
  if [[ $EUID -eq 0 ]]; then SUDO=(); else
    command -v sudo >/dev/null && sudo -n true || { echo 'Need passwordless sudo for first setup, or run --skip-setup on preconfigured node.' >&2; exit 4; }
    SUDO=(sudo -n)
  fi
  "${SUDO[@]}" apt-get update -qq
  DEBIAN_FRONTEND=noninteractive "${SUDO[@]}" apt-get install -y -qq \
    ca-certificates curl git rsync sudo python3 python3-venv python3-pip \
    build-essential ninja-build cmake pkg-config libjpeg-dev zlib1g-dev \
    libgl1 libgl1-mesa-dri libegl1 libopengl0
  if [[ "$MODE" != setup ]]; then
    DEBIAN_FRONTEND=noninteractive "${SUDO[@]}" apt-get install -y -qq \
      ffmpeg xvfb xauth libx11-6 libxcursor1 libxi6 libxrandr2 libxinerama1 libasound2t64 libfontconfig1
  fi
fi

STAGE='conda_bootstrap'
CONDA_BASE="${TRELLIS_CONDA_BASE:-$HOME/miniforge3}"
CONDA_SCRIPT="$CONDA_BASE/etc/profile.d/conda.sh"
if [[ ! -f "$CONDA_SCRIPT" ]]; then
  if ((SKIP_SETUP)); then echo 'Conda absent with --skip-setup' >&2; exit 4; fi
  # Official installer, fixed version, publicly published independent SHA256.
  MF='Miniforge3-26.9.4-2-Linux-x86_64.sh'
  MF_HASH='bbaf16b3897da24c4be50315934ba74848f617b4495982841d6a0a60e0edbbdf'
  curl --fail --show-error --location --retry 5 --output "$WORK/$MF" \
    "https://github.com/conda-forge/miniforge/releases/download/26.9.4-2/$MF"
  printf '%s  %s\n' "$MF_HASH" "$WORK/$MF" | sha256sum -c -
  bash "$WORK/$MF" -b -p "$CONDA_BASE"
fi
# Source conda in this non-interactive shell; a mere PATH addition is insufficient.
# shellcheck disable=SC1090
# Conda CUDA hooks can reference unset backup variables; suspend nounset only here.
set +u
source "$CONDA_SCRIPT"
set -u
export PATH="$CONDA_BASE/bin:$PATH"
export CONDA_EXE="$CONDA_BASE/bin/conda"
export HF_HOME="$WORK/huggingface-cache"
mkdir -p "$HF_HOME"

STAGE='official_trellis_install'
python3 "$FORGE" --home "$WORK" init
if ((SKIP_SETUP==0)); then
  python3 "$FORGE" --home "$WORK" checkout --approve
  git -C "$WORK/source/TRELLIS.2" submodule update --init --recursive
  # A previous attempt may have created trellis2 but stopped at flash-attn.
  # Never treat the presence of the Conda environment as proof of a full install.
  # Conda may invoke environment hooks during env creation.
  set +u
  if ! conda env list | grep -Eq '^trellis2[[:space:]]'; then
    conda create -y -n trellis2 python=3.10
  fi
  set -u
else
  [[ -f "$WORK/source/trellis_checkout.json" ]] || { echo 'Missing pinned TRELLIS source in --skip-setup' >&2; exit 4; }
fi
set +u
conda activate trellis2
set -u

# Model-authored quantum circuits run in a separate pinned Python 3.11 sandbox.
# TRELLIS.2 remains on Python 3.10; only validated source crosses this boundary.
if [[ "$MUSE_PROFILE" == studio || "$MUSE_PROFILE" == deep ]]; then
  STAGE='quantum_runtime'
  QUANTUM_ENV="$HOME/miniforge3/envs/trellis-quantum"
  set +u
  if [[ ! -x "$QUANTUM_ENV/bin/python" ]]; then
    conda create -y -n trellis-quantum python=3.11 pip
  fi
  set -u
  if ! "$QUANTUM_ENV/bin/python" -c 'import pennylane as qml; assert qml.__version__=="0.45.1"; qml.device("default.qubit",wires=3,shots=None)' >/dev/null 2>&1; then
    "$QUANTUM_ENV/bin/python" -m pip install --upgrade 'pennylane==0.45.1'
  fi
  "$QUANTUM_ENV/bin/python" -c 'import pennylane as qml; assert qml.__version__=="0.45.1"; qml.device("default.qubit",wires=3,shots=None); print("PennyLane",qml.__version__,"model-code runtime OK")'
  export TRELLIS_QUANTUM_PYTHON="$QUANTUM_ENV/bin/python"
fi

# A shared Conda environment is intentional: Forge's FLUX launcher uses sys.executable.
UPSTREAM_SHA="$(git -C "$WORK/source/TRELLIS.2" rev-parse HEAD)"
[[ "$UPSTREAM_SHA" =~ ^[0-9a-f]{40}$ ]] || { echo 'Cannot identify pinned TRELLIS source' >&2; exit 4; }
STAGE='install_pytorch'
if ! python -c 'import torch; assert torch.__version__.split("+")[0]=="2.6.0"; assert torch.version.cuda=="12.4"; assert torch.cuda.is_available()' >/dev/null 2>&1; then
  ((SKIP_SETUP==0)) || { echo 'Pinned PyTorch 2.6.0/cu124 is missing; rerun without --skip-setup.' >&2; exit 4; }
  python -m pip install torch==2.6.0 torchvision==0.21.0 --index-url https://download.pytorch.org/whl/cu124
fi
python -c 'import torch; assert torch.cuda.is_available(), "GPU unavailable in trellis2 Conda env"; print("PyTorch",torch.__version__,"CUDA runtime",torch.version.cuda)'
read -r CUDA_CAPABILITY ATTN_BACKEND SPARSE_ATTN_BACKEND < <(python - "$REPO/forge" <<'PY_ATTENTION'
import sys
sys.path.insert(0,sys.argv[1])
import torch,memory_profile
hardware=memory_profile.configure_trellis_hardware(torch)
print(hardware['compute_capability'],hardware['attention_backend'],hardware['sparse_attention_backend'])
PY_ATTENTION
)
export ATTN_BACKEND SPARSE_ATTN_BACKEND
if [[ "$CUDA_CAPABILITY" == 7.5 ]]; then
  # Triton 3.3 removed Turing tensor-core lowering. Keep Torch 2.6's Triton
  # version throughout third-party installation and compile native ops for T4.
  export TORCH_CUDA_ARCH_LIST=7.5
  T4_CONSTRAINTS="$WORK/source/trellis2-t4-constraints.txt"
  printf 'torch==2.6.0\ntriton==3.2.0\nxformers==0.0.29.post3\n' > "$T4_CONSTRAINTS"
  export PIP_CONSTRAINT="$T4_CONSTRAINTS"
fi
check_trellis_dependencies() {
  python - "$ATTN_BACKEND" "$SPARSE_ATTN_BACKEND" <<'PY_DEPS'
import sys,torch,nvdiffrast.torch
assert torch.cuda.is_available(), 'CUDA unavailable'
if 'flash_attn' in sys.argv[1:]:
    import flash_attn
if 'xformers' in sys.argv[1:]:
    import xformers.ops
if torch.cuda.get_device_capability(0)==(7,5):
    import importlib.metadata
    for package,version in [('torch','2.6.0'),('triton','3.2.0'),('xformers','0.0.29.post3')]:
        assert importlib.metadata.version(package).split('+')[0]==version, 'T4 requires '+package+'=='+version
PY_DEPS
}
INSTALL_MARKER="$WORK/source/.trellis2-deps-${UPSTREAM_SHA}.ok"
if [[ "$CUDA_CAPABILITY" == 7.5 ]]; then INSTALL_MARKER="$WORK/source/.trellis2-deps-${UPSTREAM_SHA}-sm75-xformers-triton32.ok"; fi
if [[ -f "$INSTALL_MARKER" ]] && ! check_trellis_dependencies >/dev/null 2>&1; then
  echo 'Previous CUDA dependency installation is no longer importable; repairing it.'
  rm -f -- "$INSTALL_MARKER"
fi
if ((SKIP_SETUP==0)) && [[ ! -f "$INSTALL_MARKER" ]]; then
  python -m pip install --upgrade 'setuptools>=70.1' wheel packaging psutil ninja

  # PyTorch's CUDA wheel contains runtime libraries, not necessarily nvcc.
  # All CUDA extensions must compile against a toolkit compatible with cu124.
  STAGE='cuda_toolkit'
  if [[ -x /usr/local/cuda-12.4/bin/nvcc ]]; then
    export CUDA_HOME=/usr/local/cuda-12.4
  elif [[ -x "$CONDA_PREFIX/bin/nvcc" ]] && "$CONDA_PREFIX/bin/nvcc" --version | grep -q 'release 12.4,'; then
    export CUDA_HOME="$CONDA_PREFIX"
  elif [[ -n "${CUDA_HOME:-}" && -x "$CUDA_HOME/bin/nvcc" ]] && "$CUDA_HOME/bin/nvcc" --version | grep -q 'release 12.4,'; then
    : # Keep the explicit matching toolkit path.
  else
    echo 'Installing the pinned CUDA 12.4 compiler/toolkit into the trellis2 environment.'
    # The previous cuda-toolkit=12.4 request resolved CUDA 13.3 compiler pieces.
    # Use the NVIDIA release-specific label, and pin compiler and nvcc too.
    # Conda hooks access CUDAARCHS_BACKUP without guarding nounset.
    set +u
    conda install -y -n trellis2 --override-channels \
      -c nvidia/label/cuda-12.4.1 -c conda-forge \
      'cuda-toolkit=12.4.1' 'cuda-compiler=12.4.1' 'cuda-nvcc=12.4.131'
    conda activate trellis2
    set -u
    export CUDA_HOME="$CONDA_PREFIX"
  fi
  export PATH="$CUDA_HOME/bin:$PATH"
  if [[ ! -x "$CUDA_HOME/bin/nvcc" ]]; then
    echo "CUDA compiler not found under CUDA_HOME=$CUDA_HOME; CUDA 12.4 toolkit required." >&2
    exit 4
  fi
  if ! "$CUDA_HOME/bin/nvcc" --version | grep -q 'release 12.4,'; then
    echo "CUDA version mismatch: PyTorch is cu124, but $("$CUDA_HOME/bin/nvcc" --version | tail -1). Expected nvcc 12.4." >&2
    exit 4
  fi
  "$CUDA_HOME/bin/nvcc" --version | tail -4

  STAGE='cuda_headers_preflight'
  # NVIDIA's CUDA 12.4.1 Conda label installs cuda_runtime.h into
  # $CONDA_PREFIX/include, whereas some conda-forge CUDA packages install it
  # under targets/x86_64-linux/include. Do not assume a single vendor layout.
  find_cuda_headers() {
    local candidate
    for candidate in "$CUDA_HOME/include" "$CONDA_PREFIX/include" \
                     "$CONDA_PREFIX/targets/x86_64-linux/include"; do
      if [[ -r "$candidate/cuda_runtime.h" ]]; then
        printf '%s\n' "$candidate"
        return 0
      fi
    done
    return 1
  }
  CUDA_HEADERS="$(find_cuda_headers || true)"
  if [[ "$CUDA_HOME" == "$CONDA_PREFIX" ]]; then
    CUDA_DEV_VERSION="$(conda list -n trellis2 --json | python -c 'import json,sys; print(next((r.get("version", "") for r in json.load(sys.stdin) if r.get("name") == "cuda-cudart-dev"), "missing"))')"
    if [[ -z "$CUDA_HEADERS" || "$CUDA_DEV_VERSION" != 12.4.127 ]]; then
      echo "CUDA 12.4 developer headers not available at installed package layout (dev=$CUDA_DEV_VERSION); repairing pinned runtime headers."
      set +u
      conda install -y -n trellis2 --override-channels \
        -c nvidia/label/cuda-12.4.1 -c conda-forge \
        'cuda-cudart-dev=12.4.127' 'cuda-cudart=12.4.127'
      conda activate trellis2
      set -u
      export CUDA_HOME="$CONDA_PREFIX" PATH="$CONDA_PREFIX/bin:$PATH"
      CUDA_HEADERS="$(find_cuda_headers || true)"
      # Conda can report an installed package even if its files were damaged;
      # only force reinstall if neither supported header layout exists.
      if [[ -z "$CUDA_HEADERS" ]]; then
        echo 'CUDA package registered without runtime headers; force-reinstalling pinned CUDA 12.4 development files.'
        set +u
        conda install -y --force-reinstall -n trellis2 --override-channels \
          -c nvidia/label/cuda-12.4.1 -c conda-forge \
          'cuda-cudart-dev=12.4.127' 'cuda-cudart=12.4.127'
        conda activate trellis2
        set -u
        export CUDA_HOME="$CONDA_PREFIX" PATH="$CONDA_PREFIX/bin:$PATH"
        CUDA_HEADERS="$(find_cuda_headers || true)"
      fi
    fi
  fi
  if [[ -z "$CUDA_HEADERS" || ! -r "$CUDA_HEADERS/cuda_runtime.h" ]]; then
    echo "Missing CUDA 12.4 development headers after repair. Checked: $CUDA_HOME/include, $CONDA_PREFIX/include, $CONDA_PREFIX/targets/x86_64-linux/include" >&2
    exit 4
  fi
  echo "Using CUDA headers from: $CUDA_HEADERS"
  # Both nvcc and host C/C++ compilers inherit these paths. Do not add
  # CUDA stubs to LD_LIBRARY_PATH (those are link-only driver libraries).
  export CUDA_INC_PATH="$CUDA_HEADERS"
  export CPATH="$CUDA_HEADERS${CPATH:+:$CPATH}"
  export C_INCLUDE_PATH="$CUDA_HEADERS${C_INCLUDE_PATH:+:$C_INCLUDE_PATH}"
  export CPLUS_INCLUDE_PATH="$CUDA_HEADERS${CPLUS_INCLUDE_PATH:+:$CPLUS_INCLUDE_PATH}"
  if [[ -d "$CONDA_PREFIX/targets/x86_64-linux/lib" ]]; then
    export LIBRARY_PATH="$CONDA_PREFIX/targets/x86_64-linux/lib${LIBRARY_PATH:+:$LIBRARY_PATH}"
  fi
  export CUDA_PATH="$CUDA_HOME" CUDACXX="$CUDA_HOME/bin/nvcc"
  # CUDA 12.4 supports GCC through major version 13. The Conda compiler
  # metapackage may activate GCC 15, which nvcc cannot use as its host C++
  # compiler. Pick a supported system toolchain and override Conda CC/CXX.
  STAGE='cuda_host_compiler_preflight'
  CUDA_GCC='' CUDA_GXX=''
  for major in 13 12 11; do
    if command -v "gcc-$major" >/dev/null 2>&1 && command -v "g++-$major" >/dev/null 2>&1; then
      CUDA_GCC="$(command -v "gcc-$major")"
      CUDA_GXX="$(command -v "g++-$major")"
      break
    fi
  done
  if [[ -z "$CUDA_GCC" ]] && command -v gcc >/dev/null 2>&1 && command -v g++ >/dev/null 2>&1; then
    system_gcc_version="$(gcc -dumpfullversion | cut -d. -f1)"
    if [[ "$system_gcc_version" =~ ^[0-9]+$ ]] && ((system_gcc_version>=6 && system_gcc_version<=13)); then
      CUDA_GCC="$(command -v gcc)"; CUDA_GXX="$(command -v g++)"
    fi
  fi
  [[ -n "$CUDA_GCC" && -n "$CUDA_GXX" ]] || {
    echo 'CUDA 12.4 needs GCC <=13. Install gcc-13 and g++-13 on the GPU node.' >&2
    exit 4
  }
  # CUDA 12.4 nvcc can ignore NVCC_CCBIN in some configurations and fall
  # back to Conda's GCC 15.  PyTorch's CUDAExtension generates -ccbin from
  # CC, while the standalone preflight must pass -ccbin explicitly.
  CUDA_GCC_MAJOR="$("$CUDA_GCC" -dumpfullversion | cut -d. -f1)"
  CUDA_GXX_MAJOR="$("$CUDA_GXX" -dumpfullversion | cut -d. -f1)"
  if [[ ! "$CUDA_GCC_MAJOR" =~ ^[0-9]+$ || "$CUDA_GCC_MAJOR" != "$CUDA_GXX_MAJOR" ]] ||
     ((CUDA_GCC_MAJOR < 6 || CUDA_GCC_MAJOR > 13)); then
    echo "Unsupported CUDA host compiler pair: $CUDA_GCC ($CUDA_GCC_MAJOR) / $CUDA_GXX ($CUDA_GXX_MAJOR)" >&2
    exit 4
  fi
  export CC="$CUDA_GCC" CXX="$CUDA_GXX" CUDAHOSTCXX="$CUDA_GXX" NVCC_CCBIN="$CUDA_GCC"
  echo "CUDA host compilers: CC=$CC CXX=$CXX (GCC $CUDA_GCC_MAJOR), explicit nvcc -ccbin=$CC"
  STAGE='cuda_headers_preflight'
  CUDA_PROBE="$(mktemp "$WORK/cuda-header-probe.XXXXXX.cu")"
  printf '#include <cuda_runtime.h>\n' > "$CUDA_PROBE"
  # Do not rely on CC or NVCC_CCBIN alone here: invoke the same compiler
  # that PyTorch's CUDAExtension should select from CC via -ccbin.
  if ! "$CUDA_HOME/bin/nvcc" -ccbin "$CUDA_GCC" -E "$CUDA_PROBE" -o /dev/null; then
    rm -f -- "$CUDA_PROBE"
    echo "nvcc cannot preprocess cuda_runtime.h with -ccbin=$CUDA_GCC; CUDA_HOME=$CUDA_HOME CUDA_HEADERS=$CUDA_HEADERS" >&2
    exit 4
  fi
  rm -f -- "$CUDA_PROBE"
  echo "CUDA compiler 12.4 and developer headers verified: $CUDA_HEADERS"

  # CUDA 13.x cuBLAS and cuSOLVER headers survived the earlier CUDA 12.4
  # compiler repair. Match the complete core development-header set first.
  STAGE='cuda_libraries_preflight'
  CUDA_LIBRARY_PINS=(
    'libcublas=12.4.5.8' 'libcublas-dev=12.4.5.8'
    'libcusolver=11.6.1.9' 'libcusolver-dev=11.6.1.9'
    'libcusparse=12.3.1.170' 'libcusparse-dev=12.3.1.170'
    'libcufft=11.2.1.3' 'libcufft-dev=11.2.1.3'
    'libcurand=10.3.5.147' 'libcurand-dev=10.3.5.147'
  )
  cuda_library_mismatches() {
    conda list -n trellis2 --json | python -c '
import json,sys
installed={row["name"]:row["version"] for row in json.load(sys.stdin)}
expected={
 "libcublas":"12.4.5.8", "libcublas-dev":"12.4.5.8",
 "libcusolver":"11.6.1.9", "libcusolver-dev":"11.6.1.9",
 "libcusparse":"12.3.1.170", "libcusparse-dev":"12.3.1.170",
 "libcufft":"11.2.1.3", "libcufft-dev":"11.2.1.3",
 "libcurand":"10.3.5.147", "libcurand-dev":"10.3.5.147",
}
for name,version in expected.items():
    if installed.get(name)!=version:
        print("%s: installed=%s required=%s"%(name,installed.get(name,"missing"),version))
'
  }
  CUDA_LIB_MISMATCHES="$(cuda_library_mismatches)"
  if [[ -n "$CUDA_LIB_MISMATCHES" ]]; then
    echo 'Incompatible CUDA library versions detected; repairing from NVIDIA cuda-12.4.1:'
    printf '%s\n' "$CUDA_LIB_MISMATCHES"
    set +u
    conda install -y -n trellis2 --override-channels \
      -c nvidia/label/cuda-12.4.1 -c conda-forge \
      "${CUDA_LIBRARY_PINS[@]}"
    conda activate trellis2
    set -u
    export CUDA_HOME="$CONDA_PREFIX" PATH="$CONDA_PREFIX/bin:$PATH"
    export CC="$CUDA_GCC" CXX="$CUDA_GXX" CUDAHOSTCXX="$CUDA_GXX" NVCC_CCBIN="$CUDA_GCC"
    export CUDA_INC_PATH="$CUDA_HEADERS"
    export CPATH="$CUDA_HEADERS${CPATH:+:$CPATH}"
    export C_INCLUDE_PATH="$CUDA_HEADERS${C_INCLUDE_PATH:+:$C_INCLUDE_PATH}"
    export CPLUS_INCLUDE_PATH="$CUDA_HEADERS${CPLUS_INCLUDE_PATH:+:$CPLUS_INCLUDE_PATH}"
  fi
  CUDA_LIB_MISMATCHES="$(cuda_library_mismatches)"
  [[ -z "$CUDA_LIB_MISMATCHES" ]] || {
    echo 'CUDA libraries remain inconsistent after attempted repair:' >&2
    printf '%s\n' "$CUDA_LIB_MISMATCHES" >&2
    exit 4
  }

  # nvdiffrast compiles PyTorch CUDAContextLight.h, which includes cuBLAS,
  # cuSOLVER, and cuSPARSE. Verify those headers agree BEFORE the Ninja build.
  STAGE='cuda_libraries_headers_check'
  CUDA_CPP_PROBE="$(mktemp "$WORK/cuda-libs-probe.XXXXXX.cpp")"
  printf '#include <cuda_runtime.h>\n#include <cublas_v2.h>\n#include <cusolverDn.h>\n#include <cusparse.h>\nint main(){return 0;}\n' > "$CUDA_CPP_PROBE"
  if ! "$CXX" -std=c++17 -fsyntax-only -I"$CUDA_HEADERS" -I"$CONDA_PREFIX/include" "$CUDA_CPP_PROBE"; then
    rm -f -- "$CUDA_CPP_PROBE"
    echo 'CUDA 12.4 cuBLAS/cuSOLVER/cuSPARSE headers are incompatible; refusing expensive extension build.' >&2
    exit 4
  fi
  rm -f -- "$CUDA_CPP_PROBE"
  echo 'CUDA 12.4 library versions and cross-header C++ compilation verified.'

  STAGE='install_trellis_basic'
  (
    set +u
    cd "$WORK/source/TRELLIS.2"
    source ./setup.sh --basic
  )

  # xFormers CUTLASS supports Turing; FlashAttention 2 requires Ampere or newer.
  STAGE='install_attention_backend'
  export MAX_JOBS="${MAX_JOBS:-4}"
  if [[ "$ATTN_BACKEND" == xformers || "$SPARSE_ATTN_BACKEND" == xformers ]]; then
    python -m pip install 'xformers==0.0.29.post3' --only-binary=:all: --no-deps --index-url https://download.pytorch.org/whl/cu124
    python -m pip install 'triton==3.2.0' --no-deps
  fi
  if [[ "$ATTN_BACKEND" == flash_attn || "$SPARSE_ATTN_BACKEND" == flash_attn ]]; then
    # flash-attn imports torch while building metadata; disable build isolation.
    python -m pip install 'flash-attn==2.7.3' --no-build-isolation
    python -c 'import flash_attn,torch; print("flash-attn import OK; torch",torch.__version__)'
  fi

  STAGE='install_cuda_extensions'
  # Upstream setup.sh clones into fixed /tmp/extensions paths. A failed pip
  # build leaves the cloned directory behind, so an all-flags rerun may fail
  # on `git clone` before it reaches the repair. Verify and reuse an existing
  # checkout, or invoke the pinned upstream installer for a missing one.
  trellis_extension() {
    local flag="$1" leaf="$2" expected_repo="$3"
    local location="/tmp/extensions/$leaf" actual_repo
    if [[ -L "$location" ]]; then
      echo "Refusing symlinked extension checkout: $location" >&2; return 4
    fi
    if [[ ! -e "$location" ]]; then
      (set +u; cd "$WORK/source/TRELLIS.2"; source ./setup.sh "$flag")
    else
      [[ -d "$location/.git" ]] || {
        echo "Existing extension directory is not a Git checkout: $location" >&2; return 4
      }
      actual_repo="$(git -C "$location" remote get-url origin)"
      [[ "$actual_repo" == "$expected_repo" || "$actual_repo" == "${expected_repo%.git}" ]] || {
        echo "Unexpected extension checkout origin ($leaf): $actual_repo" >&2; return 4
      }
      if [[ "$leaf" == nvdiffrast ]]; then
        [[ "$(git -C "$location" rev-parse HEAD)" == 253ac4fcea7de5f396371124af597e6cc957bfae ]] || {
          echo 'Unexpected nvdiffrast commit; refusing unreviewed checkout' >&2; return 4
        }
      fi
      if [[ -n "$(git -C "$location" status --porcelain --untracked-files=no)" ]]; then
        echo "Existing extension has modified tracked files: $location" >&2; return 4
      fi
      echo "Reusing verified extension source: $location"
      python -m pip install "$location" --no-build-isolation
    fi
  }
  trellis_extension --nvdiffrast nvdiffrast https://github.com/NVlabs/nvdiffrast.git
  trellis_extension --nvdiffrec nvdiffrec https://github.com/JeffreyXiang/nvdiffrec.git
  trellis_extension --cumesh CuMesh https://github.com/JeffreyXiang/CuMesh.git
  # o-voxel lives inside the verified pinned official TRELLIS.2 checkout.
  # Install it directly rather than repeatedly copying it to /tmp/extensions.
  python -m pip install "$WORK/source/TRELLIS.2/o-voxel" --no-build-isolation
  trellis_extension --flexgemm FlexGEMM https://github.com/JeffreyXiang/FlexGEMM.git
  check_trellis_dependencies

  # Written only after every upstream install step and import check completes.
  printf '%s\n' "$UPSTREAM_SHA" > "$INSTALL_MARKER"
fi
STAGE='trellis_dependency_preflight'
check_trellis_dependencies
if ((SKIP_SETUP==0)); then
  python -m pip install 'huggingface_hub>=0.28,<2' 'diffusers>=0.32,<1' \
    'accelerate>=1,<2' 'safetensors>=0.5,<1' 'transformers>=4.50,<6' \
    'sentencepiece>=0.2,<1' 'protobuf>=5,<7' opencv-python-headless numpy trimesh
fi
python -c 'import torch; assert torch.cuda.is_available(), "CUDA unavailable in Conda env"; import cv2, trimesh, huggingface_hub, diffusers'
STAGE='gpu_kernel_preflight'
python -u "$REPO/forge/gpu_compat_check.py" --source "$WORK/source/TRELLIS.2" --output "$WORK/logs/gpu-compat.json"
if [[ "$MODE" == setup ]]; then
  STAGE='complete'
  echo "CUDA setup and kernel checks completed. Interpreter: $CONDA_BASE/envs/trellis2/bin/python"
  exit 0
fi

# Validate gated FLUX read permission with one small config file, before the
# dozens-of-GB snapshot download. Reuse an existing verified model lock.
# This does not accept third-party terms on the user's behalf.
STAGE='gated_model_access_preflight'
if [[ ! -f "$WORK/models/black-forest-labs--FLUX.1-schnell.lock.json" ]]; then
  python - <<'PY_HF_ACCESS'
import sys
from huggingface_hub import hf_hub_download
try:
    hf_hub_download(repo_id='black-forest-labs/FLUX.1-schnell',
                    filename='scheduler/scheduler_config.json', token=True)
except Exception:
    print('FLUX.1-schnell requires Hugging Face authorization for this GPU user.',file=sys.stderr)
    print('1. Accept access conditions: https://huggingface.co/black-forest-labs/FLUX.1-schnell',file=sys.stderr)
    print('2. Re-run the Chromebook launcher with --hf-login for browser/device login.',file=sys.stderr)
    print('Credentials must live in the node HF_HOME, not a local/default cache.',file=sys.stderr)
    sys.exit(9)
print('FLUX model gated-file access verified; credential is not printed.')
PY_HF_ACCESS
fi

run_model_download() {
  local model="$1" log="$WORK/logs/$RUN_ID-download-$1.log" download_pid rc=0
  printf '\n[model] Starting %s download and publisher-hash verification. Remote log: %s\n' "$model" "$log"
  : > "$log"
  # Give Python ordinary files, not a forwarded terminal/SSH output pipe.
  # Keep the detailed log on the node even if live display is interrupted.
  PYTHONUNBUFFERED=1 python -u "$FORGE" --home "$WORK" download "$model" --approve \
    </dev/null >"$log" 2>&1 &
  download_pid=$!
  tail -n +1 --pid="$download_pid" -f -s 1 "$log" || true
  wait "$download_pid" || rc=$?
  if ((rc)); then
    printf '[model] %s failed (exit %s); complete remote log: %s\n' "$model" "$rc" "$log" >&2
    return "$rc"
  fi
  printf '[model] %s download and verification command completed.\n' "$model"
}

STAGE='download_and_verify_weights'
if ((SKIP_SETUP==0)); then
  STAGE='download_trellis_weights'
  run_model_download trellis
  STAGE='download_flux_weights'
  run_model_download flux
  if [[ "$PLANNER" == muse ]]; then
    STAGE='download_muse_weights'
    run_model_download muse
  fi
  STAGE='download_godot'
  echo '[stage] Verifying or installing Godot'
  python -u "$FORGE" --home "$WORK" godot-download --approve
fi
STAGE='verify_model_weights'
echo '[stage] Verifying model locks; SHA-256 reads may take time'
python -u "$FORGE" --home "$WORK" verify trellis
python "$FORGE" --home "$WORK" verify flux
if [[ "$PLANNER" == muse && "$MODE" != assets ]]; then
  python "$FORGE" --home "$WORK" verify muse
  # On --skip-setup, repaired llama shared libraries must still be installed.
  # The predownloaded checksum-pinned archive is reused, no huge models fetched.
  STAGE='verify_llama_runtime'
  python "$FORGE" --home "$WORK" llama-download --approve
fi
python "$FORGE" --home "$WORK" doctor

# Check verified DINOv3 and run the public BiRefNet ONNX mask before Muse.
# Only background removal may explicitly fall back to CPU. No gated BRIA code.
STAGE='trellis_auxiliary_model_preflight'
echo '[stage] Verifying pinned DINOv3 weights before planning'
python -u "$REPO/forge/dino_weights.py" --home "$WORK" --approve
STAGE='background_removal_preflight'
echo '[stage] Testing pinned public BiRefNet ONNX on the reference image'
HF_HUB_DISABLE_PROGRESS_BARS=1 python -u "$REPO/forge/background_removal.py" \
  --home "$WORK" --image "$REPO/forge/hayabusa_reference.png" \
  --output "$WORK/logs/rembg-preflight.png" --approve --force-mask

# Exercise only the conditioning resolutions used by the selected profile.
STAGE='dino_feature_preflight'
DINO_SIZES=(512 1024)
if [[ "$MEMORY_PROFILE" == 16gb ]]; then DINO_SIZES=(512); fi
echo "[stage] Testing actual DINOv3 CUDA feature extraction (${DINO_SIZES[*]}px)"
python -u "$REPO/forge/dino_compat.py" --home "$WORK" \
  --source "$WORK/source/TRELLIS.2" --image "$WORK/logs/rembg-preflight.png" --sizes "${DINO_SIZES[@]}"

STAGE='start_muse'
if [[ "$PLANNER" == muse && "$MODE" != assets ]]; then
  # The registered process must stop before FLUX and TRELLIS inference.
  if [[ -e "$WORK/jobs/muse.pid.json" ]]; then
    python "$FORGE" --home "$WORK" muse-stop || true
  fi
  echo '[stage] Preparing Muse CUDA/DFlash runtime and verifying GPU allocation'
  python -u "$FORGE" --home "$WORK" muse-serve --approve
  echo 'Muse GPU/DFlash runtime ready; starting structured game planning'

fi

# Single-object/asset-pack generation uses the same verified FLUX and TRELLIS
# GPU programs. Every output is genuine inference, and every GLB has a receipt.
if [[ "$MODE" == assets ]]; then
  STAGE='generate_neural_asset_collection'
  mkdir -p "$EXPORT/assets"
  for ((i=1;i<=ASSETS;i++)); do
    idx="$(printf '%02d' "$i")"
    seed=$((41+i))
    if [[ "$PLANNER" == openai ]]; then
      python "$FORGE" --home "$WORK" openai-asset-brief --prompt "$PROMPT (asset variation $i)" --approve \
        --output "$WORK/assets/openai-asset-${idx}.json" > "$EXPORT/assets/asset-${idx}.brief.json"
      asset_prompt="$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["reference_prompt"])' "$EXPORT/assets/asset-${idx}.brief.json")"
    else
      asset_prompt="$(python "$REPO/forge/prompt_compiler.py" --image-brief="$PROMPT" --variation "$i")"
    fi
    printf '%s\n' "$asset_prompt" > "$EXPORT/assets/asset-${idx}.prompt.txt"
    echo "Creating asset $i/$ASSETS: image conditioning then TRELLIS 3D"
    python "$FORGE" --home "$WORK" image-prompt --prompt "$asset_prompt" --seed "$seed" --approve
    [[ -s "$WORK/assets/prompt_reference.png" ]] || { echo 'FLUX reference image missing' >&2; exit 5; }
    cp "$WORK/assets/prompt_reference.png" "$EXPORT/assets/asset-${idx}.png"
    python "$FORGE" --home "$WORK" trellis-generate \
      --image "$WORK/assets/prompt_reference.png" --quality "$QUALITY" \
      --seed "$seed" --approve
    [[ -s "$WORK/assets/neural_motorcycle.glb" ]] || { echo 'TRELLIS GLB missing' >&2; exit 5; }
    [[ -s "$WORK/assets/neural_motorcycle.generation.json" ]] || { echo 'TRELLIS receipt missing' >&2; exit 5; }
    cp "$WORK/assets/neural_motorcycle.glb" "$EXPORT/assets/asset-${idx}.glb"
    cp "$WORK/assets/neural_motorcycle.generation.json" "$EXPORT/assets/asset-${idx}.generation.json"
    python "$FORGE" --home "$WORK" audit-glb "$EXPORT/assets/asset-${idx}.glb" \
      > "$EXPORT/assets/asset-${idx}.audit.json"
  done
  STAGE='package_asset_collection'
  python3 - "$EXPORT" "$PROMPT" <<'PY_ASSET_PACKAGE'
import datetime,json,pathlib,sys,zipfile
root=pathlib.Path(sys.argv[1]); prompt=sys.argv[2]
assets=sorted((root/'assets').glob('asset-*.glb'))
manifest={'prompt':prompt,'models':[f.name for f in assets],
          'generated_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
          'source':'trained_FLUX_TRELLIS2_inference_with_per_asset_receipts'}
(root/'assets/asset_collection.json').write_text(json.dumps(manifest,indent=2)+'\n')
with zipfile.ZipFile(root/'asset_collection.zip','w',compression=zipfile.ZIP_DEFLATED) as z:
    for f in sorted((root/'assets').iterdir()):
        if f.is_file():z.write(f,'assets/'+f.name)
PY_ASSET_PACKAGE
  STAGE='complete'
  echo "ALL ASSET STAGES PASSED: $RUN_ID ($ASSETS real GLBs)."
  exit 0
fi

STAGE='generate_neural_world_and_interface'
# The pinned motorcycle image belongs only to the original demo.
hero_reference=()
if [[ "$MODE" == demo ]]; then
  hero_reference=(--image "$REPO/forge/hayabusa_reference.png")
fi
python "$FORGE" --home "$WORK" one-shot \
  --prompt "$PROMPT" --planner "$PLANNER" \
  --generate-assets --count "$ASSETS" --generate-menu-assets \
  --quality "$QUALITY" "${hero_reference[@]}" \
  --capture 0 --live-cells --approve

# Identify the specific world written by this run from the newest receipt.
WORLD_RECEIPT="$(find "$WORK/worlds" -mindepth 2 -maxdepth 2 -type f -name run_receipt.json -printf '%T@ %p\n' | sort -nr | head -1 | cut -d' ' -f2-)"
[[ -n "$WORLD_RECEIPT" && -f "$WORLD_RECEIPT" ]] || { echo 'No completed world receipt' >&2; exit 5; }
WORLD_DIR="$(dirname "$WORLD_RECEIPT")"
WORLD_SLUG="$(basename "$WORLD_DIR")"
[[ "$WORLD_SLUG" =~ ^[a-z0-9-]{1,64}$ ]] || exit 5

render_world
