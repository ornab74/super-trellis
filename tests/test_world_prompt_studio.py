import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "forge"))
import world_prompt_studio as w


class Forge:
    @staticmethod
    def atomic_json(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")

    @staticmethod
    def read_json(path, ceiling=None):
        return json.loads(path.read_text(encoding="utf-8"))


class Engine:
    def __init__(self):
        self.calls = []

    @staticmethod
    def obj(properties):
        return {"type": "object", "properties": properties}

    @staticmethod
    def enum(values):
        return {"type": "string", "enum": values}

    @staticmethod
    def string(maximum, minimum):
        return {"type": "string", "maxLength": maximum, "minLength": minimum}

    @staticmethod
    def array(items, minimum, maximum):
        return {"type": "array", "items": items, "minItems": minimum, "maxItems": maximum}

    def check_schema(self, value, schema):
        kind = schema["type"]
        if kind == "object":
            if not isinstance(value, dict) or set(value) != set(schema["properties"]):
                raise ValueError("Object schema mismatch")
            for key, item in schema["properties"].items():
                self.check_schema(value[key], item)
        elif kind == "array":
            if not isinstance(value, list) or not schema["minItems"] <= len(value) <= schema["maxItems"]:
                raise ValueError("Array schema mismatch")
            for item in value:
                self.check_schema(item, schema["items"])
        elif kind == "string":
            if not isinstance(value, str) or ("enum" in schema and value not in schema["enum"]):
                raise ValueError("Enum or string mismatch")
            if not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", 999999):
                raise ValueError("String length mismatch")

    def request_json(self, policy, user, schema, **kwargs):
        context = json.loads(user)
        self.calls.append((context, kwargs["stage"]))
        row = context["asset"]
        text = "A coherent isolated reference with accurate dimensions, consistent material, plausible geometry and neutral lighting."
        return {"id": row["id"], "production_spec": text * 20,
            "conditioning_prompt": text + " " + row["label"],
            "component_requirements": ["Plan actual component attachment interfaces."],
            "interaction_requirements": [], "acceptance_checks": ["Inspect geometry", "Check orientation", "Review material finish"],
            "deferred_requirements": ["No independently animated parts are implemented by this dossier."]}


COMPILER = SimpleNamespace(VERSION="fixture", KEYWORDS={
    "vehicle": r"\b(?:motorcycle|car)\b", "person": r"\b(?:person|npc)\b",
    "animal": r"\b(?:orca|whale|dragon)\b", "building": r"\b(?:building|tower)\b"})
PLAN = {"game_title": "Deep Ocean", "world_style": "coastal", "genre": "exploration"}
ENTITIES = [{"id": "player_asset", "label": "Orca", "controller": "character",
    "size": [2, 3, 8], "capabilities": ["move"], "asset_prompt": "A complete adult orca"},
    {"id": "menu_portal", "label": "Research tower", "controller": "static",
    "size": [5, 6, 5], "capabilities": ["inspect"], "asset_prompt": "A research tower"}]
MENU = [{"role": "portal", "asset_prompt": "Ocean-inspired entrance sculpture"}]


class WorldDossierTests(unittest.TestCase):
    def test_routes_actual_subject_and_preserves_namespaces(self):
        rows = w.requests(ENTITIES, MENU, COMPILER)
        self.assertEqual([r["id"] for r in rows], ["entity_player_asset", "entity_menu_portal", "menu_portal"])
        self.assertEqual([r["category"] for r in rows], ["animal", "building", "other"])

    def test_plans_selected_visuals_and_reuses_identical_checkpoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            world = Path(tmp); engine = Engine()
            first = w.prepare(Forge, engine, COMPILER, world, "Orca exploration", PLAN, ENTITIES, MENU, quality="ultra", profile="deep")
            self.assertEqual(len(engine.calls), 3)
            self.assertEqual(set(first["entity_prompts"]), {"player_asset", "menu_portal"})
            self.assertEqual(set(first["menu_prompts"]), {"portal"})
            self.assertTrue((world / first["index"]).is_file())
            self.assertEqual(first, w.prepare(Forge, engine, COMPILER, world, "Orca exploration", PLAN, ENTITIES, MENU, quality="ultra", profile="deep"))
            self.assertEqual(len(engine.calls), 3)
            second = w.prepare(Forge, engine, COMPILER, world, "Winter ocean", PLAN, ENTITIES, MENU, quality="ultra", profile="deep")
            self.assertNotEqual(first["index"], second["index"])
            self.assertEqual(len(engine.calls), 6)

    def test_provided_image_skips_unused_generation_dossier(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = Engine()
            result = w.prepare(Forge, engine, COMPILER, Path(tmp), "Ocean", PLAN, ENTITIES, MENU,
                quality="quality", profile="studio", first_reference=True)
            self.assertNotIn("player_asset", result["entity_prompts"])
            self.assertEqual(result["dossiers"][0]["source"], "provided_image")
            self.assertEqual(len(engine.calls), 2)

    def test_duplicate_and_unsafe_identifiers_are_rejected(self):
        with self.assertRaises(ValueError):
            w.requests([ENTITIES[0], ENTITIES[0]], MENU, COMPILER)
        with self.assertRaises(ValueError):
            w.requests([{**ENTITIES[0], "id": "../escape"}], MENU, COMPILER)

    def test_invalid_dossier_is_not_checkpointed(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = Engine()
            engine.request_json = lambda *a, **k: {"id": "wrong"}
            with self.assertRaises(ValueError):
                w.prepare(Forge, engine, COMPILER, Path(tmp), "Ocean", PLAN, ENTITIES, [], quality="ultra", profile="deep")
            self.assertFalse(list(Path(tmp).rglob("*.json")))


if __name__ == "__main__":
    unittest.main()
