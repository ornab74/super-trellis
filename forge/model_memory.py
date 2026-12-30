"""One-checkpoint-at-a-time execution for the pinned TRELLIS.2 512 pipeline.

Native ``low_vram`` retains every inactive model on the CPU. This driver keeps
the upstream constructors, checkpoint loader, samplers, normalization and
decoders, but drops each model after its final use. It is intentionally limited
to one 512 sample and a fresh pipeline whose generation models were not eagerly
loaded. No global loader patch, quantization or meta-device conversion is used.

The two small split phases below mirror ``sample_sparse_structure`` and
``decode_latent`` at upstream commit 75fbf0183001ed9876c8dbb35de6b68552ee08bd.
Splitting them avoids retaining a previous model or unneeded latent tensors
while the next stage runs. This reduces model residency; it is not a guarantee
about full-process host RAM or CUDA peak memory.
"""
from __future__ import annotations

from contextlib import contextmanager
import gc
from pathlib import Path
import sys
import time
from types import SimpleNamespace

import memory_profile

MODEL_ORDER = (
    "sparse_structure_flow_model", "sparse_structure_decoder",
    "shape_slat_flow_model_512", "tex_slat_flow_model_512",
    "shape_slat_decoder", "tex_slat_decoder",
)
EXTERNAL_CHECKPOINT = "microsoft/TRELLIS-image-large/ckpts/ss_dec_conv3d_16l8_fp16"


def checkpoint_reference(model_dir, reference):
    """Choose the local checkpoint or the existing upstream SS dependency.

    Decide before loading, rather than retrying a failed local load as a remote
    model request (which would also retry OOM or invalid-checkpoint failures).
    """
    if not isinstance(reference, str) or not reference or len(reference) > 1024:
        raise ValueError("Invalid staged TRELLIS checkpoint reference")
    prefix = Path(model_dir) / reference
    config = Path(str(prefix) + ".json")
    weights = Path(str(prefix) + ".safetensors")
    if config.is_file() and weights.is_file():
        return str(prefix)
    if config.exists() or weights.exists():
        raise FileNotFoundError("Incomplete staged checkpoint: " + reference)
    if reference == EXTERNAL_CHECKPOINT:
        return reference
    raise FileNotFoundError("Required staged checkpoint is missing: " + reference)


def _release(torch):
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def host_memory_stats():
    """Return a real process high-water mark where the OS documents its units."""
    result = {"scope": "Peak RSS of this inference process; excludes preprocessing subprocesses and other processes"}
    try:
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    except (ImportError, OSError, ValueError):
        return result
    if sys.platform.startswith("linux"):
        result["peak_rss_gib"] = round(peak * 1024 / 1024**3, 3)
    elif sys.platform == "darwin":
        result["peak_rss_gib"] = round(peak / 1024**3, 3)
    return result


class _ModelStages:
    def __init__(self, pipeline, model_dir, torch, hardware, loader):
        self.pipeline = pipeline
        self.model_dir = Path(model_dir)
        self.torch = torch
        self.hardware = hardware
        self.loader = loader
        self.records = []
        self.max_resident = 0
        args = getattr(pipeline, "_pretrained_args", {})
        references = args.get("models")
        if not isinstance(references, dict) or any(key not in references for key in MODEL_ORDER):
            raise ValueError("The staged pipeline requires all six pinned 512 checkpoint references")
        # Resolve all local paths before the first sampling operation. A missing
        # later checkpoint must not waste earlier GPU stages.
        self.references = {key: checkpoint_reference(self.model_dir, references[key]) for key in MODEL_ORDER}

    @contextmanager
    def use(self, name):
        if self.pipeline.models or self.pipeline.image_cond_model is not None:
            raise RuntimeError("A previous model is still resident before staged loading")
        torch = self.torch
        model = None
        previous_offload = self.pipeline.low_vram
        record = {"name": name, "status": "loading"}
        self.records.append(record)
        started = time.monotonic()
        print("[memory] Loading stage " + name, file=sys.stderr, flush=True)
        try:
            # Constructors initialize CPU weights and consume CPU RNG. Upstream
            # constructs all models before run() seeds sampling; deferred loads
            # must not change the seeded noise sequence between sampler stages.
            with torch.random.fork_rng(devices=[]):
                model = self.loader(self.references[name])
            model.eval()
            converted = memory_profile.apply_trellis_precision(
                SimpleNamespace(models={name: model}), torch, self.hardware)
            self.hardware.setdefault("converted_flow_models", []).extend(converted)
            record["parameter_buffer_bytes"] = sum(
                tensor.numel() * tensor.element_size()
                for tensor in (*model.parameters(), *model.buffers()))
            model.to(self.pipeline.device)
            if name == "shape_slat_decoder":
                # Preserve the decoder flag used by the native low_vram path.
                model.low_vram = True
            self.pipeline.models[name] = model
            self.max_resident = max(self.max_resident, len(self.pipeline.models))
            # The active model is already on the correct device. Skip upstream
            # .cpu() copies: this model will be destroyed, not retained on CPU.
            self.pipeline.low_vram = False
            record["status"] = "running"
            yield
            record["status"] = "completed"
        except BaseException:
            record["status"] = "failed"
            raise
        finally:
            self.pipeline.low_vram = previous_offload
            self.pipeline.models.pop(name, None)
            del model
            _release(torch)
            record["elapsed_seconds"] = round(time.monotonic() - started, 3)


