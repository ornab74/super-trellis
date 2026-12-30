extends Node3D

const CHARACTER = preload("res://character.gd")
var actor: CharacterBody3D
var camera: Camera3D
var status: Label
var smoke: bool = false
var tick: int = 0

func _ready() -> void:
    smoke = "--smoke-test" in OS.get_cmdline_user_args()
    _bind("move_forward", [KEY_W, KEY_UP])
    _bind("move_back", [KEY_S, KEY_DOWN])
    _bind("move_left", [KEY_A, KEY_LEFT])
    _bind("move_right", [KEY_D, KEY_RIGHT])
    _bind("jump", [KEY_SPACE])
    _bind("run", [KEY_SHIFT])
    _bind("reset", [KEY_R])
    var world_environment := WorldEnvironment.new()
    var environment := Environment.new()
    environment.background_mode = Environment.BG_COLOR
    environment.background_color = Color(0.018, 0.028, 0.052)
    environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
    environment.ambient_light_color = Color(0.67, 0.78, 1.0)
    environment.ambient_light_energy = 0.65
    world_environment.environment = environment
    add_child(world_environment)
    var sun := DirectionalLight3D.new()
    sun.rotation_degrees = Vector3(-48.0, -25.0, 0.0)
    sun.light_energy = 1.6
    sun.shadow_enabled = true
    add_child(sun)
    _block("Ground", Vector3(24.0, 0.20, 24.0), Vector3(0.0, -0.10, 0.0), Color(0.065, 0.095, 0.14))
    _block("LowStep", Vector3(1.6, 0.25, 1.6), Vector3(-2.5, 0.125, -3.0), Color(0.13, 0.71, 0.65))
    _block("HighStep", Vector3(1.6, 0.65, 1.6), Vector3(-4.1, 0.325, -3.0), Color(0.10, 0.50, 0.60))
    _block("Obstacle", Vector3(1.2, 1.1, 1.2), Vector3(3.0, 0.55, -2.0), Color(1.0, 0.40, 0.16))
    for index in range(-5, 6):
        _stripe(Vector3(0.015, 0.005, 20.0), Vector3(index*2.0, 0.004, 0.0))
        _stripe(Vector3(20.0, 0.005, 0.015), Vector3(0.0, 0.004, index*2.0))
    actor = CHARACTER.new()
    actor.name = "Player"
    actor.position = Vector3(0.0, 0.08, 0.0)
    actor.set("smoke_mode", smoke)
    add_child(actor)
    camera = Camera3D.new()
    camera.position = actor.position + Vector3(0.0, 3.5, 6.0)
    camera.current = true
    add_child(camera)
    var hud := CanvasLayer.new()
    add_child(hud)
    var title := Label.new()
    var config: Dictionary = JSON.parse_string(FileAccess.get_file_as_string("res://character_config.json"))
    title.text = str(config.get("title", "Trellis Motion Playground"))
    title.position = Vector2(28, 22)
    title.add_theme_font_size_override("font_size", 28)
    hud.add_child(title)
    var controls := Label.new()
    controls.text = "WASD / ARROWS  Move     SHIFT  Run     SPACE  Jump     R  Reset\nAnimated GLB · capsule collisions · procedural test arena"
    controls.position = Vector2(30, 62)
    controls.add_theme_font_size_override("font_size", 16)
    hud.add_child(controls)
    status = Label.new()
    status.position = Vector2(30, 650)
    hud.add_child(status)

func _bind(action: StringName, keys: Array) -> void:
    if not InputMap.has_action(action):
        InputMap.add_action(action)
    for key in keys:
        var event := InputEventKey.new()
        event.physical_keycode = key
        InputMap.action_add_event(action, event)

func _material(color: Color) -> StandardMaterial3D:
    var result := StandardMaterial3D.new()
    result.albedo_color = color
    result.roughness = 0.72
    return result

func _stripe(size: Vector3, at: Vector3) -> void:
    var visual := MeshInstance3D.new()
    var mesh := BoxMesh.new()
    mesh.size = size
    visual.mesh = mesh
    visual.material_override = _material(Color(0.14, 0.20, 0.27))
    visual.position = at
    add_child(visual)

func _block(label: String, size: Vector3, at: Vector3, color: Color) -> void:
    var body := StaticBody3D.new()
    body.name = label
    body.position = at
    var shape := CollisionShape3D.new()
    var box := BoxShape3D.new()
    box.size = size
    shape.shape = box
    body.add_child(shape)
    var visual := MeshInstance3D.new()
    var mesh := BoxMesh.new()
    mesh.size = size
    visual.mesh = mesh
    visual.material_override = _material(color)
    body.add_child(visual)
    add_child(body)

func _process(delta: float) -> void:
    camera.position = camera.position.lerp(actor.position + Vector3(0.0, 3.5, 6.0), minf(1.0, delta*8.0))
    camera.look_at(actor.position + Vector3(0.0, 1.0, 0.0))
    status.text = "Speed %.2f m/s   |   Ground %s   |   Clip %s   |   Loop endpoints %s" % [Vector2(actor.velocity.x, actor.velocity.z).length(), str(actor.is_on_floor()), str(actor.get("selected_clip")), str(actor.get("loop_verified"))]

func _physics_process(_delta: float) -> void:
    tick += 1
    if smoke and tick == 245:
        var travel: float = Vector2(actor.position.x, actor.position.z).length()
        var checks: Dictionary = {
            "skinned_mesh_loaded": int(actor.get("imported_skins")) > 0,
            "skeleton_loaded": int(actor.get("imported_bones")) >= 1,
            "animation_selected": str(actor.get("selected_clip")) != "",
            "animated_bones_change_pose": float(actor.get("max_bone_rotation_delta")) > 0.05,
            "root_stays_with_collider": float(actor.get("root_planar_drift")) < 0.25 and float(actor.get("root_cycle_drift")) < 0.001,
            "horizontal_movement": travel > 2.0,
            "jump_height": float(actor.get("max_height")) > 0.7,
            "floor_collision": int(actor.get("floor_contacts")) > 30,
            "finished_above_ground": actor.position.y > -0.05,
        }
        var passed: bool = true
        for value in checks.values():
            passed = passed and bool(value)
        var report: Dictionary = {"passed": passed, "checks": checks, "physics_ticks": tick,
            "engine": Engine.get_version_info(), "displacement_m": travel,
            "max_jump_height_m": actor.get("max_height"), "floor_contact_ticks": actor.get("floor_contacts"),
            "meshes": actor.get("imported_meshes"), "skins": actor.get("imported_skins"),
            "bones": actor.get("imported_bones"), "clip": str(actor.get("selected_clip")),
            "root_tracks_neutralized": actor.get("root_tracks_neutralized"),
            "max_bone_rotation_delta_rad": actor.get("max_bone_rotation_delta"),
            "max_root_planar_excursion_m": actor.get("root_planar_drift"),
            "root_cycle_drift_m": actor.get("root_cycle_drift"),
            "loop_endpoint_compatible": actor.get("loop_verified"),
            "source_root_speed_m_s": actor.get("source_root_speed"),
            "controller_walk_speed_m_s": actor.get("walk_speed"),
            "scope": "real headless import, animation loading and character physics; no rendered-frame quality claim"}
        var output := FileAccess.open("res://smoke_report.json", FileAccess.WRITE)
        output.store_string(JSON.stringify(report, "  ")+"\n")
        output.close()
        print("MOTION_GAME_SMOKE ", JSON.stringify(report))
        get_tree().quit(0 if passed else 2)
