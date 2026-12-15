#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
# Some standalone fixtures load modules by filename; expose the sibling modules
# that are normally available when the Forge and TUI entry points execute.
export PYTHONPATH="$ROOT/forge:$ROOT/scripts${PYTHONPATH:+:$PYTHONPATH}"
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
if [[ "$*" == *"hf"*"auth login"* ]]; then
  [[ "$*" == *'trellis-forge/huggingface-cache'* ]] || {
    echo 'HF login used incorrect cache path' >&2; exit 72; }
  touch "$MOCK_REMOTE/hf-login-called"
  exit 0
fi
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
printf '%s\n' "${@: -1}" > "$MOCK_REMOTE/last-remote-command"
if [[ "${MOCK_ASSET_MODE:-0}" == 1 ]]; then
  mkdir -p "$p/assets" "$p/logs"
  printf 'mesh_1' > "$p/assets/asset-01.glb"
  printf 'mesh_2' > "$p/assets/asset-02.glb"
  printf 'archive' > "$p/asset_collection.zip"
else
  mkdir -p "$p/captures/testworld" "$p/worlds/testworld" "$p/logs"
fi
if [[ "${MOCK_ASSET_MODE:-0}" != 1 ]]; then
  if [[ "${MOCK_NO_SCREENSHOT:-0}" != 1 ]]; then printf 'PNG' > "$p/captures/testworld/screenshot.png"; fi
  printf 'video' > "$p/captures/testworld/playthrough.mp4"
  printf 'project' > "$p/worlds/testworld/project.godot"
  printf 'testworld\n' > "$p/WORLD_SLUG"
fi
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
MOCK_LAUNCH_COUNT=0
run() {
  MOCK_LAUNCH_COUNT=$((MOCK_LAUNCH_COUNT+1))
  # Distinct fixture prompts keep same-second runs separate without sleeps or
  # changing production run IDs. Explicit prompts in "$@" still take priority.
  bash "$REPO/scripts/run-everything.sh" --ssh tester@gpu.example.invalid \
    --out "$TEMP/results" --prompt "Launcher fixture $MOCK_LAUNCH_COUNT" "$@" \
    >/dev/null 2>"$TEMP/err.log"
}
run --dry-run
run --planner deterministic --quality draft --frames 2
run --hf-login --planner deterministic --quality draft --frames 6
[[ -f "$MOCK_REMOTE/hf-login-called" ]] || { echo 'Browser login not called through SSH' >&2; exit 1; }
[[ $(find "$TEMP/results" -name screenshot.png | wc -l) -eq 2 ]] || { echo 'Success output absent'; exit 1; }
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

# Low-memory settings must reach the worker even when high-memory options were
# supplied. The mock SSH executes no network or GPU code.
run --memory-profile 16gb --planner muse --quality ultra --muse-profile deep --frames 7
python3 - "$MOCK_REMOTE/last-remote-command" <<'PY_MEMORY_ARGS'
import pathlib,shlex,sys
command=shlex.split(pathlib.Path(sys.argv[1]).read_text())
args=command[command.index('--')+1:]
assert len(args)==14,args
assert (args[3],args[4],args[10],args[13])==('deterministic','draft','fast','16gb'),args
PY_MEMORY_ARGS
run --memory-profile 16gb --planner openai --quality ultra --frames 8
python3 - "$MOCK_REMOTE/last-remote-command" <<'PY_OPENAI_ARGS'
import pathlib,shlex,sys
command=shlex.split(pathlib.Path(sys.argv[1]).read_text())
args=command[command.index('--')+1:]
assert (args[3],args[4],args[13])==('openai','draft','16gb'),args
PY_OPENAI_ARGS
for mode in advanced agent review mechanic cycle; do
  if run --memory-profile 16gb --mode "$mode" --prompt existing-world --dry-run; then
    echo "16gb unexpectedly accepted $mode" >&2; exit 1
  else [[ $? == 2 ]] || exit 1; fi
done
if run --memory-profile invalid --dry-run; then
  echo 'Unknown memory profile accepted' >&2; exit 1
else [[ $? == 2 ]] || exit 1; fi
printf 'PASS: 16gb normalization, SSH propagation and unsupported workflow rejection\n'

