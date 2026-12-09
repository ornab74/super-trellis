# Muse Glimmer GPU-only planner

This upgrade requires the existing SHA-256 pinned llama.cpp b12821 Linux CUDA executable and the locked Muse target GGUF. It automatically installs the separate official CUDA 12.8 shared-library bundle from the same release and the official DFlash GGUF at the target's locked Hugging Face revision. Both artifacts are hash-pinned. Existing FLUX/TRELLIS/Muse target weights and the TRELLIS CUDA 12.4 environment are preserved.

- GPU backend dependencies and enumerated CUDA devices are checked before launch. The target and draft explicitly use the enumerated GPU with all layers offloaded, flash attention, one slot, 32K context, and four draft tokens. The process must answer health checks and itself allocate at least 12,000 MiB of GPU memory. No silent CPU fallback is permitted.
- Planning uses distinct district/world and gameplay/asset passes, 4096 and 8192 initial completion budgets, bounded reasoning, up to three attempts, mandatory local schema and semantic validation, and actual returned timing metrics. The blueprint describes a coherent primary actor, nearby static interactables, attainable objectives, collision dimensions and single-object neural asset prompts. It does not imply new unsupported mechanics. A JSON-object fallback still requires schema validation.
- The default draft length can be adjusted through TRELLIS_MUSE_DRAFT_TOKENS (1..15). The first launch may need about 2.22 GB of additional downloads, plus extracted CUDA libraries. Existing verified models are reused.
- Runtime library release: https://github.com/ggml-org/llama.cpp/releases/tag/b12821
- Run the normal TUI with skip setup enabled only on an already provisioned node. Inspect logs/muse-preflight.log, logs/muse-serve.log, GPU allocation, and planning timing metrics. No actual token/s target is promised. Nine offline tests exercise archive extraction, launch parameters, GPU accounting, reasoning-only retries and JSON validation. Real GPU and Godot integration require on-node validation.

No server address or credentials are stored in this patch.
