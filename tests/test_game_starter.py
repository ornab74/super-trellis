"""Portable package/input tests. Actual Godot smoke evidence is separate."""
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "forge"))
import game_starter as game


def fixture(path, **changes):
    document = {"asset": {"version": "2.0"}, "meshes": [{"primitives": []}],
                "skins": [{"joints": [0, 1]}], "animations": [{"name": "walk"}]}
    document.update(changes)
    raw = json.dumps(document).encode()
    raw += b" "*((-len(raw)) % 4)
    path.write_bytes(struct.pack("<4sIIII", b"glTF", 2, 20+len(raw), len(raw), 0x4E4F534A)+raw)
    return path


class GameStarterTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = fixture(self.root/"character.glb")

    def test_inspection_reports_skin_and_animation_metadata(self):
        record = game.inspect_glb(self.source)
        self.assertEqual(record["joint_count"], 2)
        self.assertEqual(record["animations"], ["walk"])
        self.assertEqual(record["sha256"], game.sha256(self.source))

    def test_external_resources_are_rejected_before_project_creation(self):
        for kind in ("buffers", "images"):
            fixture(self.source, **{kind: [{"uri": "https://example.com/asset.bin"}]})
            with self.assertRaisesRegex(ValueError, "external resources"):
                game.create_project(input_glb=self.source, output_root=self.root/"out")
            self.assertFalse((self.root/"out").exists())

    def test_static_unskinned_or_unanimated_assets_fail_early(self):
        for key in ("skins", "animations", "meshes"):
            fixture(self.source, **{key: []})
            with self.assertRaisesRegex(ValueError, "skinned animated"):
                game.inspect_glb(self.source)

    def test_broken_container_is_rejected(self):
        raw = self.source.read_bytes()
        for corrupted in (raw[:-1], b"NOTG"+raw[4:], raw[:4]+struct.pack("<I", 1)+raw[8:]):
            self.source.write_bytes(corrupted)
            with self.assertRaises(ValueError):
                game.inspect_glb(self.source)

    def test_package_preserves_source_and_does_not_claim_runtime_validation(self):
        before = self.source.read_bytes()
        result = game.create_project(input_glb=self.source, output_root=self.root/"out", title='A "quoted" title')
        manifest = json.loads(Path(result["manifest"]).read_text())
        self.assertEqual(result["validation"]["status"], "not_run")
        self.assertEqual(self.source.read_bytes(), before)
        project = Path(result["project"]).parent
        self.assertEqual((project/"assets/character.glb").read_bytes(), before)
        self.assertEqual(json.loads((project/"character_config.json").read_text())["title"], 'A "quoted" title')
        for name, info in manifest["files"].items():
            self.assertEqual(game.sha256(project/name), info["sha256"])
        with zipfile.ZipFile(result["archive"]) as archive:
            self.assertIn("godot/project.godot", archive.namelist())
            self.assertIn("godot/manifest.json", archive.namelist())
            self.assertFalse(any(".godot/" in name for name in archive.namelist()))
            self.assertEqual(archive.read("godot/assets/character.glb"), before)

    def test_repeated_export_keeps_distinct_projects(self):
        first = game.create_project(input_glb=self.source, output_root=self.root/"out")
        second = game.create_project(input_glb=self.source, output_root=self.root/"out")
        self.assertNotEqual(first["job_dir"], second["job_dir"])
        self.assertTrue(Path(first["archive"]).exists())


if __name__ == "__main__":
    unittest.main()
