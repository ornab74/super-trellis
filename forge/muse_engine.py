"""GPU-only Muse Glimmer DFlash runtime and bounded structured game planning."""
from __future__ import annotations
import hashlib
import json
import math
import os
from pathlib import Path
import posixpath
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import prompt_compiler
import nested_prompt_studio
import quantum_entropy

CUDA_ARCHIVE = "cudart-llama-b12821-bin-ubuntu-cuda-12.8-x64.tar.gz"
CUDA_URL = "https://github.com/ggml-org/llama.cpp/releases/download/b12821/" + CUDA_ARCHIVE
CUDA_SHA256 = "166d2bf56c88ce057e47ed32c55c55eea2a33c5791ea177f4475f995a7c5f099"
DRAFT_NAME = "dflash-Muse-Glimmer-30B-Q4_K_M.gguf"
DRAFT_SHA256 = "b2e808bf656086fe86bd0d0bd990f01d33e377537a07c02d45371517c8b264ef"
CUDA_REQUIRED = {"libcudart.so.12", "libcublas.so.12", "libcublasLt.so.12"}
MODEL_ALIAS = "Muse-Glimmer-30B"

# Existing jobs retain the tested fast profile. Larger profiles are opt-in.
PROFILES = {
    "fast": {"context":32768,"thinking":2048,"strength":"medium","initial":0,"maximum":16000},
    "studio": {"context":65536,"thinking":8192,"strength":"high","initial":16384,"maximum":32768},
    "deep": {"context":131072,"thinking":24576,"strength":"xhigh","initial":32768,"maximum":49152},
}
VISION_FILE = "mmproj-Muse-Glimmer-30B-Q4_K_M.gguf"
VISION_REVISION = "43c7eadd41352a299ea8e0a36b3157978dd63596"
VISION_SHA256 = "f48b452316f9b213758e8659444029b961a24a07f99a1abb2a9f88b06f7c00c6"
VISION_BYTES = 1400328928

def prepare_vision(root, checked_stream):
    folder=root/"models"/"muse-perception"
    folder.mkdir(parents=True,exist_ok=True)
    projector=folder/VISION_FILE
    if projector.is_symlink():raise ValueError("Unexpected projector symlink")
    if not projector.exists():
        print("[Muse] Downloading pinned official perception encoder (1.40 GB)",flush=True)
        url="https://huggingface.co/meta-models/Muse-Glimmer-30B-GGUF/resolve/"+VISION_REVISION+"/"+VISION_FILE
        checked_stream(url,projector,VISION_SHA256,VISION_BYTES)
    if not projector.is_file() or projector.stat().st_size!=VISION_BYTES or digest(projector)!=VISION_SHA256:
        raise RuntimeError("Muse perception encoder failed pinned SHA-256 verification")
    (folder/"vision.lock.json").write_text(json.dumps({"revision":VISION_REVISION,"sha256":VISION_SHA256,"bytes":VISION_BYTES,"file":VISION_FILE},indent=2)+"\n")
    return projector

def image_content(user, images):
    import base64,io
    from PIL import Image
    if len(images)>4:raise ValueError("At most four local images per visual request")
    parts=[{"type":"text","text":user}]
    for path in images:
        path=Path(path)
        if not path.is_file() or path.is_symlink() or path.stat().st_size>32*1024**2:
            raise ValueError("Invalid local review image")
        with Image.open(path) as src:
            im=src.convert("RGB")
            im.thumbnail((1152,1152))
            output=io.BytesIO()
            im.save(output,format="JPEG",quality=90)
        parts.append({"type":"image_url","image_url":{"url":"data:image/jpeg;base64,"+base64.b64encode(output.getvalue()).decode("ascii")}})
    return parts



