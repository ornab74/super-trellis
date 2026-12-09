extends Node3D
# Interactive asset review scene. A deterministic input sequence exercises the
# same rigid driver used by manual controls. Captures are real viewport PNGs.
var library: Array = []
var index: int = 0
var rig: Node3D
var camera: Camera3D
var environment: Environment
var floor_node: MeshInstance3D
var hud: Label
var focus: Vector3 = Vector3.ZERO
var span: float = 1.0
var view: String = "neutral"
var elapsed: float = 0.0
var opened: bool = false
var headlights: bool = true
var capture_dir: String = ""
var total_frames: int = 60
var tick: int = 0
var samples: int = 0
var busy: bool = false
var ready_ok: bool = false

func _ready() -> void:
    var requested: String = ""
    for raw in OS.get_cmdline_user_args():
        var arg: String = str(raw)
        if arg.begins_with("--agent-id="):requested=arg.trim_prefix("--agent-id=")
        if arg.begins_with("--agent-capture-dir="):capture_dir=arg.trim_prefix("--agent-capture-dir=")
        if arg.begins_with("--agent-frames="):total_frames=clampi(int(arg.trim_prefix("--agent-frames=")),30,180)
    var parsed = JSON.parse_string(FileAccess.get_file_as_string("res://agent-plan.json"))
    if not parsed is Dictionary or not parsed.get("assets",[]) is Array:
        push_error("FORGE_ASSET_ERROR: invalid agent lab plan")
        get_tree().quit(7)
        return
    library=parsed["assets"]
    if library.is_empty():
        push_error("FORGE_ASSET_ERROR: empty agent lab")
        get_tree().quit(7)
        return
    if not requested.is_empty():
        var found: bool = false
        for i in range(library.size()):
            if library[i]["id"]==requested:
                index=i
                found=true
                break
        if not found:
            push_error("FORGE_ASSET_ERROR: unknown preview asset")
            get_tree().quit(7)
            return
    if not capture_dir.is_empty():
        DirAccess.make_dir_recursive_absolute(capture_dir)
    _setup_scene()
    _select(index)

func _setup_scene() -> void:
    var env := WorldEnvironment.new()
    environment=Environment.new()
    environment.background_mode=Environment.BG_COLOR
    environment.background_color=Color(0.10,0.13,0.18)
    environment.ambient_light_source=Environment.AMBIENT_SOURCE_COLOR
    environment.ambient_light_sky_contribution=0.0
    environment.ambient_light_color=Color(0.68,0.74,0.84)
    environment.ambient_light_energy=0.75
    env.environment=environment
    add_child(env)
    for i in range(3):
        var lamp := DirectionalLight3D.new()
        if i==0:
            lamp.rotation_degrees=Vector3(-45,-35,0)
            lamp.light_energy=1.55
            lamp.light_color=Color(1.0,0.91,0.80)
            lamp.shadow_enabled=true
        elif i==1:
            lamp.rotation_degrees=Vector3(-28,125,0)
            lamp.light_energy=0.85
            lamp.light_color=Color(0.66,0.82,1.0)
        else:
            lamp.rotation_degrees=Vector3(-65,-155,0)
            lamp.light_energy=0.65
        add_child(lamp)
    floor_node=MeshInstance3D.new()
    var material := StandardMaterial3D.new()
    material.albedo_color=Color(0.19,0.22,0.26)
    material.roughness=0.86
    floor_node.material_override=material
    add_child(floor_node)
    camera=Camera3D.new()
    camera.current=true
    camera.fov=48.0
    add_child(camera)
    var overlay := CanvasLayer.new()
    add_child(overlay)
    hud=Label.new()
    hud.position=Vector2(18,14)
    hud.add_theme_font_size_override("font_size",18)
    hud.add_theme_color_override("font_color",Color.WHITE)
    overlay.add_child(hud)

func _select(which: int) -> void:
    ready_ok=false
    if is_instance_valid(rig):
        rig.free()
    index=posmod(which,library.size())
    var row: Dictionary = library[index]
    var packed = load(str(row["scene"]))
    if not packed is PackedScene:
        push_error("FORGE_ASSET_ERROR: reusable asset scene failed to load")
        get_tree().quit(7)
        return
    rig=packed.instantiate()
    add_child(rig)
    if not rig.configured_ok:
        get_tree().quit(7)
        return
    var bounds: AABB = rig.actual_bounds
    focus=bounds.get_center()
    span=maxf(0.05,maxf(bounds.size.x,maxf(bounds.size.y,bounds.size.z)))
    view=str(row.get("presentation","neutral"))
    environment.ambient_light_energy=1.10 if view=="bright" else 0.75
    var ground := BoxMesh.new()
    ground.size=Vector3(span*6.0,maxf(.012,span*0.025),span*6.0)
    floor_node.mesh=ground
    floor_node.position=Vector3(focus.x,bounds.position.y-ground.size.y*0.5-span*0.002,focus.z)
    camera.near=maxf(0.005,span*0.004)
    camera.far=maxf(100.0,span*20.0)
    elapsed=0.0
    tick=0
    samples=0
    opened=false
    headlights=true
    hud.text=str(row["label"])+" | component preview\nW roll  S brake  A/D steer  E toggle joints  L lights  Tab next asset"
    _camera()
    ready_ok=true

func _camera() -> void:
    var angle: float = 0.65+elapsed*0.68
    var distance: float = span*(1.9 if view=="close" else (3.0 if view=="wide" else 2.35))
    camera.position=focus+Vector3(sin(angle)*distance,span*0.74,cos(angle)*distance)
    camera.look_at(focus,Vector3.UP)

func _unhandled_key_input(event: InputEvent) -> void:
    if not capture_dir.is_empty() or not ready_ok:
        return
    if event is InputEventKey and event.pressed and not event.echo:
        match event.physical_keycode:
            KEY_TAB: _select(index+1)
            KEY_E: opened=not opened
            KEY_L: headlights=not headlights

func _process(delta: float) -> void:
    if not ready_ok or busy:
        return
    elapsed+=delta
    var distance: float = 0.0
    var steering: float = 0.0
    var throttle: float = 0.0
    var braking: bool = false
    if not capture_dir.is_empty():
        tick+=1
        var phase: float = float(tick)/float(total_frames)
        throttle=0.65
        distance=span*0.5*delta
        steering=sin(phase*TAU)*0.8
        braking=phase>0.48 and phase<0.82
        opened=phase>=0.30
        headlights=phase>=0.25
    else:
        throttle=1.0 if Input.is_physical_key_pressed(KEY_W) else 0.0
        braking=Input.is_physical_key_pressed(KEY_S)
        distance=throttle*span*0.5*delta
        steering=float(Input.is_physical_key_pressed(KEY_D))-float(Input.is_physical_key_pressed(KEY_A))
    rig.advance(delta,elapsed,distance,steering,throttle,braking,opened,headlights)
    _camera()
    if not capture_dir.is_empty() and tick in [1,int(total_frames/2),total_frames]:
        busy=true
        _sample.call_deferred()

func _sample() -> void:
    await RenderingServer.frame_post_draw
    var path: String = capture_dir.path_join("sample_%02d.png" % samples)
    var image := get_viewport().get_texture().get_image()
    if image.save_png(path)!=OK:
        push_error("FORGE_ASSET_ERROR: agent sample save failed")
        get_tree().quit(7)
        return
    var row: Dictionary = rig.statistics()
    row["asset"]=str(library[index]["id"])
    row["frame"]=tick
    print("FORGE_AGENT_SAMPLE ",JSON.stringify(row))
    samples+=1
    busy=false
    if samples>=3:
        get_tree().quit()
