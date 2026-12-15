#!/usr/bin/env bash
# Run from your *local* Linux machine/Chromebook. The GPU job executes remotely.
set -Eeuo pipefail

usage() {
  cat <<'HELP'
Usage: bash scripts/run-everything.sh --ssh USER@HOST [options]
  --ssh USER@HOST       Working SSH login to the NVIDIA GPU node (required)
  --ssh-key PATH        Optional SSH private key (never uploaded)
  --out DIR             Local output root (default: ~/Trellis-Results)
  --prompt TEXT         Game prompt (default: Hayabusa rainy Times Square burnout)
  --mode demo|world|assets|resume|advanced|agent|review|inspect|mechanic|cycle
  --memory-profile standard|16gb  Default: standard; 16gb supports draft with OpenAI or deterministic
  --planner muse|deterministic|openai  OpenAI uses the GPU node's API credentials
  --muse-profile fast|studio|deep  Default fast; agent defaults deep
  --prompt-layers auto|3..40  Adaptive prompt-tree layer ceiling
  --prompt-depth auto|2..8    Adaptive prompt-tree depth ceiling
  --quality draft|quality|ultra  Default: quality
  --assets N            1..18; agent uses this as initial unique visual-part budget
  --frames N            Render N actual frames, 1..900 (default: 180)
  --all-frames          Also transfer individual PNG frame sequences (large)
  --skip-setup          Reuse installed CUDA/Conda/models; still verify model locks
  --hf-login            Open browser/device Hugging Face login on the GPU node first
  --dry-run             Show plan, do not connect or install anything
  --help                Print this help

This executes reviewed, pinned third-party code and downloads large model weights
on a billed GPU server. It is designed to fail rather than fabricate neural assets
or Godot captures. The remote stage can require hundreds of GB of disk space.
HELP
}

SSH_TARGET=""; KEY=""; OUT="$HOME/Trellis-Results"
PROMPT='A white and red Hayabusa doing a smoky burnout in rainy Times Square at midnight, cinematic night racing, neon reflections, usable Xbox driving controls, interactive garage, story objective, animated 3D menus'
PLANNER="muse"; QUALITY="quality"; ASSETS=3; FRAMES=180; MODE="demo"; MUSE_PROFILE=""; PROMPT_LAYERS=auto; PROMPT_DEPTH=auto
MEMORY_PROFILE="${TRELLIS_MEMORY_PROFILE:-standard}"
ALL_FRAMES=0; SKIP_SETUP=0; DRY_RUN=0; HF_LOGIN=0
while (($#)); do
  case "$1" in
    --ssh|--ssh-key|--out|--prompt|--planner|--quality|--assets|--frames|--mode|--muse-profile|--prompt-layers|--prompt-depth|--memory-profile)
      if (($# < 2)); then echo "Option $1 needs a value" >&2; exit 2; fi
      flag="$1"; val="$2"; shift 2
      case "$flag" in
        --ssh) SSH_TARGET="$val";; --ssh-key) KEY="$val";; --out) OUT="$val";;
        --prompt) PROMPT="$val";; --planner) PLANNER="$val";;
        --quality) QUALITY="$val";; --assets) ASSETS="$val";; --frames) FRAMES="$val";;
        --mode) MODE="$val";; --muse-profile) MUSE_PROFILE="$val";;
        --prompt-layers) PROMPT_LAYERS="$val";; --prompt-depth) PROMPT_DEPTH="$val";;
        --memory-profile) MEMORY_PROFILE="$val";;
      esac;;
    --all-frames) ALL_FRAMES=1; shift;;
    --skip-setup) SKIP_SETUP=1; shift;;
    --hf-login) HF_LOGIN=1; shift;;
    --dry-run) DRY_RUN=1; shift;;
    --help|-h) usage; exit 0;;
    *) echo "Unknown argument: $1" >&2; usage >&2; exit 2;;
  esac
done
if [[ ! "$SSH_TARGET" =~ ^[A-Za-z_][A-Za-z0-9_.-]*@([A-Za-z0-9._-]+|\[[0-9a-fA-F:]+\])$ ]]; then
  echo "Specify --ssh USER@HOST (no passwords or tokens)." >&2; exit 2