def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def extract_cuda(archive: Path, dest: Path):
    """Flatten only shared libraries; resolve links inside the pinned archive."""
    with tarfile.open(archive, "r:gz") as tar:
        members = {posixpath.normpath(m.name): m for m in tar.getmembers()}
        chosen = {}
        for name, member in members.items():
            leaf = posixpath.basename(name)
            if not re.fullmatch(r"lib[A-Za-z0-9_+.-]+\.so(?:\.[0-9]+)*", leaf):
                continue
            if leaf == "libcuda.so" or leaf.startswith(("libcuda.so.", "libnvidia-")):
                continue  # Never shadow the real installed NVIDIA driver.
            if name.startswith(("/", "../")) or leaf in chosen:
                raise RuntimeError("Unsafe or duplicate CUDA archive member: " + leaf)
            chosen[leaf] = name
        if not CUDA_REQUIRED.issubset(chosen):
            raise RuntimeError("CUDA 12.8 bundle lacks required SONAMEs: " + str(sorted(CUDA_REQUIRED - chosen.keys())))
        resolved = {}
        for leaf, name in chosen.items():
            seen = set()
            while True:
                if name in seen or name not in members or name.startswith(("/", "../")):
                    raise RuntimeError("Unsafe CUDA archive link: " + leaf)
                seen.add(name)
                m = members[name]
                if m.isfile():
                    resolved[leaf] = name
                    break
                if not (m.issym() or m.islnk()) or m.linkname.startswith("/"):
                    raise RuntimeError("Unsupported CUDA archive entry: " + leaf)
                name = posixpath.normpath(posixpath.join(posixpath.dirname(name), m.linkname) if m.issym() else m.linkname)
        dest.mkdir(parents=True, exist_ok=True)
        first = {}
        hashes = {}
        for leaf, name in sorted(resolved.items(), key=lambda item: members[item[1]].offset_data):
            path = dest / leaf
            if name in first:
                os.link(first[name], path)
            else:
                with tar.extractfile(members[name]) as inp, path.open("xb") as out:
                    shutil.copyfileobj(inp, out)
                first[name] = path
                hashes[name] = digest(path)
        return {leaf: hashes[name] for leaf, name in resolved.items()}


def prepare_cuda(root: Path, checked_stream):
    tools = root / "tools"
    tools.mkdir(parents=True, exist_ok=True)
    dest = tools / "llama-cuda12.8-libs"
    receipt = dest / "runtime.json"
    if dest.is_symlink():
        raise RuntimeError("Refusing symlinked llama CUDA library directory")
    if receipt.is_file() and not receipt.is_symlink():
        try:
            old = json.loads(receipt.read_text())
            files = old["files"]
            if (old["archive_sha256"] == CUDA_SHA256 and CUDA_REQUIRED.issubset(files)
                    and all(Path(n).name == n and (dest/n).is_file() and not (dest/n).is_symlink()
                            and digest(dest/n) == h for n, h in files.items())):
                print("[Muse] Verified cached CUDA 12.8 runtime libraries", flush=True)
                return dest
        except (KeyError, ValueError, OSError, TypeError):
            pass
    archive = tools / CUDA_ARCHIVE
    if not archive.exists():
        print("[Muse] Downloading pinned CUDA 12.8 runtime bundle (~594 MB)", flush=True)
        checked_stream(CUDA_URL, archive, CUDA_SHA256, 1024**3)
    if archive.is_symlink() or digest(archive) != CUDA_SHA256:
        raise RuntimeError("Muse CUDA library archive failed SHA-256 verification")
    with tempfile.TemporaryDirectory(prefix="muse-cuda-", dir=tools) as tmp:
        staged = Path(tmp) / "libs"
        files = extract_cuda(archive, staged)
        (staged / "runtime.json").write_text(json.dumps({"archive_sha256": CUDA_SHA256, "files": files}, indent=2) + "\n")
        if dest.exists():
            shutil.rmtree(dest)
        os.replace(staged, dest)
    print("[Muse] Installed and hash-locked isolated CUDA 12.8 libraries", flush=True)
    return dest


def prepare_draft(root: Path, repo: str, target_lock: dict):
    revision = target_lock.get("revision", "")
    if target_lock.get("repo") != repo or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise RuntimeError("Muse target model revision is not locked")
    folder = root / "models" / "muse-dflash"
    folder.mkdir(parents=True, exist_ok=True)
    draft = folder / DRAFT_NAME
    if not draft.exists():
        from huggingface_hub import hf_hub_download
        print("[Muse] Downloading official DFlash draft (~1.63 GB) at the target's pinned revision", flush=True)
        hf_hub_download(repo_id=repo, filename=DRAFT_NAME, revision=revision, local_dir=str(folder))
    if draft.is_symlink() or not draft.is_file() or digest(draft) != DRAFT_SHA256:
        raise RuntimeError("DFlash draft SHA-256 differs from the published pin; refusing inference")
    (folder / "draft.lock.json").write_text(json.dumps({"repo": repo, "revision": revision, "file": DRAFT_NAME, "sha256": DRAFT_SHA256}, indent=2) + "\n")
    return draft


