"""Checkpoint lifetime and seeded equivalence tests; no GPU or TRELLIS weights.

Run the CPU cases with PyTorch and safetensors installed. Ordinary lightweight
test environments skip those cases explicitly; they still test path/profile
contracts. The CPU fixtures use real nn.Modules and safetensors files.
"""
from contextlib import redirect_stderr
import gc
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch
import weakref

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "forge"))
import memory_profile
import model_memory

try:
    import torch
    from safetensors.torch import load_file, save_file
except ImportError:
    torch = None


class StagingContractTests(unittest.TestCase):
    def test_checkpoint_paths_resolve_without_retrying_loading_failures(self):
        with tempfile.TemporaryDirectory() as folder:
            prefix = Path(folder) / "flow"
            prefix.with_suffix(".json").write_text("{}")
            prefix.with_suffix(".safetensors").write_bytes(b"fixture")
            self.assertEqual(model_memory.checkpoint_reference(folder, "flow"), str(prefix))
            self.assertEqual(model_memory.checkpoint_reference(folder, str(prefix)), str(prefix))
            self.assertEqual(model_memory.checkpoint_reference(folder, model_memory.EXTERNAL_CHECKPOINT),
                             model_memory.EXTERNAL_CHECKPOINT)
            prefix.with_suffix(".safetensors").unlink()
            with self.assertRaisesRegex(FileNotFoundError, "Incomplete"):
                model_memory.checkpoint_reference(folder, "flow")
            with self.assertRaisesRegex(FileNotFoundError, "missing"):
                model_memory.checkpoint_reference(folder, "missing")

    def test_staged_driver_cannot_replace_standard_profile_or_accept_eager_models(self):
        with patch.dict(os.environ, {"TRELLIS_MEMORY_PROFILE": "standard"}):
            with self.assertRaisesRegex(ValueError, "16gb"):
                model_memory.run_512(None, "unused", None, hardware={})
        with patch.dict(os.environ, {"TRELLIS_MEMORY_PROFILE": "16gb"}):
            for pipeline in (NS(models={"retained": object()}, low_vram=True, image_cond_model=object()),
                             NS(models={}, low_vram=False, image_cond_model=object()),
                             NS(models={}, low_vram=True, image_cond_model=None)):
                with self.subTest(pipeline=pipeline), self.assertRaisesRegex(ValueError, "fresh"):
                    model_memory.run_512(pipeline, "unused", None, hardware={})

    def test_host_rss_report_has_scope_without_claiming_a_memory_cap(self):
        report = model_memory.host_memory_stats()
        self.assertIn("excludes preprocessing subprocesses", report["scope"])
        if "peak_rss_gib" in report:
            self.assertGreater(report["peak_rss_gib"], 0)