fi
[[ "$PLANNER" == muse || "$PLANNER" == deterministic || "$PLANNER" == openai ]] || { echo 'Invalid --planner' >&2; exit 2; }
[[ "$QUALITY" == draft || "$QUALITY" == quality || "$QUALITY" == ultra ]] || { echo 'Invalid --quality' >&2; exit 2; }
[[ "$MEMORY_PROFILE" == standard || "$MEMORY_PROFILE" == 16gb ]] || { echo 'Invalid --memory-profile (standard or 16gb)' >&2; exit 2; }
[[ "$MODE" == demo || "$MODE" == world || "$MODE" == assets || "$MODE" == resume || "$MODE" == advanced || "$MODE" == agent || "$MODE" == review || "$MODE" == inspect || "$MODE" == mechanic || "$MODE" == cycle ]] || { echo 'Invalid --mode' >&2; exit 2; }
if [[ "$MODE" == resume || "$MODE" == advanced || "$MODE" == review || "$MODE" == inspect || "$MODE" == mechanic || "$MODE" == cycle ]]; then
  [[ "$PROMPT" =~ ^[a-z0-9-]{1,64}$ ]] || { echo 'Resume/advanced requires --prompt EXISTING-WORLD-SLUG' >&2; exit 2; }
  SKIP_SETUP=1
fi
if [[ -z "$MUSE_PROFILE" ]]; then
  MUSE_PROFILE=fast
  [[ "$MODE" != agent && "$MODE" != cycle ]] || MUSE_PROFILE=deep
fi
[[ "$MUSE_PROFILE" == fast || "$MUSE_PROFILE" == studio || "$MUSE_PROFILE" == deep ]] || { echo 'Invalid Muse profile' >&2; exit 2; }
[[ "$PROMPT_LAYERS" =~ ^(auto|[3-9]|[1-3][0-9]|40)$ ]] || { echo 'Invalid --prompt-layers (auto or 3..40)' >&2; exit 2; }
[[ "$PROMPT_DEPTH" =~ ^(auto|[2-8])$ ]] || { echo 'Invalid --prompt-depth (auto or 2..8)' >&2; exit 2; }
if [[ "$MODE" == agent || "$MODE" == review || "$MODE" == mechanic || "$MODE" == cycle ]]; then
  PLANNER=muse
  SKIP_SETUP=1
fi
if [[ "$MEMORY_PROFILE" == 16gb ]]; then
  case "$MODE" in
    advanced|agent|review|mechanic|cycle)
      echo "Mode '$MODE' requires the standard memory profile. The 16gb profile supports demo, world, assets, resume and inspect." >&2
      exit 2;;
  esac
  [[ "$PLANNER" != muse ]] || PLANNER=deterministic
  QUALITY=draft; MUSE_PROFILE=fast
  printf '16gb profile: draft geometry, %s planning, CPU offload; GPU validation is still required.\n' "$PLANNER"
fi
if [[ "$MODE" == review ]]; then
  [[ "$PROMPT" =~ ^[a-z0-9-]{1,60}$ && "$PROMPT" != *-qa ]] || { echo "Select the original completed advanced world" >&2; exit 2; }
fi
if [[ "$MODE" == inspect || "$MODE" == mechanic || "$MODE" == cycle ]]; then
  [[ "$PROMPT" =~ ^[a-z0-9-]{1,59}$ && "$PROMPT" != *-mech && "$PROMPT" != *-qa ]] || { echo 'Select an original completed advanced world' >&2; exit 2; }
  if [[ "$MODE" == cycle && ! "$PROMPT" =~ ^[a-z0-9-]{1,56}$ ]]; then echo 'Source slug too long for production cycle' >&2; exit 2; fi
fi
if [[ "$MODE" == advanced ]]; then
  VARIANT="$PROMPT-adv-$QUALITY"
  [[ "$VARIANT" =~ ^[a-z0-9-]{1,64}$ ]] || { echo 'Advanced variant slug exceeds 64 characters' >&2; exit 2; }