def runtime_environment(tool: Path, cuda: Path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("LLAMA_ARG_")}
    env.pop("GGML_BACKEND_PATH", None)
    env["LD_LIBRARY_PATH"] = os.pathsep.join((str(cuda), str(tool.parent)))
    env["GGML_CUDA_PDL"] = "0"  # Hopper compatibility from the prior workstation.
    return env


def require_cuda_device(tool: Path, env: dict, log: Path):
    plugins = sorted(tool.parent.glob("libggml-cuda.so*"))
    if not plugins:
        raise RuntimeError("Pinned llama.cpp distribution has no CUDA backend plugin")
    with log.open("w") as out:
        for binary in (tool, plugins[0]):
            p = subprocess.run(["ldd", str(binary)], env=env, capture_output=True, text=True, timeout=30)
            combined = p.stdout + p.stderr
            out.write(combined + "\n")
            if p.returncode or "not found" in combined:
                raise RuntimeError("Muse CUDA dependency resolution failed; see " + str(log))
        p = subprocess.run([str(tool), "--list-devices"], cwd=tool.parent, env=env, capture_output=True, text=True, timeout=45)
        combined = p.stdout + p.stderr
        out.write(combined + "\n")
    devices = re.findall(r"(?m)^\s*(CUDA\d+)\s*:", combined)
    if p.returncode or not devices:
        raise RuntimeError("llama.cpp enumerated no CUDA device; CPU fallback prohibited. See " + str(log))
    print("[Muse] CUDA device confirmed: " + devices[0], flush=True)
    return devices[0]


def server_arguments(tool: Path, model: Path, draft: Path|None, device: str, port: int,
                     *, profile="fast", projector: Path|None=None):
    selected=PROFILES[profile]
    count=int(os.environ.get("TRELLIS_MUSE_DRAFT_TOKENS","4"))
    if not 1<=count<=15:raise ValueError("TRELLIS_MUSE_DRAFT_TOKENS must be 1..15")
    args=[str(tool),"-m",str(model),"--alias",MODEL_ALIAS,"--host","127.0.0.1","--port",str(port),
          "--device",device,"-ngl","99","-fa","on","-c",str(selected["context"]),"-np","1",
          "-b","4096","-ub","1024","--jinja","--chat-template-kwargs",
          json.dumps({"reasoning_strength":"low" if profile=="fast" else selected["strength"]}),
          "--reasoning-budget",str(selected["thinking"]),"--no-reasoning-preserve"]
    # Keep proven text-only DFlash; vision uses the projector without speculative
    # decoding until this combination has been qualified on the pinned runtime.
    if projector is not None:
        args+=["--mmproj",str(projector)]
    else:
        if draft is None:raise ValueError("Pinned text drafter required")
        args+=["-md",str(draft),"--spec-draft-device",device,"-ngld","99",
               "--spec-type","draft-dflash","--spec-draft-n-max",str(count)]
    return args


def pid_gpu_mib(pid: int):
    p = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,used_gpu_memory", "--format=csv,noheader,nounits"],
                       capture_output=True, text=True, timeout=15)
    if p.returncode:
        raise RuntimeError("Cannot verify Muse PID GPU allocation with nvidia-smi")
    total = 0
    for row in p.stdout.splitlines():
        fields = [x.strip() for x in row.split(",")]
        if len(fields) == 2 and fields[0] == str(pid) and fields[1].isdigit():
            total += int(fields[1])
    return total


