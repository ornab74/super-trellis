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
if [[ "$*" == *"tar -C"* ]]; then
  if [[ "$*" == *"--exclude="* ]]; then
    tar -C "$MOCK_REMOTE/trellis-forge/exports" --exclude='*/frames/*' -cf - "$id"
  else
    tar -C "$MOCK_REMOTE/trellis-forge/exports" -cf - "$id"
  fi
  exit 0
fi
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
chmod +x "$MOCK/ssh"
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

# Regression: upstream setup must not use pip's isolated flash-attn build,
# and a previous failed run must not skip the extensions merely because
# trellis2/ exists in conda env list.
NODE="$ROOT/scripts/node-pipeline.sh"
FORGE="$ROOT/forge/trellis_forge.py"
grep -Fq "'flash-attn==2.7.3' --no-build-isolation" "$NODE"
grep -Fq "'flash-attn==2.7.3' --no-build-isolation" "$FORGE"
grep -Fq 'INSTALL_MARKER=' "$NODE"
grep -Fq "source ./setup.sh --basic" "$NODE"
grep -Fq "source ./setup.sh --nvdiffrast" "$NODE"
if grep -Eq 'source ./setup.sh.*--flash-attn' "$NODE" "$FORGE"; then
  echo 'Regression: default upstream flash-attn isolated build reintroduced' >&2
  exit 1
fi
python3 -m py_compile "$FORGE"
bash -n "$NODE"
printf 'PASS: resumable CUDA setup and flash-attn no-build-isolation regression checks\n'

# Regression: conda install invokes CUDA hooks referencing unset CUDAARCHS_BACKUP.
# Execute the actual toolkit block with a fake Conda and CUDA 13.3 compiler.
python3 - "$NODE" "$TEMP/cuda-toolkit-block.sh" <<'PY_CUDA_BLOCK'
import pathlib,sys
s=pathlib.Path(sys.argv[1]).read_text()
block=s.split("  STAGE='cuda_toolkit'\n",1)[1].split("\n  STAGE='install_trellis_basic'",1)[0]
assert "set +u\n    conda install" in block
assert "set -u\n    export CUDA_HOME" in block
assert "cuda-nvcc=12.4.131" in block
pathlib.Path(sys.argv[2]).write_text(block+"\n")
PY_CUDA_BLOCK
(
  set -Eeuo pipefail
  export CONDA_PREFIX="$TEMP/conda-env"
  mkdir -p "$CONDA_PREFIX/bin"
  cat > "$CONDA_PREFIX/bin/nvcc" <<'NVCC13'
#!/usr/bin/env bash
printf 'Cuda compilation tools, release 13.3, V13.3.73\n'
NVCC13
  chmod +x "$CONDA_PREFIX/bin/nvcc"
  unset CUDAARCHS_BACKUP
  conda() {
    if [[ "$1" == install ]]; then
      [[ "$-" != *u* ]] || { echo 'Conda install entered with nounset enabled' >&2; return 72; }
      printf '%s' "$CUDAARCHS_BACKUP" >/dev/null
      [[ "$*" == *'cuda-nvcc=12.4.131'* ]] || return 73
      cat > "$CONDA_PREFIX/bin/nvcc" <<'NVCC12'
#!/usr/bin/env bash
printf 'Cuda compilation tools, release 12.4, V12.4.131\n'
NVCC12
      chmod +x "$CONDA_PREFIX/bin/nvcc"
    elif [[ "$1" == activate ]]; then
      [[ "$-" != *u* ]] || { echo 'Conda activate entered with nounset enabled' >&2; return 74; }
      printf '%s' "$CUDAARCHS_BACKUP" >/dev/null
    else
      return 75
    fi
  }
  source "$TEMP/cuda-toolkit-block.sh"
  [[ "$-" == *u* ]] || { echo 'Nounset strict mode not restored' >&2; exit 76; }
  [[ "$("$CONDA_PREFIX/bin/nvcc" --version)" == *'release 12.4,'* ]] || exit 77
)
printf 'PASS: Conda hook nounset and CUDA 12.4 compiler pin mock regression\n'
