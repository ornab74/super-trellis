
extends Node3D
# TRELLIS FORGE NEURAL INTERFACE: no stock Godot Button, Panel or menu theme.
# Imported official-model GLBs replace the clearly labeled procedural fallback geometry.
# World-space artifacts + Label3D typography + physical input hit testing.
const ITEMS = ["ENTER WORLD", "GARAGE", "WORLD ATLAS", "CONTROLS", "QUIT"]
const HELP = [
    "Start the playable generated world",
    "Inspect the playable asset and its interactions",
    "Open the scene's generation/streaming dossier",
    "Mouse / keyboard / Xbox and standard gamepad bindings",
    "Exit TRELLIS FORGE"
]
var palette := Color(0.25, 0.86, 0.98)
var stage: Node3D
var cards: Array[Node3D] = []
var labels: Array[Label3D] = []
var camera: Camera3D
var info: Label3D
var status: Label3D
var title: Label3D
var mode := 0
var selected := 0
var hovered := -1
var age := 0.0
var yaw := 0.0
var camera_anchor: Vector3 = Vector3(0.0, 3.0, 14.0)
var capture_dir := ""
var capture_frames := 0
var capture_frame := 0
var capture_busy := false
var runtime_world: Dictionary = {}
var neural_count := 0
var source_names: Array[String] = []

func _ready() -> void:
    for arg in OS.get_cmdline_user_args():
        var opt := str(arg)
        if opt.begins_with("--capture-dir=") and not opt.begins_with("--capture-menu-dir="):
            # Existing unattended game-playthrough captures continue to enter the world.
            get_tree().change_scene_to_file("res://Main.tscn")
            return
        if opt.begins_with("--capture-menu-dir="):
            capture_dir = opt.trim_prefix("--capture-menu-dir=")
        if opt.begins_with("--capture-menu-frames="):
            capture_frames = clampi(int(opt.trim_prefix("--capture-menu-frames=")), 1, 1800)
    if not capture_dir.is_empty() and capture_frames > 0:
        DirAccess.make_dir_recursive_absolute(capture_dir)
    if FileAccess.file_exists("res://world/world.json"):
        var f := FileAccess.open("res://world/world.json", FileAccess.READ)
        if f != null:
            var parsed = JSON.parse_string(f.get_as_text())
            if parsed is Dictionary:
                runtime_world = parsed
    _set_palette()
    _build_scene()
    Input.set_mouse_mode(Input.MOUSE_MODE_VISIBLE)

func _set_palette() -> void:
    var climate := str(runtime_world.get("plan", {}).get("weather", "rain"))
    if climate == "snow":
        palette = Color(0.53, 0.77, 1.0)
    elif climate == "sunny":
        palette = Color(1.0, 0.61, 0.29)
    elif climate == "fog":
        palette = Color(0.69, 0.49, 0.98)
    else:
        palette = Color(0.20, 0.84, 0.98)

func _new_material(color: Color, metal: float = 0.7, rough: float = 0.16, energy: float = 1.0) -> StandardMaterial3D:
    var mat := StandardMaterial3D.new()
    mat.albedo_color = color
    mat.metallic = metal
    mat.roughness = rough
    mat.emission_enabled = true
    mat.emission = color
    mat.emission_energy_multiplier = energy
    return mat

func _mesh(parent: Node3D, primitive: Mesh, color: Color, pos: Vector3,
           rot: Vector3 = Vector3.ZERO, energy: float = 1.0) -> MeshInstance3D:
    var inst := MeshInstance3D.new()
    inst.mesh = primitive
    inst.position = pos
    inst.rotation = rot
    inst.material_override = _new_material(color, 0.65, 0.2, energy)
    parent.add_child(inst)
    return inst

func _text(parent: Node3D, content: String, pos: Vector3, pixel: float = 0.004,
           size: int = 38, color: Color = Color(0.9, 0.96, 1.0)) -> Label3D:
    var label := Label3D.new()
    label.text = content
    label.position = pos
    label.font_size = size
    label.pixel_size = pixel
    label.modulate = color
    label.outline_size = 10
    label.double_sided = true
    parent.add_child(label)
    return label

func _model(parent: Node3D, role: String, pos: Vector3, scale_value: float = 1.0) -> bool:
    var path := "res://assets/ui3d/" + role + ".glb"
    if not ResourceLoader.exists(path):
        return false
    var loaded = load(path)
    if not (loaded is PackedScene):
        return false
    var instance: Node3D = loaded.instantiate()
    instance.name = "NEURAL_MODEL_" + role
    instance.position = pos
    instance.scale = Vector3.ONE * scale_value
    parent.add_child(instance)
    neural_count += 1
    source_names.append(role)
    return true