def wait_ready(child, port: int, log: Path, timeout: int = 240, *, dflash=True):
    end = time.monotonic() + timeout
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    while time.monotonic() < end:
        if child.poll() is not None:
            raise RuntimeError("Muse exited during GPU startup; see " + str(log))
        try:
            with opener.open(f"http://127.0.0.1:{port}/health", timeout=2) as r:
                healthy = r.status == 200 and json.loads(r.read(65536)).get("status") == "ok"
        except (OSError, ValueError, urllib.error.URLError):
            healthy = False
        if healthy:
            memory = pid_gpu_mib(child.pid)
            if memory < 12000:
                raise RuntimeError(f"Muse PID {child.pid} allocated only {memory} MiB GPU memory; refusing CPU or mostly-CPU planning. See {log}")
            if child.poll() is not None:
                raise RuntimeError("Muse exited after reporting readiness")
            print(f"[Muse] GPU verified: PID {child.pid}, {memory} MiB. DFlash requested={dflash}; readiness OK.", flush=True)
            return memory
        time.sleep(2)
    raise RuntimeError("Muse did not become healthy within the startup limit; see " + str(log))


def obj(props):
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def string(maximum, minimum=1, **extra):
    return {"type": "string", "minLength": minimum, "maxLength": maximum, **extra}


def enum(values):
    return {"type": "string", "enum": sorted(values)}


def array(items, lo, hi):
    return {"type": "array", "items": items, "minItems": lo, "maxItems": hi}


def number(lo, hi, kind="number"):
    return {"type": kind, "minimum": lo, "maximum": hi}


PLAN_SCHEMA = obj({"genre": enum(["racing", "action", "exploration"]),
    "world_style": enum(["neon_city", "industrial", "coastal", "forest"]),
    "weather": enum(["rain", "clear", "fog"]), "buildings_per_block": number(2, 10, "integer"),
    "blocks_radius": number(1, 5, "integer"), "cell_size_m": number(48, 160, "integer"),
    "mission": string(120), "vehicle": string(120), "game_title": string(120), "seed": number(0, 2147483647, "integer")})
PLAN_POLICY = """You are the lead creative director and technical level designer for Trellis Forge, a bounded Godot 3D prototype compiler. Translate the user's brief into a distinctive, coherent playable world, not generic filler. Preserve the requested protagonist, vehicle, era, visual identity, weather and player fantasy. Choose the closest supported genre and world style, not invented engine options. Design one readable gameplay loop with a compelling immediate goal and a navigable route; keep the mission concise and attainable with the runtime's existing interactions. Use metric cells: enough space for streets or traversal, plausible building density, a bounded starting district and a deterministic seed. Weather and atmosphere must match the brief. The game title should be memorable and specific. The vehicle field names the actual hero subject (or avatar for a non-vehicle game). Distinguish fictional inspiration from verified geographic reconstruction. Output exactly one final JSON object matching the supplied schema, no tools, commentary, markdown, executable code, file paths or URLs. Reasoning may remain internal to the model; reserve sufficient tokens for the final JSON."""

INTERACTIONS = ["open", "collect", "pick_up", "talk", "activate", "operate", "toggle", "use", "inspect", "damage", "repair"]
OBJECTIVES = INTERACTIONS + ["reach", "burnout", "shoot", "attack"]


def blueprint_schema(caps, controllers):
    entity = obj({"id": string(48, pattern="^[a-z][a-z0-9_]*$"), "label": string(120),
        "controller": enum(controllers), "capabilities": array(enum(caps), 1, 12),
        "spawn": array(number(-3000, 3000), 3, 3), "size": array(number(.15, 30), 3, 3),
        "visual_scale": array(number(.01, 150), 3, 3), "asset_prompt": string(1250, 25),
        "description": string(200), "dialogue": string(200, 0),
        "controllable": {"type": "boolean"}, "collidable": {"type": "boolean"}})
    return obj({"title": string(160), "entities": array(entity, 3, 12),
        "objectives": array(obj({"action": enum(OBJECTIVES), "target": string(48, 0), "description": string(140)}), 2, 5)})