fi
[[ "$ASSETS" =~ ^[0-9]+$ ]] && ((10#$ASSETS >= 1 && 10#$ASSETS <= 18)) || { echo '--assets must be 1..18' >&2; exit 2; }
[[ "$FRAMES" =~ ^[0-9]+$ ]] && ((10#$FRAMES >= 1 && 10#$FRAMES <= 900)) || { echo '--frames must be 1..900' >&2; exit 2; }
if [[ "$MODE" == advanced ]] && (( 10#$FRAMES < 30 )); then echo "Advanced mode requires --frames >=30" >&2; exit 2; fi
if [[ "$MODE" == agent || "$MODE" == review || "$MODE" == inspect || "$MODE" == mechanic || "$MODE" == cycle ]] && (( 10#$FRAMES < 30 || 10#$FRAMES > 180 )); then echo "Agent/review mode requires --frames 30..180" >&2; exit 2; fi
MAX_PROMPT=3000
[[ "$MODE" != agent && "$MODE" != world ]] || MAX_PROMPT=12000
[[ ${#PROMPT} -gt 0 && ${#PROMPT} -le MAX_PROMPT ]] || { echo "Prompt must be 1..$MAX_PROMPT chars" >&2; exit 2; }
if [[ -n "$KEY" && ( ! -f "$KEY" || -L "$KEY" || "$KEY" =~ [[:space:]] ) ]]; then
  echo 'SSH key must be an existing ordinary file with no whitespace in its path' >&2; exit 2
fi

PROJECT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
if ! command -v git >/dev/null 2>&1; then echo 'Install git locally first' >&2; exit 2; fi
if [[ ! -f "$PROJECT/scripts/node-pipeline.sh" ]]; then echo 'Missing scripts/node-pipeline.sh' >&2; exit 2; fi
COMMIT="$(git -C "$PROJECT" rev-parse HEAD 2>/dev/null || true)"
[[ "$COMMIT" =~ ^[0-9a-f]{40}$ || "$COMMIT" =~ ^[0-9a-f]{64}$ ]] || { echo 'Run from a GitHub clone containing the pinned source commit.' >&2; exit 2; }
if [[ -n "$(git -C "$PROJECT" status --porcelain --untracked-files=no)" ]]; then
  echo 'Local checkout has modifications; commit or restore before running remote code.' >&2; exit 2
fi

if command -v openssl >/dev/null 2>&1; then
  PROMPT64="$(printf '%s' "$PROMPT" | openssl base64 -A)"
else
  PROMPT64="$(printf '%s' "$PROMPT" | base64 | tr -d '\n')"
fi
RUN_ID="tx-$(date -u +%Y%m%d-%H%M%S)-$(printf '%s' "$PROMPT" | sha256sum | cut -c1-8)"
OUT="${OUT/#\~/$HOME}"
LOCAL="$OUT/$RUN_ID"
if (( DRY_RUN )); then
  printf 'DRY RUN: host=%s\nsource-commit=%s\nrun-id=%s\nquality=%s planner=%s assets=%s frames=%s\nlocal-out=%s\nskip-setup=%s all-frames=%s hf-login=%s\n' \
    "$SSH_TARGET" "$COMMIT" "$RUN_ID" "$QUALITY" "$PLANNER" "$ASSETS" "$FRAMES" "$LOCAL" "$SKIP_SETUP" "$ALL_FRAMES" "$HF_LOGIN"
  printf 'Muse profile: %s\nPromptMesh layers: %s | depth: %s\n' "$MUSE_PROFILE" "$PROMPT_LAYERS" "$PROMPT_DEPTH"
  printf 'Memory profile: %s\n' "$MEMORY_PROFILE"
  exit 0
fi
for command in ssh tar python3; do command -v "$command" >/dev/null 2>&1 || { echo "Missing local command: $command" >&2; exit 2; }; done
if [[ -n "$KEY" ]]; then
  SSH_OPTIONS=(-o BatchMode=yes -o ConnectTimeout=20 -o IdentitiesOnly=yes -i "$KEY")
else
  SSH_OPTIONS=(-o BatchMode=yes -o ConnectTimeout=20)
fi
# Hugging Face model licenses require the account holder's affirmative consent.
# Browser device login runs in the GPU user's private HF_HOME, using only the
# existing SSH connection. Never put access tokens in Git, CLI arguments,
# prompts, launcher logs, exported artifacts or environment dumps.
if (( HF_LOGIN )); then
  printf '\nModel access: first accept https://huggingface.co/black-forest-labs/FLUX.1-schnell\n'
  printf 'Then follow the browser/device instructions printed by the remote hf CLI.\n\n'
  ssh -tt "${SSH_OPTIONS[@]}" "$SSH_TARGET" \
    'umask 077; export HF_HOME="$HOME/trellis-forge/huggingface-cache"; mkdir -p "$HF_HOME"; if [ -x "$HOME/miniforge3/envs/trellis2/bin/hf" ]; then exec "$HOME/miniforge3/envs/trellis2/bin/hf" auth login; else echo "Missing Hugging Face CLI on node (trellis2 Conda environment)." >&2; exit 9; fi'
  printf '\nHugging Face login returned; beginning the GPU workflow.\n'
fi
mkdir -p -- "$LOCAL"
printf '%s\n' "$COMMIT" > "$LOCAL/source_commit.txt"
printf '%s\n' "$PROMPT" > "$LOCAL/prompt.txt"
printf 'Launch: %s | target: %s | revision: %s | memory-profile: %s\n' "$RUN_ID" "$SSH_TARGET" "$COMMIT" "$MEMORY_PROFILE"

# No private key or password crosses the connection. The remote side clones the
# exact commit whose launcher was reviewed locally; no untrusted model-output shell.
remote_cmd="bash -s -- '$COMMIT' '$RUN_ID' '$PROMPT64' '$PLANNER' '$QUALITY' '$ASSETS' '$FRAMES' '$SKIP_SETUP' '$ALL_FRAMES' '$MODE' '$MUSE_PROFILE' '$PROMPT_LAYERS' '$PROMPT_DEPTH' '$MEMORY_PROFILE'"
if [[ -t 1 && -z "${NO_COLOR+x}" ]]; then remote_cmd="TRELLIS_COLOR=always $remote_cmd"; fi
set +e
ssh "${SSH_OPTIONS[@]}" "$SSH_TARGET" "$remote_cmd" \
  < "$PROJECT/scripts/node-pipeline.sh" 2>&1 | tee "$LOCAL/launch.log"
remote_rc=${PIPESTATUS[0]}
set -e
printf '%s\n' "$remote_rc" > "$LOCAL/remote_exit_code.txt"
printf '\nCollecting remote results, even when the GPU job failed...\n'
# Stream a tar archive through the authenticated SSH connection.
# Only ssh + tar are required locally; no rsync or scp.
# A validated run token and fixed export root prevent path injection.
if (( ALL_FRAMES )); then
  TAR_EXCLUDE=""
else
  TAR_EXCLUDE="--exclude='*/frames/*'"
fi
remote_archive="tar -C ~/trellis-forge/exports $TAR_EXCLUDE -cf - '$RUN_ID'"
set +e
ssh "${SSH_OPTIONS[@]}" "$SSH_TARGET" "$remote_archive" | tar -C "$OUT" -xf - 2>"$LOCAL/transfer.log"
transfer_codes=("${PIPESTATUS[@]}")
ssh_rc=${transfer_codes[0]}
tar_rc=${transfer_codes[1]}
set -e
if (( ssh_rc || tar_rc )); then
  echo "SSH archive transfer failed (ssh=$ssh_rc, tar=$tar_rc); remote pipeline exit=$remote_rc. See $LOCAL/transfer.log" >&2
  exit 4
fi
python3 - "$LOCAL" <<'PY'
import hashlib, json, pathlib, sys
base=pathlib.Path(sys.argv[1]).resolve()
manifest=base/'SHA256_MANIFEST.json'
if not manifest.is_file(): raise SystemExit('ERROR: remote did not supply SHA256_MANIFEST.json')
records=json.loads(manifest.read_text())
verified=0
for name,spec in records['files'].items():
    candidate=base/name
    path=candidate.resolve()
    if candidate.is_symlink() or not path.is_relative_to(base) or not path.is_file():
        raise SystemExit('ERROR: unsafe or missing file: '+name)
    h=hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda:handle.read(4*1024*1024),b''):h.update(block)
    actual=h.hexdigest()
    if path.stat().st_size!=spec['bytes'] or actual!=spec['sha256']:
        raise SystemExit('ERROR: transfer hash mismatch: '+name)
    verified+=1
print(f'Verified {verified} transferred artifacts with SHA-256.')
PY
if ((remote_rc)); then
  if [[ "$MODE" == agent && "$remote_rc" == 7 && -f "$LOCAL/WORLD_SLUG" ]]; then
    echo "Agent retained its generated library but some assets require review. Inspect $LOCAL/worlds/$(cat "$LOCAL/WORLD_SLUG")/agent/summary.json" >&2
  fi
  echo "GPU pipeline failed at a logged stage; diagnostic artifacts copied to $LOCAL" >&2
  exit "$remote_rc"
fi
if [[ "$MODE" == advanced && ! -s "$LOCAL/advanced-audit.json" ]]; then
  echo "Advanced generation audit missing from transfer" >&2; exit 5
fi
if [[ "$MODE" == review ]]; then
  slug="$(cat "$LOCAL/WORLD_SLUG")"
  [[ "$slug" =~ ^[a-z0-9-]{1,64}$ && -s "$LOCAL/worlds/$slug/qa/summary.json" && -s "$LOCAL/worlds/$slug.zip" ]] || { echo "World review receipts absent" >&2; exit 5; }
fi
if [[ "$MODE" == agent ]]; then
  slug="$(cat "$LOCAL/WORLD_SLUG")"
  [[ "$slug" =~ ^agent-[0-9a-f]{16}$ && -s "$LOCAL/worlds/$slug/agent/summary.json" && -s "$LOCAL/worlds/$slug.zip" ]] || { echo 'Agent receipts or verified project archive absent' >&2; exit 5; }
  printf '\nSUCCESS: Agent library, component rigs, actual preview samples, review receipts and project: %s\n' "$LOCAL"
  exit 0
fi
if [[ "$MODE" == inspect || "$MODE" == mechanic ]]; then
  slug="$(cat "$LOCAL/WORLD_SLUG")"
  [[ "$slug" =~ ^[a-z0-9-]{1,64}$ && -s "$LOCAL/worlds/$slug/mechanic/summary.json" && -s "$LOCAL/worlds/$slug/mechanic/components.json" && -s "$LOCAL/worlds/$slug.zip" ]] || { echo 'Mechanic receipts or project archive absent' >&2; exit 5; }
  printf '\nMechanic workflow receipts and project: %s\n' "$LOCAL"
  exit 0
fi
if [[ "$MODE" == cycle ]]; then
  [[ -s "$LOCAL/production-cycle.json" ]] || { echo 'Production cycle receipt absent' >&2; exit 5; }
  printf '\nSelected production cycle finished; consult remaining gates in %s/production-cycle.json\n' "$LOCAL"
  exit 0
fi
if [[ "$MODE" == assets ]]; then
  if [[ ! -s "$LOCAL/asset_collection.zip" ]] ||
     [[ $(find "$LOCAL/assets" -maxdepth 1 -name '*.glb' -type f | wc -l) -ne $ASSETS ]]; then
    echo 'ERROR: asset collection incomplete; refusing success' >&2; exit 5
  fi
  printf '\nSUCCESS: Neural GLB collection, references, receipts, archive, logs: %s\n' "$LOCAL"
  exit 0
fi
if [[ ! -f "$LOCAL/captures/$(cat "$LOCAL/WORLD_SLUG")/screenshot.png" ]]; then
  echo 'ERROR: Godot screenshot missing; refusing success' >&2; exit 5
fi
printf '\nSUCCESS: Screenshots, videos, project, receipts and logs: %s\n' "$LOCAL"