func _build_scene() -> void:
    var env := WorldEnvironment.new()
    var sky := Environment.new()
    sky.background_mode = Environment.BG_COLOR
    sky.background_color = Color(0.007, 0.014, 0.035)
    sky.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
    sky.ambient_light_color = Color(0.10, 0.19, 0.28)
    sky.ambient_light_energy = 0.5
    sky.tonemap_mode = Environment.TONE_MAPPER_FILMIC
    env.environment = sky
    add_child(env)

    camera = Camera3D.new()
    camera.name = "CinemaCamera"
    camera.fov = 55.0
    camera.position = camera_anchor
    camera.current = true
    camera.look_at(Vector3(0, 1.0, 0))
    add_child(camera)

    var keylight := DirectionalLight3D.new()
    keylight.rotation_degrees = Vector3(-42, -32, -11)
    keylight.light_energy = 0.9
    keylight.light_color = Color(0.51, 0.77, 1.0)
    add_child(keylight)
    for i in range(2):
        var spot := OmniLight3D.new()
        spot.position = Vector3(-5.7 if i == 0 else 5.7, 5.4, -2.3)
        spot.light_color = palette if i == 0 else Color(0.91, 0.34, 0.65)
        spot.light_energy = 1.8
        spot.omni_range = 22.0
        add_child(spot)

    stage = Node3D.new()
    stage.name = "CinematicInterfaceStage"
    add_child(stage)
    var floor := BoxMesh.new()
    floor.size = Vector3(24.0, 0.22, 15.0)
    _mesh(stage, floor, Color(0.021, 0.055, 0.091), Vector3(0, -0.52, -0.3), Vector3.ZERO, 0.03)

    for i in range(11):
        var track := BoxMesh.new()
        track.size = Vector3(0.045, 0.022, 11.4)
        _mesh(stage, track, Color(0.06, 0.18, 0.23), Vector3(-10 + i * 2.0, -0.37, -0.4), Vector3.ZERO, 0.05)
    for i in range(5):
        var beam := BoxMesh.new()
        beam.size = Vector3(20.0, 0.035, 0.04)
        _mesh(stage, beam, palette * 0.38, Vector3(0.0, -0.35, -5.7+i*2.8), Vector3.ZERO, 1.4)

    var portal := Node3D.new()
    portal.name = "PortalRig"
    portal.position = Vector3(0, 1.75, -4.3)
    stage.add_child(portal)
    if not _model(portal, "portal", Vector3.ZERO, 4.0):
        var ring := TorusMesh.new()
        ring.inner_radius = 2.1
        ring.outer_radius = 2.24
        _mesh(portal, ring, palette * 0.55, Vector3.ZERO, Vector3(PI/2, 0, 0), 2.0)
        _text(portal, "UNTRAINED UI FALLBACK", Vector3(0, -2.7, 0), 0.003, 28,
             Color(1.0, 0.52, 0.47))
    _model(portal, "emblem", Vector3(0, 0, 0.2), 1.85)

    var world_title := str(runtime_world.get("plan", {}).get("title", "TRELLIS FORGE"))
    title = _text(stage, "TRELLIS   F O R G E", Vector3(0, 4.35, -0.5), 0.0042, 92,
                  Color(0.83, 0.95, 1.0))
    _text(stage, world_title.to_upper().substr(0, 64), Vector3(0, 3.62, -0.5), 0.0033, 44,
          Color(0.44, 0.73, 0.94))
    for i in range(ITEMS.size()):
        var item := Node3D.new()
        item.name = "InterfaceArtifact_%d" % i
        item.position = Vector3((float(i) - 2.0)*2.35, 1.14, 1.55 + abs(i-2)*0.22)
        stage.add_child(item)
        cards.append(item)
        if not _model(item, "selector", Vector3(0, 0.52, 0), 1.1):
            var torus := TorusMesh.new()
            torus.inner_radius = 0.46
            torus.outer_radius = 0.59
            _mesh(item, torus, palette * 0.56, Vector3(0, 0.32, 0), Vector3(PI/2, 0, 0), 1.9)
        var plate := BoxMesh.new()
        plate.size = Vector3(1.78, 0.09, 1.08)
        _mesh(item, plate, Color(0.052, 0.115, 0.20), Vector3(0, -0.26, 0.05), Vector3.ZERO, 0.48)
        labels.append(_text(item, ITEMS[i], Vector3(0, -0.56, 0.43), 0.0034, 42,
                            Color(0.77, 0.91, 1.0)))

    info = _text(stage, HELP[0], Vector3(0, -1.45, 2.5), 0.0032, 45,
                 Color(0.88, 0.95, 1.0))
    status = _text(stage, "SELECT  •  D-PAD / LEFT STICK   |   ACTIVATE  •  A / ENTER   |   MOUSE CLICK",
                   Vector3(0, -1.92, 2.5), 0.0026, 34, Color(0.46, 0.75, 0.87))
    _sync_mode()