# Regression: upstream setup must not use pip's isolated flash-attn build,
# and a previous failed run must not skip the extensions merely because
# trellis2/ exists in conda env list.
NODE="$ROOT/scripts/node-pipeline.sh"
FORGE="$ROOT/forge/trellis_forge.py"
grep -Fq "'flash-attn==2.7.3' --no-build-isolation" "$NODE"
grep -Fq "'flash-attn==2.7.3' --no-build-isolation" "$FORGE"
grep -Fq 'INSTALL_MARKER=' "$NODE"
grep -Fq "source ./setup.sh --basic" "$NODE"
grep -Fq "trellis_extension --nvdiffrast nvdiffrast" "$NODE"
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
block=s.split("  STAGE='cuda_toolkit'\n",1)[1].split("\n  STAGE='cuda_headers_preflight'",1)[0]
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

# Conda CUDA target-specific headers: test real installer block with fake nvcc.
python3 - "$NODE" "$TEMP/cuda-header-block.sh" <<'PY_HEADERS_BLOCK'
from pathlib import Path
import sys
script=Path(sys.argv[1]).read_text()
block=script.split("  STAGE='cuda_headers_preflight'\n",1)[1].split("\n  STAGE='cuda_libraries_preflight'",1)[0]
assert "targets/x86_64-linux/include" in block
assert "export CPATH=" in block
assert "cuda-cudart-dev=12.4.127" in block
assert 'nvcc" -ccbin "$CUDA_GCC" -E "$CUDA_PROBE"' in block
assert 'NVCC_CCBIN="$CUDA_GCC"' in block
assert 'CUDAHOSTCXX="$CUDA_GXX"' in block
assert 'CUDA_GCC_MAJOR=' in block
Path(sys.argv[2]).write_text(block+"\n")
PY_HEADERS_BLOCK
(
  set -Eeuo pipefail
  export WORK="$TEMP" CONDA_PREFIX="$TEMP/header-env" CUDA_HOME="$TEMP/header-env"
  mkdir -p "$CONDA_PREFIX/bin" "$CONDA_PREFIX/targets/x86_64-linux/include"
  cat > "$CONDA_PREFIX/bin/nvcc" <<'MOCK_NVCC_HEADER'
#!/usr/bin/env bash
set -euo pipefail
# CUDA 12.4 defaults to the incompatible Conda GCC 15 without -ccbin.
# The probe must explicitly bind the compiler, not merely set CC/CXX.
[[ "${1:-}" == '-ccbin' && "${2:-}" == "$CC" ]] || exit 31
[[ "${3:-}" == '-E' && "${5:-}" == '-o' ]] || exit 32
[[ "$(head -n 1 "$4")" == '#include <cuda_runtime.h>' ]] || exit 33
[[ -f "${CPATH%%:*}/cuda_runtime.h" ]] || exit 33
[[ "$CUDA_INC_PATH" == "${CPATH%%:*}" ]] || exit 34
MOCK_NVCC_HEADER
  chmod +x "$CONDA_PREFIX/bin/nvcc"
  cat > "$CONDA_PREFIX/bin/gcc-13" <<'MOCK_GCC'
#!/usr/bin/env bash
if [[ "${1:-}" == -dumpfullversion ]]; then echo 13.2.0; else exit 0; fi
MOCK_GCC
  cp "$CONDA_PREFIX/bin/gcc-13" "$CONDA_PREFIX/bin/g++-13"
  chmod +x "$CONDA_PREFIX/bin/gcc-13" "$CONDA_PREFIX/bin/g++-13"
  export PATH="$CONDA_PREFIX/bin:$PATH"
  conda() {
    if [[ "$1" == list ]]; then
      printf '[{"name":"cuda-cudart-dev","version":"12.4.127"}]\n'
    elif [[ "$1" == install ]]; then
      [[ "$-" != *u* ]] || { echo 'Conda invoked with nounset enabled' >&2; return 37; }
      [[ "$*" == *'cuda-cudart-dev=12.4.127'* ]] || return 38
      printf '/* CUDA 12.4 repair fixture */\n' > "$CONDA_PREFIX/targets/x86_64-linux/include/cuda_runtime.h"
    elif [[ "$1" == activate ]]; then
      [[ "$-" != *u* ]] || return 39
    else
      return 40
    fi
  }
  printf '/* mocked CUDA 12.4 dev header */\n' > "$CONDA_PREFIX/targets/x86_64-linux/include/cuda_runtime.h"
  source "$TEMP/cuda-header-block.sh"
  [[ "$CUDA_HEADERS" == "$CONDA_PREFIX/targets/x86_64-linux/include" ]] || exit 35
  [[ "$CC" == "$CONDA_PREFIX/bin/gcc-13" && "$CXX" == "$CONDA_PREFIX/bin/g++-13" ]] || exit 43
  [[ "$NVCC_CCBIN" == "$CC" && "$CUDAHOSTCXX" == "$CXX" ]] || exit 45
  printf '#include <cuda_runtime.h>\n' > "$TEMP/no-ccbin.cu"
  if "$CONDA_PREFIX/bin/nvcc" -E "$TEMP/no-ccbin.cu" -o /dev/null 2>/dev/null; then
    echo 'Mock nvcc unexpectedly accepted absent -ccbin' >&2; exit 46
  fi
  [[ ! -e "$TEMP"/cuda-header-probe.*.cu ]] || exit 36
  rm "$CUDA_HEADERS/cuda_runtime.h"
  unset CUDA_INC_PATH CPATH C_INCLUDE_PATH CPLUS_INCLUDE_PATH
  source "$TEMP/cuda-header-block.sh"
  [[ "$-" == *u* && -f "$CUDA_HEADERS/cuda_runtime.h" ]] || exit 40
)
printf 'PASS: CUDA header visibility, nvcc preflight, GCC selection and pinned repair mock\n'

