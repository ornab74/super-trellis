#!/usr/bin/env bash
# Local Colab setup only: reuse the reviewed node installer without SSH, model
# downloads or renderer setup, and keep Colab's Python kernel untouched.
set -Eeuo pipefail

COLAB_WORK="${TRELLIS_FORGE_HOME:-/content/trellis-forge}"
COLAB_CONDA="${TRELLIS_CONDA_BASE:-/content/trellis-miniforge}"
COLAB_DRY_RUN=0
while (($#)); do
  case "$1" in
    --home|--conda-base)
      (($#>=2)) || { echo "$1 needs a directory" >&2; exit 2; }
      if [[ "$1" == --home ]]; then COLAB_WORK="$2"; else COLAB_CONDA="$2"; fi
      shift 2;;
    --dry-run) COLAB_DRY_RUN=1; shift;;
    --help|-h)
      cat <<'HELP'
Usage: bash scripts/setup-colab.sh [--home DIR] [--conda-base DIR] [--dry-run]

Install the T4/16gb CUDA stack into a separate Miniforge Python 3.10 environment.
Default workspace: /content/trellis-forge
Default Miniforge: /content/trellis-miniforge
This compiles CUDA extensions and checks real GPU kernels. It downloads no model
weights, installs no Muse/Godot runtime, and does not change the Colab kernel.
The source checkout must be clean and its exact commit available on origin.
HELP
      exit 0;;
    *) echo "Unknown argument: $1" >&2; exit 2;;
  esac
done

COLAB_REPO="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
COLAB_COMMIT="$(git -C "$COLAB_REPO" rev-parse HEAD)"
[[ "$COLAB_COMMIT" =~ ^[0-9a-f]{40}$ || "$COLAB_COMMIT" =~ ^[0-9a-f]{64}$ ]] || exit 2
COLAB_WORK="$(python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).expanduser().absolute())' "$COLAB_WORK")"
COLAB_CONDA="$(python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).expanduser().absolute())' "$COLAB_CONDA")"
if ((COLAB_DRY_RUN)); then
  printf 'Colab setup only\nrepository=%s\nsource-commit=%s\nworkspace=%s\nconda-base=%s\nmemory-profile=16gb\n' \
    "$COLAB_REPO" "$COLAB_COMMIT" "$COLAB_WORK" "$COLAB_CONDA"
  exit 0
fi

export TRELLIS_FORGE_HOME="$COLAB_WORK" TRELLIS_REPO_DIR="$COLAB_REPO" TRELLIS_CONDA_BASE="$COLAB_CONDA"
export TRELLIS_MEMORY_PROFILE=16gb PYTHONNOUSERSITE=1
# Installation does not need credentials. Do not inherit Colab kernel packages
# into the dedicated interpreter through environment path overrides.
unset OPENAI_API_KEY HF_TOKEN PYTHONPATH PYTHONHOME VIRTUAL_ENV
COLAB_PROMPT='Colab T4 dependency setup'
COLAB_PROMPT64="$(printf '%s' "$COLAB_PROMPT" | base64 | tr -d '\n')"
COLAB_RUN_ID="tx-$(date -u +%Y%m%d-%H%M%S)-$(printf '%s' "$COLAB_PROMPT" | sha256sum | cut -c1-8)"
exec bash "$COLAB_REPO/scripts/node-pipeline.sh" "$COLAB_COMMIT" "$COLAB_RUN_ID" \
  "$COLAB_PROMPT64" deterministic draft 1 1 0 0 setup fast auto auto 16gb