func _unhandled_input(event: InputEvent) -> void:
    if event.is_action_pressed("ui_left") or event.is_action_pressed("ui_up"):
        _choose(selected-1)
        get_viewport().set_input_as_handled()
    elif event.is_action_pressed("ui_right") or event.is_action_pressed("ui_down"):
        _choose(selected+1)
        get_viewport().set_input_as_handled()
    elif event.is_action_pressed("ui_accept"):
        _activate()
        get_viewport().set_input_as_handled()
    elif event is InputEventMouseMotion:
        hovered = _find_at(event.position)
        if hovered >= 0:
            _choose(hovered)
    elif event is InputEventMouseButton:
        if event.pressed and event.button_index == MOUSE_BUTTON_LEFT:
            var hit := _find_at(event.position)
            if hit >= 0:
                _choose(hit)
                _activate()
    elif event is InputEventJoypadButton:
        if event.pressed and event.button_index == JOY_BUTTON_A:
            _activate()

func _find_at(screen: Vector2) -> int:
    if camera == null:
        return -1
    var nearest := -1
    var best := 105.0
    for i in range(cards.size()):
        var p := camera.unproject_position(cards[i].global_position + Vector3(0, 0.35, 0))
        var dist := p.distance_to(screen)
        if dist < best:
            best = dist
            nearest = i
    return nearest

func _choose(index: int) -> void:
    selected = posmod(index, ITEMS.size())
    _sync_mode()

func _sync_mode() -> void:
    if info == null:
        return
    if mode == 0:
        info.text = HELP[selected]
    else:
        info.text = "INSPECT MODE • " + HELP[selected]

func _activate() -> void:
    match selected:
        0:
            get_tree().change_scene_to_file("res://Main.tscn")
        1:
            mode = 1 - mode
            info.text = "GARAGE • " + ("REAL MESH READY" if neural_count > 0 else "NO VERIFIED NEURAL UI MESHES")
        2:
            mode = 1 - mode
            info.text = "WORLD COMPILER • GENERATED BLOCKS • JSON CONTRACTS • LIVE STREAMING"
        3:
            mode = 1 - mode
            info.text = "WASD / LEFT STICK • E / X INTERACT • F / A USE • TAB / Y SWITCH"
        4:
            get_tree().quit()

func _process(delta: float) -> void:
    age += delta
    for i in range(cards.size()):
        var focused := i == selected
        var target_y := 1.36 if focused else 1.14
        cards[i].position.y = lerpf(cards[i].position.y, target_y, minf(1.0, delta*9.0))
        cards[i].scale = cards[i].scale.lerp(Vector3.ONE * (1.12 if focused else 0.94), minf(1.0, delta*8.0))
        cards[i].rotation.y += delta*(0.32 if focused else 0.11)
        labels[i].modulate = Color(1.0, 0.92, 0.73) if focused else Color(0.64,0.84,0.97)
    if camera != null:
        var horizontal := sin(age*0.12)*0.32
        camera.position = camera.position.lerp(camera_anchor + Vector3(horizontal, sin(age*0.2)*0.12, 0), minf(1,delta*0.6))
        camera.look_at(Vector3(0, 1.15, 0), Vector3.UP)
    if capture_frames > 0 and capture_frame < capture_frames and not capture_busy:
        capture_busy = true
        _capture_frame.call_deferred()

func _capture_frame() -> void:
    await RenderingServer.frame_post_draw
    var path := capture_dir.path_join("ui_%05d.png" % capture_frame)
    var image := get_viewport().get_texture().get_image()
    if image.save_png(path) != OK:
        push_error("Menu capture failed: " + path)
        get_tree().quit(4)
        return
    capture_frame += 1
    capture_busy = false
    if capture_frame >= capture_frames:
        print("UI_CAPTURE_FINISHED:", capture_frames)
        get_tree().quit()