if torch is not None:
    class SparseFixture:
        def __init__(self, feats, coords):
            self.feats, self.coords = feats, coords
            self.shape = torch.Size([1, feats.shape[-1]])
            self.spatial_shape = (32, 32, 32)
        def __iter__(self):
            yield self


    class MeshFixture:
        def __init__(self, vertices, faces):
            self.vertices, self.faces = vertices, faces
            self.filled = False
        def fill_holes(self):
            if self.filled:
                raise AssertionError("Mesh was filled twice")
            self.filled = True


    class CheckpointModel(torch.nn.Module):
        """Small mixed-precision weights with a constructor-only runtime buffer."""
        def __init__(self, name, events):
            super().__init__()
            self.name, self.events = name, events
            self.input_layer = torch.nn.Linear(4, 4)
            self.blocks = torch.nn.Sequential(torch.nn.Linear(4, 4))
            self.out_layer = torch.nn.Linear(4, 4)
            self.register_buffer("saved_buffer", torch.tensor([0.2]))
            self.register_buffer("runtime_buffer", torch.tensor([0.125]), persistent=False)
            self.resolution, self.in_channels, self.low_vram = 2, 2, False
            self.dtype = torch.bfloat16 if "flow_model" in name else torch.float16
            self.convert_to(self.dtype)
        def convert_to(self, dtype):
            self.dtype = dtype
            self.blocks.to(dtype=dtype)
        def cpu(self):
            self.events.append(("cpu_copy", self.name))
            return super().cpu()
        def set_resolution(self, resolution):
            self.resolution = resolution
        def forward(self, value, **kwargs):
            if self.training or torch.is_grad_enabled():
                raise AssertionError("Inference must run with eval() and no_grad()")
            if self.runtime_buffer.item() != 0.125:
                raise AssertionError("Constructor-only buffer was not preserved")
            if self.input_layer.weight.dtype != torch.float32 or self.out_layer.weight.dtype != torch.float32:
                raise AssertionError("FP32 model boundaries were changed")
            self.events.append(("forward", self.name, str(self.dtype)))
            scalar = self.blocks[0].weight.float().mean() + self.saved_buffer + self.runtime_buffer
            if self.name == "sparse_structure_decoder":
                result = torch.full((1, 1, 64, 64, 64), -1.)
                result[0, 0, 0, 0, 0] = value.mean().abs() + scalar.abs() + 1
                result[0, 0, 2, 2, 2] = value.mean().abs() + scalar.abs() + 1
                result[0, 0, 4, 4, 4] = value.mean().abs() + scalar.abs() + 1
                return result
            if self.name == "shape_slat_decoder":
                if self.resolution != 512 or not self.low_vram or not kwargs.get("return_subs"):
                    raise AssertionError("Native shape decoder settings were changed")
                mesh = MeshFixture(value.feats[:, :3] + scalar, torch.tensor([[0, 1, 2]], dtype=torch.int32))
                return [mesh], [value.coords.clone()]
            if self.name == "tex_slat_decoder":
                if not torch.equal(value.coords, kwargs["guide_subs"][0]):
                    raise AssertionError("Decoder subdivisions were not retained")
                return SparseFixture(torch.cat([value.feats, value.feats[:, :2]], -1) + scalar, value.coords)
            return value * (1 + scalar) + kwargs["cond"].mean()


    class EncoderFixture(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.weight = torch.nn.Parameter(torch.full((4,), 0.25))
            self.image_size = 512
        def forward(self, images):
            return images[0] * self.weight


    class SamplerFixture:
        def sample(self, model, noise, *, cond, neg_cond, **kwargs):
            if not torch.equal(neg_cond, torch.zeros_like(cond)):
                raise AssertionError("Negative conditioning changed")
            if kwargs["steps"] != 3 or not kwargs["verbose"]:
                raise AssertionError("Sampler settings changed")
            return NS(samples=model(noise, cond=cond))


    class PipelineFixture:
        """The original eager call order, with small CPU-only neural operations."""
        def __init__(self, references, models=None):
            self.models = {} if models is None else models
            for model in self.models.values():model.eval()
            self._pretrained_args = {"models": references}
            self.device = torch.device("cpu")
            self.low_vram = True
            self.image_cond_model = EncoderFixture().eval()
            self.encoder_ref = weakref.ref(self.image_cond_model)
            self.rembg_model = object()
            self.sparse_structure_sampler = SamplerFixture()
            self.sparse_structure_sampler_params = {"steps": 3}
            self.pbr_attr_layout = {"base_color": slice(0, 3), "alpha": slice(5, 6)}
            self.condition_refs = []
            self.expect_releases = False
        def preprocess_image(self, image):
            return image.clone()
        def get_cond(self, images, resolution):
            self.image_cond_model.image_size = resolution
            if self.low_vram:self.image_cond_model.to(self.device)
            cond = self.image_cond_model(images)
            if self.low_vram:self.image_cond_model.cpu()
            result = {"cond": cond, "neg_cond": torch.zeros_like(cond)}
            self.condition_refs = [weakref.ref(tensor) for tensor in result.values()]
            return result
        def sample_shape_slat(self, cond, model, coords):
            if self.low_vram:model.to(self.device)
            noise = torch.randn(coords.shape[0], 4).to(self.device)
            features = model(noise, **cond) * 1.5 + 0.2
            if self.low_vram:model.cpu()
            result = SparseFixture(features, coords)
            self.shape_ref = weakref.ref(result)
            return result
        def sample_tex_slat(self, cond, model, shape):
            if self.low_vram:model.to(self.device)
            noise = torch.randn(shape.coords.shape[0], 4).to(self.device)
            features = model(noise, **cond) + (shape.feats - 0.2) / 1.5
            if self.low_vram:model.cpu()
            result = SparseFixture(features, shape.coords)
            self.texture_ref = weakref.ref(result)
            return result
        def decode_shape_slat(self, shape, resolution):
            if self.expect_releases and any(ref() is not None for ref in self.condition_refs):
                raise AssertionError("Conditioning survived until decoding")
            model = self.models["shape_slat_decoder"]
            model.set_resolution(resolution)
            if self.low_vram:
                model.to(self.device)
                model.low_vram = True
            result = model(shape, return_subs=True)
            if self.low_vram:
                model.cpu()
                model.low_vram = False
            return result
        def decode_tex_slat(self, texture, subdivisions):
            if self.expect_releases and self.shape_ref() is not None:
                raise AssertionError("Shape latent survived its decoder")
            model = self.models["tex_slat_decoder"]
            if self.low_vram:model.to(self.device)
            decoded = model(texture, guide_subs=subdivisions)
            result = SparseFixture(decoded.feats * 0.5 + 0.5, decoded.coords)
            if self.low_vram:model.cpu()
            return result
        def eager_run(self, image, seed, mesh_factory):
            with torch.no_grad():
                image = self.preprocess_image(image)
                torch.manual_seed(seed)
                cond = self.get_cond([image], 512)
                flow = self.models["sparse_structure_flow_model"]
                noise = torch.randn(1, flow.in_channels, flow.resolution, flow.resolution, flow.resolution).to(self.device)
                if self.low_vram:flow.to(self.device)
                structure = self.sparse_structure_sampler.sample(
                    flow, noise, **cond, **self.sparse_structure_sampler_params,
                    verbose=True, tqdm_desc="Sampling sparse structure").samples
                if self.low_vram:flow.cpu()
                decoder = self.models["sparse_structure_decoder"]
                if self.low_vram:decoder.to(self.device)
                decoded = decoder(structure) > 0
                if self.low_vram:decoder.cpu()
                if decoded.shape[2] != 32:
                    ratio = decoded.shape[2] // 32
                    decoded = torch.nn.functional.max_pool3d(decoded.float(), ratio, ratio, 0) > 0.5
                coords = torch.argwhere(decoded)[:, [0, 2, 3, 4]].int()
                shape = self.sample_shape_slat(cond, self.models["shape_slat_flow_model_512"], coords)
                texture = self.sample_tex_slat(cond, self.models["tex_slat_flow_model_512"], shape)
                meshes, subdivisions = self.decode_shape_slat(shape, 512)
                voxels = self.decode_tex_slat(texture, subdivisions)
                result = []
                for mesh, voxel in zip(meshes, voxels):
                    mesh.fill_holes()
                    result.append(mesh_factory(mesh.vertices, mesh.faces, origin=[-0.5, -0.5, -0.5],
                        voxel_size=1 / 512, coords=voxel.coords[:, 1:], attrs=voxel.feats,
                        voxel_shape=torch.Size([*voxel.shape, *voxel.spatial_shape]), layout=self.pbr_attr_layout))
                return result


@unittest.skipUnless(torch is not None, "CPU Torch and safetensors are required for actual checkpoint lifecycle tests")
class TorchStagingTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {"TRELLIS_MEMORY_PROFILE": "16gb"})
        environment.start()
        self.addCleanup(environment.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.events, self.refs, self.tensor_refs = [], [], []
        self.loads = []
        self.references = {name: "ckpts/" + name for name in model_memory.MODEL_ORDER}
        (self.root / "ckpts").mkdir()
        torch.manual_seed(123)
        for name, reference in self.references.items():
            model = CheckpointModel(name, [])
            (self.root / (reference + ".json")).write_text(json.dumps({"name": name}))
            save_file(model.state_dict(), self.root / (reference + ".safetensors"))
        self.image = torch.tensor([0.1, 0.3, 0.6, 0.9])

    def loader(self, path):
        # This intentionally follows upstream from_pretrained: initialize the
        # real module, then copy the safetensors state into its native layout.
        name = json.loads(Path(path + ".json").read_text())["name"]
        self.loads.append(name)
        model = CheckpointModel(name, self.events)
        model.load_state_dict(load_file(path + ".safetensors"), strict=False)
        self.refs.append(weakref.ref(model))
        self.tensor_refs.extend(weakref.ref(value) for value in model.parameters())
        return model

    @staticmethod
    def mesh_factory(vertices, faces, **kwargs):
        return NS(vertices=vertices, faces=faces, **kwargs)

    def run_staged(self, pipeline, *, seed=42, hardware=None, loader=None, mesh_factory=None):
        with redirect_stderr(io.StringIO()):
            return model_memory.run_512(pipeline, self.root, self.image, seed=seed,
                hardware=hardware if hardware is not None else {"native_bfloat16": True},
                torch_module=torch, model_loader=loader or self.loader,
                mesh_factory=mesh_factory or self.mesh_factory)

    def test_real_safetensors_staged_result_and_rng_match_eager_execution(self):
        for turing in (False, True):
            for seed in (7, 42):
                with self.subTest(turing=turing, seed=seed):
                    models = {name: self.loader(str(self.root / ref)) for name, ref in self.references.items()}
                    eager = PipelineFixture(self.references, models)
                    hardware = {"native_bfloat16": not turing}
                    memory_profile.apply_trellis_precision(eager, torch, hardware)
                    expected = eager.eager_run(self.image, seed, self.mesh_factory)[0]
                    expected_rng = torch.random.get_rng_state().clone()
                    del eager, models
                    gc.collect()
                    staged = PipelineFixture(self.references)
                    staged.expect_releases = True
                    result, receipt = self.run_staged(staged, seed=seed, hardware=hardware)
                    actual = result[0]
                    for name in ("vertices", "faces", "attrs", "coords"):
                        torch.testing.assert_close(getattr(actual, name), getattr(expected, name), rtol=0, atol=0)
                    self.assertTrue(torch.equal(torch.random.get_rng_state(), expected_rng))
                    self.assertEqual(actual.voxel_shape, expected.voxel_shape)
                    self.assertEqual(actual.layout, expected.layout)
                    self.assertEqual(actual.voxel_size, 1 / 512)
                    self.assertEqual(receipt["max_resident_generation_models"], 1)
                    self.assertEqual(hardware["converted_flow_models"],
                        [name for name in model_memory.MODEL_ORDER if "flow_model" in name] if turing else [])

    def test_previous_models_and_parameter_storage_owners_die_before_next_load(self):
        pipeline = PipelineFixture(self.references)
        pipeline.expect_releases = True
        def loader(path):
            gc.collect()
            self.assertIsNone(pipeline.encoder_ref())
            self.assertTrue(all(ref() is None for ref in self.refs))
            self.assertTrue(all(ref() is None for ref in self.tensor_refs))
            return self.loader(path)
        def final_mesh(vertices, faces, **kwargs):
            self.assertIsNone(pipeline.shape_ref())
            self.assertIsNone(pipeline.texture_ref())
            self.assertTrue(all(ref() is None for ref in self.refs))
            return self.mesh_factory(vertices, faces, **kwargs)
        _, record = self.run_staged(pipeline, loader=loader, mesh_factory=final_mesh)
        self.assertEqual(self.loads, list(model_memory.MODEL_ORDER))
        self.assertEqual(pipeline.models, {})
        self.assertIsNone(pipeline.image_cond_model)
        self.assertIsNone(pipeline.rembg_model)
        self.assertTrue(pipeline.low_vram)
        self.assertFalse(any(event[0] == "cpu_copy" for event in self.events))
        self.assertTrue(all(ref() is None for ref in self.tensor_refs))
        self.assertTrue(all(row["parameter_buffer_bytes"] > 0 for row in record["completed_stages"]))
        self.assertTrue(all(row["status"] == "completed" for row in record["completed_stages"]))

    def test_loader_failure_does_not_retry_or_continue_and_disposes_pipeline(self):
        pipeline = PipelineFixture(self.references)
        calls = []
        def loader(path):
            calls.append(path)
            if len(calls) == 3:
                raise RuntimeError("simulated checkpoint loading failure")
            return self.loader(path)
        with self.assertRaisesRegex(RuntimeError, "checkpoint loading failure"):
            self.run_staged(pipeline, loader=loader)
        self.assertEqual(len(calls), 3)
        self.assertEqual(pipeline.models, {})
        self.assertIsNone(pipeline.image_cond_model)
        self.assertTrue(pipeline.low_vram)
        gc.collect()
        self.assertTrue(all(ref() is None for ref in self.refs))

    def test_missing_late_checkpoint_fails_before_sampling_and_releases_encoder(self):
        pipeline = PipelineFixture(self.references)
        final_reference = self.references[model_memory.MODEL_ORDER[-1]]
        (self.root / (final_reference + ".safetensors")).unlink()
        rng = torch.random.get_rng_state().clone()
        with self.assertRaisesRegex(FileNotFoundError, "Incomplete"):
            self.run_staged(pipeline)
        self.assertEqual(self.loads, [])
        self.assertIsNone(pipeline.encoder_ref())
        self.assertIsNone(pipeline.image_cond_model)
        self.assertTrue(torch.equal(torch.random.get_rng_state(), rng))

    def test_decoder_failure_stops_before_export_and_releases_pipeline_ownership(self):
        pipeline = PipelineFixture(self.references)
        def broken_decode(*args):
            raise RuntimeError("simulated decoder failure")
        pipeline.decode_shape_slat = broken_decode
        with self.assertRaisesRegex(RuntimeError, "decoder failure"):
            self.run_staged(pipeline)
        self.assertEqual(self.loads, list(model_memory.MODEL_ORDER[:5]))
        self.assertEqual(pipeline.models, {})
        self.assertIsNone(pipeline.image_cond_model)
        self.assertTrue(pipeline.low_vram)


if __name__ == "__main__":
    unittest.main()