BLUEPRINT_POLICY = """Act as a senior gameplay systems designer, environment artist, physics integrator and neural asset art director. Produce a specific small playable vertical slice from the user's brief and validated district plan. Design a coherent spatial experience rather than a list of random props: a clear start, meaningful nearby interactions, then movement toward a payoff. The existing Godot compiler is deterministic and does not execute generated scripts. Keep all positions in meters, Y up, objects grounded (aircraft may start above ground), distinct and within the starting district; leave traversable streets clear. Each object needs plausible collision dimensions [width,height,depth], a positive visual scale, and a stable lower-case ID. Include exactly one primary controllable actor, id player_asset, with the correct vehicle/aircraft/watercraft/character controller, usable movement capabilities and start near the center street. Other objects should be static interactables unless truly needed. Prioritize the first two important props with IDs a_... and b_... so the default 3-asset GPU budget generates the hero and high-value props first. A single neural asset is an isolated object, not an entire scene. Give every asset_prompt 25-1250 characters describing silhouette, construction, materials, palette, distinctive details, real-world scale, full visible subject, and clean three-quarter studio framing; no captions, watermarks, scenery, or multi-object collage. Specify short descriptions and dialogue only when meaningful. COLLIDER LIMIT: every size component MUST be between 0.15 and 30 meters, inclusive. Large district skyscrapers belong to the cell generator, not individual collidable props; use a bounded entrance, sign, kiosk, or facade fragment for a landmark. A travel-distance objective MUST have target equal to the empty string, not a landmark ID. For example {"action":"reach","target":"","description":"Drive through the district to the next distance checkpoint"}. The runtime checks total distance > 55 times the one-based objective index. Use ONLY the allowed capability and controller enums. Do not promise skeletal rigging, advanced physics, damage simulation, swimming or other unsupported mechanics. Design 2-5 ordered objectives that the existing runtime can actually trigger: reach is cumulative travel distance, target empty; burnout requires a vehicle with burnout capability; attack/shoot require a controllable actor with the matching capability and a damageable static target. Other objectives use nearby static interaction targets with matching capabilities. The engine chooses the first matching action in this order: open, collect, pick_up, talk, activate, operate, toggle, use, inspect, damage, repair. Ensure that choice matches the objective, rather than asking the player to perform an unreachable action. Never fabricate real-world maps. Return one final JSON object conforming to the schema; no tools, scripts, paths, URLs, markdown, or prose outside JSON."""


def check_schema(value, schema, path="$"):
    kind = schema["type"]
    ok = {"object": isinstance(value, dict), "array": isinstance(value, list), "string": isinstance(value, str),
          "boolean": type(value) is bool, "integer": type(value) is int,
          "number": type(value) is int or (type(value) is float and math.isfinite(value))}[kind]
    if not ok:
        raise ValueError(path + " must be " + kind)
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError(path + " uses an unsupported choice")
    if kind == "object":
        props = schema["properties"]
        if set(schema["required"]) - value.keys() or (not schema.get("additionalProperties", True) and value.keys() - props.keys()):
            raise ValueError(path + " has missing or unexpected fields")
        for key, child in value.items():
            if key in props:
                check_schema(child, props[key], path + "." + key)
    elif kind == "array":
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", 10000):
            raise ValueError(path + " has wrong item count")
        for i, child in enumerate(value):
            check_schema(child, schema["items"], f"{path}[{i}]")
    elif kind == "string":
        if not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", 100000):
            raise ValueError(path + " has wrong string length")
        if "pattern" in schema and not re.fullmatch(schema["pattern"], value):
            raise ValueError(path + " has an invalid identifier")
    elif kind in ("number", "integer") and not schema.get("minimum", -math.inf) <= value <= schema.get("maximum", math.inf):
        raise ValueError(path + " is outside supported bounds")


def blueprint_semantics(data):
    entities = data["entities"]
    ids = {e["id"]: e for e in entities}
    if len(ids) != len(entities):
        raise ValueError("Entity IDs must be unique")
    heroes = [e for e in entities if e["controllable"]]
    if len(heroes) != 1 or heroes[0]["id"] != "player_asset" or heroes[0]["controller"] == "static":
        raise ValueError("One primary controllable player_asset with a non-static controller is required")
    hero = heroes[0]
    for e in entities:
        if not e["controllable"] and e["controller"] != "static":
            raise ValueError("Non-controllable entities must use the static controller")
        if len(set(e["capabilities"])) != len(e["capabilities"]):
            raise ValueError("Duplicate capabilities")
    for goal in data["objectives"]:
        action, target = goal["action"], goal["target"]
        if action == "reach":
            if target:
                raise ValueError("Travel-distance reach objective must use an empty target")
        elif action == "burnout":
            if hero["controller"] != "vehicle" or "burnout" not in hero["capabilities"] or target not in ("", hero["id"]):
                raise ValueError("Burnout requires the playable vehicle and its capability")
        else:
            prop = ids.get(target)
            if not prop or prop["controller"] != "static":
                raise ValueError("Objective target must be an existing static object")
            if action in ("shoot", "attack"):
                if action not in hero["capabilities"] or "damage" not in prop["capabilities"]:
                    raise ValueError("Combat objective lacks actor action or target damage capability")
            elif next((a for a in INTERACTIONS if a in prop["capabilities"]), None) != action:
                raise ValueError("Objective does not match the runtime interaction priority")
    return data


