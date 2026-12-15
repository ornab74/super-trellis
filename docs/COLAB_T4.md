# Google Colab: T4 + GPT-6.3 Astra

[Open super_trellis_colab_t4.ipynb in Colab](https://colab.research.google.com/github/ornab74/super-trellis/blob/codex/16gb-vram-profile/notebooks/super_trellis_colab_t4.ipynb)

This notebook moves planning to **OpenAI GPT-6.3 Astra** and runs a reduced
TRELLIS.2 pipeline on one NVIDIA T4. It does not download or start Muse Glimmer.
The verified API model identifier is **`gpt-6.3-astra`**.

**Validation status:** offline tests cover the integration, profile propagation,
response validation, and T4-specific configuration. A full Colab/T4 model run
has not been executed in the development environment. The notebook runs real
CUDA compatibility checks before downloading the large model snapshots and
records memory telemetry during generation. Compatibility checks do not prove
that every asset will fit in VRAM.

## Start here

1. Open the notebook and select **Runtime → Change runtime type → T4 GPU**.
2. Add **`OPENAI_API_KEY`** to Colab Secrets and allow notebook access. The
   notebook reads it without putting the key in its source, command arguments,
   saved outputs, or result archive. A private `getpass` fallback is available.
3. Keep `OPENAI_MODEL` set to **`gpt-6.3-astra`**, or explicitly select another
   compatible API model you can access. The metadata check fails clearly if
   the key/model is unavailable; there is no silent model substitution.
4. Start with **one uploaded reference image**. This skips FLUX downloads and
   text-to-image model loading. Run the cells in order.
5. Download the generated GLB, generation receipt, and result archive before
   the Colab runtime is reset.

OpenAI API usage is billed separately from a ChatGPT subscription. The asset
brief uses one bounded Responses request. Optional world creation uses one
layout request and one gameplay-blueprint request. No nested Muse prompt tree,
automatic API retry loop, or local LLM server is started.

## What runs where

| Component | Execution | Purpose |
| --- | --- | --- |
| GPT-6.3 Astra | OpenAI API | Asset brief, or initial world layout and gameplay blueprint |
| Reference upload | Colab | Supplies the image used to condition TRELLIS |
| Optional FLUX.1-schnell | Colab CPU + T4 | Makes a reference image from the Astra-authored prompt |
| Background removal | Colab CPU | Prepares a usable alpha mask |
| DINO + TRELLIS.2 | T4, with staged CPU weights | Generates one mesh at a time using the `512` pipeline |
| GLB export | Colab CPU + CUDA extensions | Produces 1K textures and a target of at most 100,000 triangles |

An Astra text brief does not edit an uploaded image. TRELLIS uses the actual
reference image as its conditioning input. If you choose optional FLUX, the
brief's `reference_prompt` is used to create that reference first.

The optional world output is an editable Godot project. Interactive Godot
playback belongs on a machine with a working graphics environment; the
notebook does not claim that a Colab browser is a complete Godot game runtime.
Agent Studio, advanced builds, visual repair, and production refinement are
outside this reduced workflow.

## T4 settings

The T4 uses the older Turing architecture. Reducing texture size alone does
not fix the original newer-GPU attention and precision defaults. The notebook
installer and inference workers select:

- **xFormers for both dense and sparse TRELLIS attention.** The pinned sparse
  implementation does not support selecting SDPA by an environment variable.
- **FP16 flow computation on T4**, using each model's native conversion method
  to preserve its FP32 boundary layers. Native BF16 computation is retained
  on newer supported GPUs.
- **Triton 3.2.0** with the pinned PyTorch 2.6.0/CUDA 12.4 stack, and native
  extension builds targeting the T4's SM 7.5 architecture.
- **512 geometry, 1024 textures, one sample, CPU masking**, and no extra
  remeshing pass. Unused 1024-resolution flow weights are not loaded.
- **14,500 MiB visible total memory and 14,000 MiB free** before inference.
  The lower total threshold accommodates the roughly 15,109 MiB reported by
  real T4 devices; no ECC settings are changed.

The installer uses an isolated Python/Conda environment and invokes it from
the notebook. It does not replace the running Colab kernel's PyTorch install.
Use `scripts/setup-colab.sh` through the notebook for this setup. The legacy
`install-trellis` CLI command retains its original installer and is not the
T4 setup entry point.

## System RAM still matters

**16 GB VRAM and Colab system RAM are separate limits.** The notebook displays
both. The reduced pipeline still has approximately 11 GB of stored model and
DINO weights before loading copies, Python, tensors, and other overhead. A
typical approximately 12 GB Colab RAM allocation is marginal even when using
an uploaded image. A **high-RAM Colab runtime is recommended**; no minimum host
RAM has been established by an actual run here.

Optional FLUX requires substantially more host RAM. **64 GB system RAM is
recommended** for that path. It uses sequential CPU offload, FP32 text encoding
on the CPU for T4, then FP16 denoising and tiled decoding. This saves VRAM at
the cost of RAM and time. Keep image upload selected on constrained Colab
runtimes. FLUX access may also require a Hugging Face account, accepted model
terms, and an `HF_TOKEN` secret; no model terms are accepted automatically.

If the Colab runtime is terminated for host RAM use, changing the texture size
does not solve that host-memory problem. Choose a high-RAM runtime or provide
a reference image to avoid the additional FLUX workload.

## API behavior and saved evidence

The adapter uses the **Responses API**, strict JSON schemas, and local schema
and gameplay validation. It sends text briefs/plans to OpenAI; uploaded
reference images are not sent by this adapter. Requests use `store=false`,
fixed low reasoning effort, and a bounded completion budget. This is a request
setting, not a claim about every aspect of account data retention.

An incomplete response, refusal, invalid plan, missing model, unavailable key,
or quota error stops that stage. API failures are not silently replaced by
deterministic plans. Receipts retain the requested/reported model, response ID,
token usage, input hash, and validated final proposal, without credentials or
reasoning content.

Mesh receipts record the actual geometry/texture settings, GPU capability,
attention backend, precision conversions, output hash, and PyTorch peak
allocated/reserved memory. Native extensions and other processes can allocate
memory outside those counters. For device-wide data, use periodic `nvidia-smi`
sampling as described in the [16 GB guide](16GB_VRAM.md); it can still miss
brief spikes. This remains an
experimental 16 GB configuration until a complete generation **and export**
succeed on the target card.

## References

- [OpenAI GPT-6.3 Astra model](https://developers.openai.com/api/docs/models/gpt-6.3-astra)
- [OpenAI structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
- [OpenAI API quickstart and billing distinction](https://developers.openai.com/api/docs/quickstart)
- [NVIDIA T4 sample showing 15,109 MiB](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/1.17.3/sample-workload.html)
- [Official TRELLIS.2 requirements](https://github.com/microsoft/TRELLIS.2)
- [TRELLIS.2 weights](https://huggingface.co/microsoft/TRELLIS.2-4B/tree/main/ckpts)
- [TRELLIS image weights used by the sparse structure stage](https://huggingface.co/microsoft/TRELLIS-image-large/tree/main/ckpts)
- [Diffusers FLUX memory and Turing precision guidance](https://huggingface.co/docs/diffusers/v0.36.0/en/api/pipelines/flux)