# Verify resumption from an interrupted upstream extension clone, no network.
python3 - "$NODE" "$TEMP/reuse-extension.sh" <<'PY_EXTENSION_BLOCK'
from pathlib import Path
import sys
script=Path(sys.argv[1]).read_text()
body=script.split('  trellis_extension() {\n',1)[1].split('\n  trellis_extension --nvdiffrast',1)[0]
body=body.replace('"/tmp/extensions/$leaf"','"$TEMP/test-extensions/$leaf"')
assert 'remote get-url origin' in body
assert 'git -C "$location" status --porcelain --untracked-files=no' in body
assert '253ac4fcea7de5f396371124af597e6cc957bfae' in body
Path(sys.argv[2]).write_text('trellis_extension() {\n'+body+'\n')
PY_EXTENSION_BLOCK
(
  set -Eeuo pipefail
  export WORK="$TEMP" TEMP
  dir="$TEMP/test-extensions/nvdiffrec"
  mkdir -p "$dir" "$TEMP/source/TRELLIS.2"
  git -C "$dir" init -q
  git -C "$dir" config user.name 'Mock Repo'
  git -C "$dir" config user.email 'mock@example.invalid'
  git -C "$dir" remote add origin https://github.com/JeffreyXiang/nvdiffrec.git
  printf 'fixture\n' > "$dir/README.md"
  git -C "$dir" add README.md
  git -C "$dir" -c commit.gpgsign=false commit -qm fixture
  python() { printf '%s\n' "$*" >> "$TEMP/pip-calls"; }
  source "$TEMP/reuse-extension.sh"
  trellis_extension --nvdiffrec nvdiffrec https://github.com/JeffreyXiang/nvdiffrec.git
  grep -Fq -- "-m pip install $dir --no-build-isolation" "$TEMP/pip-calls"
  before="$(wc -l < "$TEMP/pip-calls")"
  git -C "$dir" remote set-url origin https://invalid.example/untrusted.git
  if trellis_extension --nvdiffrec nvdiffrec https://github.com/JeffreyXiang/nvdiffrec.git; then
    echo 'Untrusted existing extension origin was accepted' >&2; exit 41
  fi
  [[ "$(wc -l < "$TEMP/pip-calls")" == "$before" ]] || exit 42
)
printf 'PASS: Existing extension checkout origin verification and safe resume mock\n'

# CUDA 12.4 library package repair: mock mixed CUDA 13 headers and verify the
# worker checks package versions, repairs, and calls the C++ headers probe.
python3 - "$NODE" "$TEMP/cuda-lib-block.sh" <<'PY_LIB_BLOCK'
from pathlib import Path
import sys
script=Path(sys.argv[1]).read_text()
block=script.split("  STAGE='cuda_libraries_preflight'\n",1)[1].split("\n  STAGE='install_trellis_basic'",1)[0]
for required in ('libcublas=12.4.5.8','libcusolver-dev=11.6.1.9',
                 'libcusparse-dev=12.3.1.170','libcufft-dev=11.2.1.3',
                 'libcurand-dev=10.3.5.147','-fsyntax-only','cuda_libraries_headers_check'):
    assert required in block, required