def _conditioning(pipeline, image, torch):
    previous_offload = pipeline.low_vram
    try:
        pipeline.image_cond_model.to(pipeline.device)
        pipeline.low_vram = False
        return pipeline.get_cond([image], 512)
    finally:
        pipeline.low_vram = previous_offload
        pipeline.image_cond_model = None
        pipeline.rembg_model = None
        _release(torch)


def _structure_latent(pipeline, cond, torch):
    model = pipeline.models["sparse_structure_flow_model"]
    resolution = model.resolution
    noise = torch.randn(1, model.in_channels, resolution, resolution, resolution).to(pipeline.device)
    return pipeline.sparse_structure_sampler.sample(
        model, noise, **cond, **pipeline.sparse_structure_sampler_params,
        verbose=True, tqdm_desc="Sampling sparse structure",
    ).samples


def _structure_coords(pipeline, latent, torch):
    decoded = pipeline.models["sparse_structure_decoder"](latent) > 0
    # The upstream pure-512 path samples a 32^3 sparse structure.
    if decoded.shape[2] != 32:
        ratio = decoded.shape[2] // 32
        decoded = torch.nn.functional.max_pool3d(decoded.float(), ratio, ratio, 0) > 0.5
    return torch.argwhere(decoded)[:, [0, 2, 3, 4]].int()


def _mesh_output(pipeline, meshes, voxels, torch, mesh_factory):
    result = []
    for mesh, voxel in zip(meshes, voxels):
        mesh.fill_holes()
        result.append(mesh_factory(
            mesh.vertices, mesh.faces, origin=[-0.5, -0.5, -0.5],
            voxel_size=1 / 512, coords=voxel.coords[:, 1:], attrs=voxel.feats,
            voxel_shape=torch.Size([*voxel.shape, *voxel.spatial_shape]),
            layout=pipeline.pbr_attr_layout,
        ))
    return result


def run_512(pipeline, model_dir, image, *, seed=42, hardware,
            torch_module=None, model_loader=None, mesh_factory=None):
    """Run one image through an initially empty 512 pipeline, then dispose it.

    The upstream subclass must set ``model_names_to_load = []`` at construction.
    DINO is loaded by the ordinary upstream pipeline initializer, used once and
    released before the first generation model. Dependency parameters permit
    real CPU Torch lifecycle tests without installing CUDA-only extensions.
    """
    if memory_profile.selected_profile() != "16gb":
        raise ValueError("Staged checkpoint loading is only enabled in the 16gb profile")
    if pipeline.models or not pipeline.low_vram or pipeline.image_cond_model is None:
        raise ValueError("Staged loading requires a fresh low_vram pipeline with no eager generation models")
    if torch_module is None:
        import torch as torch_module
    if model_loader is None:
        from trellis2.models import from_pretrained as model_loader
    if mesh_factory is None:
        from trellis2.representations import MeshWithVoxel as mesh_factory
    torch = torch_module
    hardware["converted_flow_models"] = []
    try:
        stages = _ModelStages(pipeline, model_dir, torch, hardware, model_loader)
        with torch.no_grad():
            image = pipeline.preprocess_image(image)
            torch.manual_seed(seed)
            cond = _conditioning(pipeline, image, torch)
            del image
            with stages.use("sparse_structure_flow_model"):
                structure = _structure_latent(pipeline, cond, torch)
            with stages.use("sparse_structure_decoder"):
                coords = _structure_coords(pipeline, structure, torch)
            del structure
            with stages.use("shape_slat_flow_model_512"):
                shape = pipeline.sample_shape_slat(
                    cond, pipeline.models["shape_slat_flow_model_512"], coords)
            del coords
            with stages.use("tex_slat_flow_model_512"):
                texture = pipeline.sample_tex_slat(
                    cond, pipeline.models["tex_slat_flow_model_512"], shape)
            # Sampling conditioning is not needed during either decoder or the
            # subsequent mesh/BVH work. Do not retain it as upstream run() does.
            del cond
            with stages.use("shape_slat_decoder"):
                meshes, subdivisions = pipeline.decode_shape_slat(shape, 512)
            del shape
            with stages.use("tex_slat_decoder"):
                voxels = pipeline.decode_tex_slat(texture, subdivisions)
            del texture, subdivisions
            _release(torch)
            result = _mesh_output(pipeline, meshes, voxels, torch, mesh_factory)
        receipt = {"strategy": "staged_512", "checkpoint_loader": "upstream_unmodified",
                   "max_resident_generation_models": stages.max_resident,
                   "image_encoder_released_before_generation": True,
                   "completed_stages": stages.records,
                   "host_memory": host_memory_stats(),
                   "limitation": "Model residency reduced; largest checkpoint construction and decoder/export peaks remain workload dependent"}
        return result, receipt
    finally:
        pipeline.models.clear()
        pipeline.image_cond_model = None
        pipeline.rembg_model = None
        pipeline.low_vram = True
        _release(torch)
