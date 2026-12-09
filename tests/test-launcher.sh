#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
TEMP="$(mktemp -d)"; trap 'rm -rf "$TEMP"' EXIT
REPO="$TEMP/repo"; MOCK="$TEMP/mockbin"; REMOTE="$TEMP/remote-files"
mkdir -p "$REPO/scripts" "$MOCK" "$REMOTE"
cp "$ROOT/scripts/"*.sh "$REPO/scripts/"
git -C "$REPO" init -q
git -C "$REPO" config user.name 'Local Mock'
git -C "$REPO" config user.email 'local@example.invalid'
git -C "$REPO" add scripts
git -C "$REPO" -c commit.gpgsign=false commit -qm 'fixture'
cat > "$MOCK/ssh" <<'MOCKSSH'
#!/usr/bin/env bash
set -euo pipefail
if [[ "$*" =~ (tx-[0-9]{8}-[0-9]{6}-[0-9a-f]{8}) ]]; then
  id="${BASH_REMATCH[1]}"
else echo 'No run ID passed into SSH command' >&2; exit 55; fi
p="$MOCK_REMOTE/trellis-forge/exports/$id"
mkdir -p "$p/captures/testworld" "$p/worlds/testworld" "$p/logs"
if [[ "${MOCK_NO_SCREENSHOT:-0}" != 1 ]]; then printf 'PNG' > "$p/captures/testworld/screenshot.png"; fi
printf 'video' > "$p/captures/testworld/playthrough.mp4"
printf 'project' > "$p/worlds/testworld/project.godot"
printf 'testworld\n' > "$p/WORLD_SLUG"
python3 - "$p" <<'PY'
from pathlib import Path
import sys,json,hashlib
root=Path(sys.argv[1]); rows={}
for p in root.rglob('*'):
 if p.is_file() and p.name!='SHA256_MANIFEST.json':
  rows[p.relative_to(root).as_posix()]={'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'bytes':p.stat().st_size}
if __import__('os').getenv('MOCK_BAD_HASH')=='1': rows['WORLD_SLUG']['sha256']='0'*64
(root/'SHA256_MANIFEST.json').write_text(json.dumps({'files':rows}))
PY
exit "${MOCK_REMOTE_RC:-0}"
MOCKSSH
cat > "$MOCK/rsync" <<'MOCKRSYNC'
#!/usr/bin/env bash
set -euo pipefail
args=("$@")
last=$((${#args[@]}-1)); before=$((last-1))
remote="${args[before]}"; dest="${args[last]}"
rel="${remote#*:}"
src="$MOCK_REMOTE/$rel"
mkdir -p "$dest"
cp -a "$src/." "$dest/"
MOCKRSYNC
chmod +x "$MOCK/ssh" "$MOCK/rsync"
export MOCK_REMOTE="$REMOTE" PATH="$MOCK:$PATH"
run() { bash "$REPO/scripts/run-everything.sh" --ssh demo@162.243.249.137 --out "$TEMP/results" "$@" >/dev/null 2>"$TEMP/err.log"; }
run --dry-run
run --planner deterministic --quality draft --frames 2
[[ $(find "$TEMP/results" -name screenshot.png | wc -l) -eq 1 ]] || { echo 'Success output absent'; exit 1; }
export MOCK_REMOTE_RC=7
if run --planner deterministic --frames 3; then echo 'Missing failure on remote exit code'; exit 1; else [[ $? == 7 ]] || exit 1; fi
unset MOCK_REMOTE_RC
export MOCK_BAD_HASH=1
if run --frames 4; then echo 'Corrupted SHA-256 accepted'; exit 1; fi
unset MOCK_BAD_HASH
export MOCK_NO_SCREENSHOT=1
if run --frames 5; then echo 'Absent screenshot accepted'; exit 1; else [[ $? == 5 ]] || exit 1; fi
unset MOCK_NO_SCREENSHOT
printf 'PASS: dry-run, remote success, partial failure transfer, tamper rejection, missing capture detection\n'
