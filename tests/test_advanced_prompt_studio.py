import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "forge"))
import advanced_prompt_studio as studio


class Forge:
    @staticmethod
    def atomic_json(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    @staticmethod
    def read_json(path, ceiling=None):
        return json.loads(path.read_text())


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
        if schema["type"] == "object":
            if not isinstance(value, dict) or set(value) != set(schema["properties"]):
                raise ValueError("Object mismatch")
            for key, child in schema["properties"].items():
                self.check_schema(value[key], child)
        elif schema["type"] == "array":
            if not isinstance(value, list) or not schema["minItems"] <= len(value) <= schema["maxItems"]:
                raise ValueError("Array mismatch")
            for item in value:
                self.check_schema(item, schema["items"])
        else:
            if not isinstance(value, str) or ("enum" in schema and value not in schema["enum"]):
                raise ValueError("Enum mismatch")
            if not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", 999999):
                raise ValueError("String length mismatch")

    def request_json(self, policy, user, schema, **kwargs):
        data = json.loads(user)
        self.calls.append((data, kwargs["stage"]))
        text = "A detailed isolated visual with coherent construction, measured proportions and consistent material appearance."
        return {"role": data["asset"]["id"], "production_spec": text * 10,
            "prompt": text * 2, "review": "Inspect the reference, mesh and fit in the actual scene.",
            "interfaces": ["Match the existing reviewed fitting and assembly."],
            "acceptance_checks": ["Inspect shape", "Inspect material", "Verify orientation"],
            "deferred_requirements": []}


ROLES = {r: "One isolated object for " + r for r in studio.ROLE_TYPES if r not in ("asphalt", "sidewalk")}
SURFACES = {r: "One orthographic diffuse material for " + r for r in ("asphalt", "sidewalk")}
PROFILES = {r: [1024, 2048, 50000] for r in ROLES}


def prepare(world, engine, profile="deep", roles=ROLES):
    return studio.prepare(Forge, engine, world, {"brief": "Night motorcycle racing"},
        {"direction": "Coherent city"}, roles, SURFACES, quality="quality", profile=profile,
        generation_profiles=PROFILES)


class Tests(unittest.TestCase):
    def test_each_role_and_surface_is_separately_planned(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = Engine()
            result = prepare(Path(tmp), engine)
            self.assertEqual(len(result["assets"]), 12)
            self.assertEqual(len(engine.calls), 12)
            calls = {data["asset"]["id"]: (data, stage) for data, stage in engine.calls}
            self.assertEqual(calls["bike_wheel"][0]["asset"]["category"], "vehicle")
            self.assertEqual(calls["tower"][0]["asset"]["category"], "building")
            self.assertEqual(calls["asphalt"][0]["asset"]["kind"], "surface")
            self.assertEqual(calls["asphalt"][1], "advanced_surface_visual_asphalt")
            self.assertTrue(all(len(studio.compose_prompt((ROLES | SURFACES)[r["role"]], r["prompt"])) <= 1400 for r in result["assets"]))

    def test_same_inputs_reuse_every_dossier(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = Engine(); world = Path(tmp)
            first = prepare(world, engine)
            self.assertEqual(first, prepare(world, engine))
            self.assertEqual(len(engine.calls), 12)
            with self.assertRaises(RuntimeError):
                prepare(world, engine, profile="studio")

    def test_interrupted_pack_recovers_accepted_role(self):
        with tempfile.TemporaryDirectory() as tmp:
            world = Path(tmp); engine = Engine(); real = engine.request_json
            def fail_second(*args, **kwargs):
                if len(engine.calls) == 1:
                    raise RuntimeError("simulated interruption")
                return real(*args, **kwargs)
            engine.request_json = fail_second
            with self.assertRaises(RuntimeError):
                prepare(world, engine)
            engine.request_json = real
            self.assertEqual(len(prepare(world, engine)["assets"]), 12)
            self.assertEqual(len(engine.calls), 12)

    def test_invalid_role_is_not_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            world = Path(tmp); engine = Engine(); real = engine.request_json
            engine.request_json = lambda *a, **k: {**real(*a, **k), "role": "other"}
            with self.assertRaises(ValueError):
                prepare(world, engine)
            self.assertFalse((world / "advanced/role-dossiers/tower.json").exists())

    def test_fixed_roles_and_legacy_prompt_formula(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                prepare(Path(tmp), Engine(), roles={**ROLES, "extra": "No"})
        requirement = "Preserve the original requirement."
        brief = "long " * 400
        self.assertEqual(studio.compose_prompt(requirement, brief), (requirement + " " + brief)[:1400])


if __name__ == "__main__":
    unittest.main()