Path(sys.argv[2]).write_text("  STAGE='cuda_libraries_preflight'\n"+block+"\n")
PY_LIB_BLOCK
(
  set -Eeuo pipefail
  export WORK="$TEMP" CONDA_PREFIX="$TEMP/header-env" CUDA_HOME="$TEMP/header-env"
  export CUDA_HEADERS="$CONDA_PREFIX/targets/x86_64-linux/include"
  export CUDA_GCC="$CONDA_PREFIX/bin/gcc-13" CUDA_GXX="$CONDA_PREFIX/bin/g++-13"
  export CC="$CUDA_GCC" CXX="$CUDA_GXX" PATH="$CONDA_PREFIX/bin:$PATH"
  export MOCK_CONDA_REPAIRED=0
  conda() {
    if [[ "$1" == list ]]; then
      if [[ "$MOCK_CONDA_REPAIRED" == 0 ]]; then
        printf '[{"name":"libcublas","version":"13.6.0.2"},{"name":"libcusolver-dev","version":"12.2.6.9"}]\n'
      else
        python3 - <<'PY_PACKAGES'
import json
p={"libcublas":"12.4.5.8","libcublas-dev":"12.4.5.8",
   "libcusolver":"11.6.1.9","libcusolver-dev":"11.6.1.9",
   "libcusparse":"12.3.1.170","libcusparse-dev":"12.3.1.170",
   "libcufft":"11.2.1.3","libcufft-dev":"11.2.1.3",
   "libcurand":"10.3.5.147","libcurand-dev":"10.3.5.147"}
print(json.dumps([{"name":k,"version":v} for k,v in p.items()]))
PY_PACKAGES
      fi
    elif [[ "$1" == install ]]; then
      [[ "$-" != *u* ]] || return 56
      [[ "$*" == *'libcublas=12.4.5.8'* && "$*" == *'libcusolver-dev=11.6.1.9'* ]] || return 57
      MOCK_CONDA_REPAIRED=1
    elif [[ "$1" == activate ]]; then
      [[ "$-" != *u* ]] || return 58
    else return 59; fi
  }
  cat > "$CONDA_PREFIX/bin/g++-13" <<'MOCK_CPP'
#!/usr/bin/env bash
set -euo pipefail
[[ "$*" == *'-fsyntax-only'* ]] || exit 60
p="${@: -1}"
grep -Fq '<cublas_v2.h>' "$p" || exit 61
grep -Fq '<cusolverDn.h>' "$p" || exit 62
MOCK_CPP
  chmod +x "$CONDA_PREFIX/bin/g++-13"
  source "$TEMP/cuda-lib-block.sh"
  [[ "$MOCK_CONDA_REPAIRED" == 1 ]] || exit 63
  [[ "$-" == *u* ]] || exit 64
  [[ ! -e "$TEMP"/cuda-libs-probe.*.cpp ]] || exit 65
)
printf 'PASS: CUDA 12.4 library version repair, C++ preflight and Conda hook mode mock\n'

# Gated-download preflight must check one small file with the active token
# and fail closed with a useful explanation, without leaking credentials.
python3 - "$NODE" "$TEMP/hf-check.py" <<'PY_HF_EXTRACT'
from pathlib import Path
import sys
s=Path(sys.argv[1]).read_text()
assert "STAGE='gated_model_access_preflight'" in s
block=s.split("python - <<'PY_HF_ACCESS'\n",1)[1].split('\nPY_HF_ACCESS',1)[0]
assert "filename='scheduler/scheduler_config.json', token=True" in block
assert 'sys.exit(9)' in block
Path(sys.argv[2]).write_text(block+'\n')
PY_HF_EXTRACT
mkdir -p "$TEMP/hfmock/huggingface_hub"
cat > "$TEMP/hfmock/huggingface_hub/__init__.py" <<'PY_HF_MOCK'
import os

def hf_hub_download(*,repo_id,filename,token):
    assert repo_id=='black-forest-labs/FLUX.1-schnell'
    assert filename=='scheduler/scheduler_config.json' and token is True
    if os.environ.get('MOCK_HF_GRANTED')=='1': return '/tmp/scheduler_config.json'
    raise PermissionError('Denied to fixture')