def repair_blueprint(data):
    """Repair only well-typed, recoverable differences from the engine contract.

    This is not a substitute for schema and semantic validation. The input is
    preserved; unknown capabilities, missing objects, malformed vectors and
    unreasonable/controllable actor dimensions must still fail validation.
    """
    from copy import deepcopy
    result = deepcopy(data)
    repairs = []
    if not isinstance(result, dict):
        return result, repairs
    entities = result.get("entities")
    if isinstance(entities, list):
        for index, entity in enumerate(entities):
            if not isinstance(entity, dict) or entity.get("controller") != "static" or entity.get("controllable") is not False:
                continue
            size = entity.get("size")
            if (not isinstance(size, list) or len(size) != 3
                    or any(type(v) not in (int, float) or not 0 < v <= 300 for v in size)):
                continue
            fitted = [min(30, max(.15, v)) for v in size]
            if fitted != size:
                entity["size"] = fitted
                repairs.append({"path": f"$.entities[{index}].size", "before": size, "after": fitted,
                                "reason": "Static prop collider limited to 0.15..30 m per axis; visual mesh is separate"})
    objectives = result.get("objectives")
    if isinstance(objectives, list):
        for index, goal in enumerate(objectives):
            if not isinstance(goal, dict) or goal.get("action") != "reach":
                continue
            target, description = goal.get("target"), goal.get("description")
            if not isinstance(target, str) or not 0 < len(target) <= 48 or not isinstance(description, str) or not 0 < len(description) <= 140:
                continue
            goal["target"] = ""
            # The current Godot runtime checks cumulative distance, not a named destination.
            goal["description"] = f"Travel more than {55 * (index + 1)} m in total to complete the distance checkpoint."
            repairs.append({"path": f"$.objectives[{index}]", "before": {"target": target, "description": description},
                            "after": {"target": "", "description": goal["description"]},
                            "reason": "Reach is a cumulative travel-distance action, not a named-target trigger"})
    return result, repairs