PY_HF_MOCK
if PYTHONPATH="$TEMP/hfmock" python3 "$TEMP/hf-check.py" >"$TEMP/hf-stdout" 2>"$TEMP/hf-stderr"; then
  echo 'Unauthorized HF access should be rejected' >&2; exit 1
else
  [[ $? -eq 9 ]] || exit 1
fi
grep -Fq 'FLUX.1-schnell requires Hugging Face authorization' "$TEMP/hf-stderr"
grep -Fq -- '--hf-login' "$TEMP/hf-stderr"
MOCK_HF_GRANTED=1 PYTHONPATH="$TEMP/hfmock" python3 "$TEMP/hf-check.py" >"$TEMP/hf-stdout"
grep -Fq 'gated-file access verified' "$TEMP/hf-stdout"
printf 'PASS: SSH browser login, gated-model preflight and no-token-output regression\n'

# Real local launcher paths for the new TUI and asset-pack delivery path.
python3 "$ROOT/scripts/trellis_tui.py" --check
bash -n "$ROOT/start.sh"
export MOCK_ASSET_MODE=1
run --mode assets --assets 2 --planner deterministic
[[ $(find "$TEMP/results" -name asset_collection.zip | wc -l) -eq 1 ]] || {
 echo 'Asset-only archive missing'; exit 1; }
unset MOCK_ASSET_MODE
printf 'PASS: TUI startup, custom asset-only archive and SSH-only transfer\n'

# Reject public node addresses in committed docs and launcher tests. Loopback
# and non-routable documentation addresses are allowed for test fixtures.
python3 - "$ROOT" <<'PY_PRIVACY'
import ipaddress,pathlib,re,sys
root=pathlib.Path(sys.argv[1]);paths=[root/'start.sh']
for folder in ('scripts','tests','docs'):
    paths.extend(p for p in (root/folder).rglob('*') if p.is_file() and p.suffix in {'.sh','.py','.md'})
for p in paths:
    if not p.exists():continue
    for line in p.read_text().splitlines():
        if not re.search(r'--ssh|ssh_target|remote_user|node address|node IP|remote host',line,re.I):continue
        for match in re.findall(r'(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])',line):
            if ipaddress.ip_address(match).is_global:
                raise SystemExit('Public GPU node address embedded in source: '+str(p))
print('PASS: repository TUI/docs/tests/launchers contain no public IPv4 addresses')
PY_PRIVACY

python3 "$ROOT/tests/test_llama_runtime.py"

# Regression: Hugging Face snapshot hidden dotfiles are real manifest members.
# Verifier must not reject .gitattributes or accept corrupt/extra model files.
python3 "$ROOT/tests/test-model-verification.py"

# Local TUI must allow human-confirmed SSH host trust on first connection;
# remote pipeline execution remains BatchMode=yes and never auto-accepts keys.
python3 "$ROOT/tests/test_ssh_first_contact.py"


# Regression: NVIDIA CUDA 12.4.1 Conda packages place headers in env/include.
# The worker should use them without reinstalling when dev=12.4.127.
python3 - "$NODE" "$TEMP/cuda-nvidia-headers.sh" <<'PY_NVIDIA_HEADER_EXTRACT'
from pathlib import Path
import sys
source=Path(sys.argv[1]).read_text()
section=source.split("  STAGE='cuda_headers_preflight'\n",1)[1].split('  # CUDA 12.4 supports GCC',1)[0]
assert '"$CUDA_HOME/include"' in section
assert '"$CONDA_PREFIX/targets/x86_64-linux/include"' in section
assert 'find_cuda_headers() {' in section
Path(sys.argv[2]).write_text(section+"\n")
PY_NVIDIA_HEADER_EXTRACT
(
  set -Eeuo pipefail
  export CONDA_PREFIX="$TEMP/nvidia-conda" CUDA_HOME="$TEMP/nvidia-conda"
  mkdir -p "$CONDA_PREFIX/include" "$CONDA_PREFIX/bin"
  printf '/* NVIDIA CUDA runtime header */\n' > "$CONDA_PREFIX/include/cuda_runtime.h"
  conda() {
    case "$1" in
      list) printf '[{"name":"cuda-cudart-dev","version":"12.4.127"}]\n';;
      *) echo 'Unexpected Conda reinstall when NVIDIA headers exist' >&2; return 78;;
    esac
  }
  source "$TEMP/cuda-nvidia-headers.sh"
  [[ "$CUDA_HEADERS" == "$CONDA_PREFIX/include" ]] || exit 79
  [[ "$CUDA_INC_PATH" == "$CONDA_PREFIX/include" ]] || exit 80
  [[ "${CPATH%%:*}" == "$CONDA_PREFIX/include" ]] || exit 81
)
printf 'PASS: NVIDIA CUDA 12.4 include layout reused without package reinstall\n'