def write_planning_audit(path, stage, attempts):
    """Atomic private JSON receipt: final proposals only, never reasoning or credentials."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".muse-plan-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump({"stage": stage, "attempts": attempts}, out, indent=2, ensure_ascii=False, allow_nan=False)
            out.write("\n")
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def write_prompt_packet(path, packet):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,temp=tempfile.mkstemp(dir=path.parent,prefix=".muse-prompt-")
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as out:
            json.dump(packet,out,indent=2,ensure_ascii=False,allow_nan=False)
            out.write("\n")
        os.replace(temp,path)
    finally:
        Path(temp).unlink(missing_ok=True)


def strict_plan_json(content):
    def finite_float(raw):
        value = float(raw)
        if not math.isfinite(value):
            raise ValueError("Non-finite numeric value in Muse JSON")
        return value
    def invalid_constant(raw):
        raise ValueError("Invalid JSON numeric constant: " + raw)
    def unique_pairs(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("Duplicate JSON object key")
            value[key] = item
        return value
    return json.loads(content, parse_float=finite_float, parse_constant=invalid_constant, object_pairs_hook=unique_pairs)


def request_json(policy, user, schema, *, stage, port=8000, budget=4096, timeout=300, semantic=None, transport=None, repair=None, audit_path=None, profile=None, images=(), _nested=True, _quantum=True, quantum_state=None):
    """Bounded JSON generation; never parse the separate reasoning channel as a plan."""
    original_transport=transport
    if transport is None:
        def transport(payload):
            req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions", data=json.dumps(payload).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout) as response:
                raw = response.read(2 * 1024**2 + 1)
            if len(raw) > 2 * 1024**2:
                raise ValueError("Muse reply exceeds size cap")
            return json.loads(raw)
    profile=profile or os.environ.get("TRELLIS_MUSE_PROFILE","fast")
    selected=PROFILES[profile]
    if quantum_state is None and _quantum and quantum_entropy.enabled(prompt_compiler.canonical_stage(stage),profile):
        def quantum_request(policy_text,user_text,contract,**kwargs):
            return request_json(policy_text,user_text,contract,port=port,profile=profile,
                transport=original_transport,_nested=False,_quantum=False,**kwargs)
        quantum_state=quantum_entropy.prepare(original_user=user,stage=prompt_compiler.canonical_stage(stage),profile=profile,
            request=quantum_request,validate=check_schema,write=write_prompt_packet,audit_path=audit_path)
        print(f"[Quantum] {stage}: H={quantum_state['shannon_entropy']['normalized']:.3f} "
              f"RGB=({quantum_state['rgb']['r']['weight']:.3f},{quantum_state['rgb']['g']['weight']:.3f},{quantum_state['rgb']['b']['weight']:.3f}) "
              f"JS={quantum_state['phase_probe']['jensen_shannon_divergence']:.3f} sig={quantum_state['quantum_state_sig'][:12]}",flush=True)
    tree="";tree_meta=None
    if _nested and nested_prompt_studio.enabled(prompt_compiler.canonical_stage(stage),profile,prompt_compiler.STAGES):
        if len(images)>4:raise ValueError("At most four local review images")
        image_hashes=[]
        for image in images:
            path=Path(image)
            if not path.is_file() or path.is_symlink() or path.stat().st_size>32*1024**2:
                raise ValueError("Invalid local review image")
            image_hashes.append(digest(path))
        def author(policy_text,user_text,contract,**kwargs):
            return request_json(policy_text,user_text,contract,port=port,profile=profile,
                transport=original_transport,_nested=False,_quantum=False,quantum_state=quantum_state,**kwargs)
        tree,tree_meta=nested_prompt_studio.prepare(policy=policy,user=user,schema=schema,stage=stage,
            profile=profile,context_window=selected["context"],completion=max(budget,selected["initial"]),
            request=author,validate=check_schema,write=write_prompt_packet,audit_path=audit_path,
            image_count=len(images),image_hashes=image_hashes,compiler_version=prompt_compiler.VERSION,
            review=True, expanded=True, colorize=True, quantum_state=quantum_state)
        print(f"[PromptForge] {stage}: {tree_meta['layers']} authored layers, {tree_meta['characters']} characters, {tree_meta['new_authoring_calls']} new authoring passes",flush=True)
        if "micro_agents" in tree_meta:
            print(f"[PromptMesh] {tree_meta['micro_agents']} independent leaf micro-agents; adaptive capacity {tree_meta['bounds']['max_layers']} layers / depth {tree_meta['bounds']['max_depth']}",flush=True)
        if tree_meta.get("colorizer"):
            print(f"[Colorizer] {tree_meta['colorizer']['logical_calls']} palette/feedback passes; immutable completion ranges applied",flush=True)
        if tree_meta.get("prompt_review"):
            review_meta=tree_meta["prompt_review"]
            print(f"[PromptForge] Prompt review: {review_meta['initial_blockers']} initial blockers; {len(review_meta['repaired_layers'])} revised leaves; {review_meta['remaining_advisories']} advisories (not runtime acceptance)",flush=True)
    policy,user,prompt_meta=prompt_compiler.compile_request(policy,user,schema,
        stage=stage,profile=profile,context_window=selected["context"],
        requested_completion=max(budget,selected["initial"]),image_count=len(images),
        generated_tree=tree,generated_meta=tree_meta,quantum_state=quantum_state)
    if audit_path is not None:
        # Keep the exact compiled instructions and input digest. Raw user/log
        # context is deliberately not duplicated by default.
        path=Path(audit_path).with_suffix(".prompt.json")
        packet={"metadata":prompt_meta,"system":policy,"schema":schema}
        if tree:packet["generated_tree"]=tree
        if os.environ.get("TRELLIS_SAVE_PROMPT_INPUT")=="1":packet["input"]=user
        write_prompt_packet(path,packet)
    # Reserve conservative space for system text, schema, template and images.
    # Byte count is intentionally an overestimate rather than a tokenizer promise.
    overhead=len((policy+user+json.dumps(schema)).encode("utf-8"))+5120+4096*len(images)
    ceiling=min(selected["maximum"],selected["context"]-overhead)
    if ceiling<2048:raise ValueError("Planning request exceeds conservative context allowance; split into specialist stages")
    failure = ""
    use_schema = True
    audit = []
    for attempt in range(3):
        limit = min(ceiling,max(budget,selected["initial"]) * (attempt + 1))
        sampling=quantum_entropy.sampling_params(quantum_state,prompt_compiler.canonical_stage(stage),attempt)
        record = {"attempt": attempt + 1, "completion_budget": limit,"profile":profile,
                  "context":selected["context"],"thinking_budget":selected["thinking"],"image_count":len(images),
                  "prompt":prompt_meta,"quantum_state_sig":quantum_state.get("quantum_state_sig") if quantum_state else None,
                  "sampling":sampling}
        content_text=prompt_compiler.retry_packet(user,failure) if failure else user
        # If the server rejects constrained decoding, the full trusted schema
        # remains in the textual request; local validation is unchanged.
        request_policy=policy if use_schema else policy+"\n\n"+prompt_compiler.tag("output_schema",prompt_compiler.json_data(schema))
        record["schema_mode"]="constrained" if use_schema else "json_object_with_explicit_schema"
        content=image_content(content_text,images) if images else content_text
        payload = {"model": MODEL_ALIAS, "temperature": sampling["temperature"], "top_p": sampling["top_p"], "top_k": sampling["top_k"],
            "max_tokens": limit, "stream": False,
            "chat_template_kwargs": {"reasoning_strength": ("low" if attempt else "medium") if profile=="fast" else selected["strength"]},
            "response_format": {"type": "json_schema", "schema": schema} if use_schema else {"type": "json_object"},
            "messages": [{"role": "system", "content": request_policy}, {"role": "user", "content": content}]}
        print(f"[Muse] {stage}: attempt {attempt+1}/3, completion budget {limit}", flush=True)
        try:
            reply = transport(payload)
            choice = reply["choices"][0]
            message = choice["message"]
            content = message.get("content")
            timing = reply.get("timings", {})
            metrics = {k: timing[k] for k in ("predicted_per_second", "predicted_n", "draft_n", "draft_n_accepted") if k in timing and type(timing[k]) in (int, float)}
            record.update(finish_reason=choice.get("finish_reason"), metrics=metrics)
            print(f"[Muse] {stage} finish={choice.get('finish_reason')} metrics={json.dumps(metrics)}", flush=True)
            if choice.get("finish_reason") == "length" or not isinstance(content, str) or not content.strip():
                raise ValueError("Completion truncated or final content empty; reasoning alone is not a plan")
            if len(content) > (160000 if profile=="fast" else 350000):
                raise ValueError("Final JSON exceeds size limit")
            content = content.strip()
            fenced = re.fullmatch(r"```(?:json)?\s*([\s\S]*?)\s*```", content)
            if fenced:
                content = fenced.group(1)
            data = strict_plan_json(content)
            if audit_path is not None:
                record["original_proposal"] = data
            if repair is not None:
                data, changes = repair(data)
                record["repairs"] = changes
                for change in changes:
                    print(f"[Muse] {stage}: repaired {change['path']}: {change['reason']}", flush=True)
            check_schema(data, schema)
            if semantic:
                semantic(data)
        except urllib.error.HTTPError as exc:
            failure = "HTTP " + str(exc.code)
            if exc.code == 400:
                use_schema = False  # Local schema validation is still mandatory.
        except (ValueError, TypeError, KeyError, IndexError, OSError, urllib.error.URLError) as exc:
            failure = str(exc)[:200]
        else:
            if audit_path is not None:
                record.update(status="accepted", accepted_proposal=data)
                audit.append(record)
                write_planning_audit(audit_path, stage, audit)
            return data
        if audit_path is not None:
            record.update(status="rejected", error=failure)
            audit.append(record)
            write_planning_audit(audit_path, stage, audit)
        print(f"[Muse] {stage}: rejected response: {failure}", flush=True)
    raise RuntimeError(f"Muse {stage} could not produce a valid final JSON after 3 attempts: {failure}")