# Regression: preserve model-download error output in ordinary node-side files.
python3 - "$NODE" "$TEMP/model-download-helper.sh" <<'PY_DOWNLOAD_HELPER'
from pathlib import Path
import sys
s=Path(sys.argv[1]).read_text()
body=s.split("run_model_download() {\n",1)[1].split("\nSTAGE='download_and_verify_weights'",1)[0]
Path(sys.argv[2]).write_text("run_model_download() {\n"+body)
PY_DOWNLOAD_HELPER
cat > "$TEMP/fake_model_download.py" <<'PY_DOWNLOAD_FIXTURE'
import os,sys,time
assert sys.stdin.read()==''
assert os.environ['PYTHONUNBUFFERED']=='1'
assert os.path.isfile('/proc/self/fd/1')
print('fixture download beginning',flush=True)
print('fixture progress and error diagnostics',file=sys.stderr,flush=True)
time.sleep(.2)
raise SystemExit(120 if 'bad' in sys.argv else 0)
PY_DOWNLOAD_FIXTURE
(
  set -Eeuo pipefail
  WORK="$TEMP/model-download-work"; RUN_ID='tx-fixture'; FORGE="$TEMP/fake_model_download.py"
  mkdir -p "$WORK/logs"
  source "$TEMP/model-download-helper.sh"
  run_model_download good > "$TEMP/download-good.out" 2>&1
  grep -Fq 'fixture progress and error diagnostics' "$WORK/logs/$RUN_ID-download-good.log"
  grep -Fq 'fixture download beginning' "$TEMP/download-good.out"
  grep -Fq 'download and verification command completed' "$TEMP/download-good.out"
  set +e
  run_model_download bad > "$TEMP/download-bad.out" 2>&1
  rc=$?
  set -e
  [[ $rc == 120 ]]
  grep -Fq 'fixture progress and error diagnostics' "$WORK/logs/$RUN_ID-download-bad.log"
  grep -Fq 'failed (exit 120)' "$TEMP/download-bad.out"
)
printf 'PASS: file-backed model download output, streaming, exit code and retained diagnostics\n'

# GPU-only Muse runtime, structured planning and DFlash regression tests
python3 "$ROOT/tests/test_muse_engine.py"

# Offline DINOv3 cache, fixed-hash and temporary local pipeline regression.
python3 "$ROOT/tests/test_dino_weights.py"
python3 "$ROOT/tests/test_dino_compat.py"

# Offline ONNX background model pins, real alpha contract and local-config adapter.
python3 "$ROOT/tests/test_background_removal.py"

# Render recovery contracts (synthetic fixtures).
python3 "$ROOT/tests/test_godot_recovery.py"

# Check advanced mode without starting a GPU job.
run --mode advanced --prompt neon-burnout-midnight-times-square --quality ultra --dry-run
python3 "$ROOT/tests/test_advanced_studio.py"

python3 "$ROOT/tests/test_history_vault.py"

# Muse Agent schema, mechanical hierarchy and persistent repair-budget contracts.
python3 "$ROOT/tests/test_agent_studio.py"
run --mode agent --prompt "An articulated motorcycle and a street lamp" --assets 5 --quality ultra --muse-profile deep --dry-run

python3 "$ROOT/tests/test_world_qa.py"
run --mode review --prompt neon-burnout-midnight-times-square-adv-ultra --frames 90 --dry-run

# Task-specific Muse prompt compiler, five planning agents and resume fixtures.
python3 "$ROOT/tests/test_prompt_compiler.py"

# Offline world-visual planning checkpoint and routing tests.
python3 "$ROOT/tests/test_world_prompt_studio.py"

# Independent advanced-role dossier planning and resume fixtures.
python3 "$ROOT/tests/test_advanced_prompt_studio.py"

# Model-authored nested prompt hierarchy and checkpoint tests.
python3 "$ROOT/tests/test_nested_prompt_studio.py"
