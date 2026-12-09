extends Node3D

# Generated block-streaming gameplay runtime. All capabilities originate from
# validated world.json, never from model-emitted executable source code.
const ACTOR = preload("res://scripts/actor.gd")
const ENTITY = preload("res://scripts/entity.gd")
var world_data: Dictionary = {}
var blueprint: Dictionary = {}
var agents: Array[CharacterBody3D] = []
var props: Array[Node3D] = []
var selected_agent: CharacterBody3D
var cell_nodes: Dictionary = {}
var cell_map: Dictionary = {}
var cell_requests: Dictionary = {}
var service_enabled: bool = false
var service_port: int = 8877
var source_list: Array = []
var camera: Camera3D
var hud: Label
var rain_mesh: MultiMeshInstance3D
var rain_enabled: bool = true
var cell_size: float = 64.0
var radius: int = 2
var stream_radius: int = 2
var tick: int = 0
var score: int = 0
var objective: int = 0
var last_event: String = "World ready"
var capture_dir: String = ""
var capture_target: int = 0
var capture_count: int = 0
var capture_busy: bool = false
var capture_mode: bool = false
var active_action: int = 0
var palette := [Color(0.11,0.14,0.20),Color(0.16,0.20,0.29),Color(0.20,0.18,0.28),Color(0.11,0.19,0.26),Color(0.22,0.23,0.29)]
var street_mat: StandardMaterial3D

func _ready() -> void:
    var f := FileAccess.open("res://world/world.json", FileAccess.READ)
    if f == null:
        push_error("Missing generated world/world.json")
        get_tree().quit(2)
        return
    var document = JSON.parse_string(f.get_as_text())
    if not (document is Dictionary):
        push_error("Invalid world manifest")
        get_tree().quit(3)
        return
    world_data = document
    blueprint = world_data.get("blueprint",{})
    var plan: Dictionary = world_data.get("plan",{})
    cell_size = float(plan.get("cell_size_m",64))
    radius = int(plan.get("blocks_radius",2))
    rain_enabled = str(plan.get("weather","rain")) == "rain"
    for cell in world_data.get("cells",[]):
        if cell is Dictionary:
            cell_map[str(cell.get("id",""))] = cell
    service_enabled = bool(world_data.get("use_live_cell_service",false))
    service_port = int(world_data.get("cell_service_port",8877))
    _setup_inputs()
    _setup_environment()
    _make_camera()
    _setup_hud()
    _spawn_entities()
    _setup_rain()
    _parse_capture()
    _stream_cells()

func _bind_action(name: String, keys: Array, joy_buttons: Array = [], joy_axes: Array = []) -> void:
    if not InputMap.has_action(name):
        InputMap.add_action(name,0.25)
    for keycode in keys:
        var k := InputEventKey.new()
        k.physical_keycode = keycode
        InputMap.action_add_event(name,k)
    for button in joy_buttons:
        var j := InputEventJoypadButton.new()
        j.button_index = button
        InputMap.action_add_event(name,j)
    for spec in joy_axes:
        var jm := InputEventJoypadMotion.new()
        jm.axis = spec[0]
        jm.axis_value = float(spec[1])
        InputMap.action_add_event(name,jm)

func _setup_inputs() -> void:
    _bind_action("move_forward", [KEY_W,KEY_UP],[],[[JOY_AXIS_LEFT_Y,-1.0],[JOY_AXIS_TRIGGER_RIGHT,1.0]])
    _bind_action("move_backward",[KEY_S,KEY_DOWN],[],[[JOY_AXIS_LEFT_Y,1.0],[JOY_AXIS_TRIGGER_LEFT,1.0]])
    _bind_action("move_left",[KEY_A,KEY_LEFT],[],[[JOY_AXIS_LEFT_X,-1.0]])
    _bind_action("move_right",[KEY_D,KEY_RIGHT],[],[[JOY_AXIS_LEFT_X,1.0]])
    _bind_action("interact",[KEY_E],[JOY_BUTTON_X])
    _bind_action("use",[KEY_F],[JOY_BUTTON_A])
    _bind_action("switch_actor",[KEY_TAB],[JOY_BUTTON_Y])
    _bind_action("cycle_action",[KEY_Q],[JOY_BUTTON_B])
    _bind_action("jump",[KEY_SPACE],[JOY_BUTTON_A])
    _bind_action("ascend",[KEY_SPACE],[JOY_BUTTON_RIGHT_SHOULDER])
    _bind_action("descend",[KEY_CTRL],[JOY_BUTTON_LEFT_SHOULDER])
    _bind_action("reset",[KEY_R])

func _setup_environment() -> void:
    var env := WorldEnvironment.new()
    env.environment = Environment.new()
    env.environment.background_mode = Environment.BG_COLOR
    env.environment.background_color = Color(0.013,0.023,0.056) if rain_enabled else Color(0.31,0.47,0.65)
    env.environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
    env.environment.ambient_light_color = Color(0.12,0.15,0.25)
    env.environment.ambient_light_energy = 0.7
    env.environment.tonemap_mode = Environment.TONE_MAPPER_FILMIC
    add_child(env)
    var sun := DirectionalLight3D.new()
    sun.rotation_degrees = Vector3(-47,25,0)
    sun.light_energy = 0.43 if rain_enabled else 1.4
    sun.light_color = Color(0.51,0.65,0.94)
    sun.shadow_enabled = true
    add_child(sun)
    street_mat = StandardMaterial3D.new()
    street_mat.albedo_color = Color(0.025,0.034,0.052) if rain_enabled else Color(0.11,0.12,0.13)
    street_mat.metallic = 0.25
    street_mat.roughness = 0.08 if rain_enabled else 0.82

func _make_camera() -> void:
    camera = Camera3D.new()
    camera.current = true
    camera.fov = 74.0
    camera.far = 1800.0
    add_child(camera)

func _setup_hud() -> void:
    var overlay := CanvasLayer.new()
    add_child(overlay)
    var rect := ColorRect.new()
    rect.color = Color(0.005,0.012,0.03,0.56)
    rect.position = Vector2(12,12)
    rect.size = Vector2(720,125)
    overlay.add_child(rect)
    hud = Label.new()
    hud.position = Vector2(24,20)
    hud.add_theme_color_override("font_color",Color(0.92,0.95,1.0))
    hud.add_theme_font_size_override("font_size",17)
    overlay.add_child(hud)

func _make_box(parent: Node3D, dims: Vector3, pos: Vector3, mat: Material, collision: bool = false) -> void:
    var mesh := MeshInstance3D.new()
    var box := BoxMesh.new()
    box.size = dims
    mesh.mesh = box
    mesh.material_override = mat
    mesh.position = pos
    parent.add_child(mesh)
    if collision:
        var body := StaticBody3D.new()
        body.position = pos
        body.collision_layer = 1
        body.collision_mask = 0
        parent.add_child(body)
        var shape := CollisionShape3D.new()
        var collision_box := BoxShape3D.new()
        collision_box.size = dims
        shape.shape = collision_box
        body.add_child(shape)

func _flat_mat(color: Color, metallic: float = 0.0, roughness: float = 0.6, emissive: bool = false) -> StandardMaterial3D:
    var mat := StandardMaterial3D.new()
    mat.albedo_color = color
    mat.metallic = metallic
    mat.roughness = roughness
    if emissive:
        mat.emission_enabled = true
        mat.emission = color
        mat.emission_energy_multiplier = 3.0
    return mat

func _make_cell(cell: Dictionary) -> Node3D:
    var branch := Node3D.new()
    var x: int = int(cell.get("x",0))
    var z: int = int(cell.get("z",0))
    branch.name = "Cell_%s_%s" % [x,z]
    branch.position = Vector3(float(x)*cell_size,0.0,float(z)*cell_size)
    add_child(branch)
    var ground := _flat_mat(Color(0.095,0.112,0.13),0.05,0.65)
    _make_box(branch,Vector3(cell_size,0.4,cell_size),Vector3(0,-0.25,0),ground,true)
    _make_box(branch,Vector3(14,0.04,cell_size),Vector3(0,0,0),street_mat,false)
    _make_box(branch,Vector3(cell_size,0.04,14),Vector3(0,0,0),street_mat,false)
    var marking := _flat_mat(Color(0.85,0.72,0.27),0.0,0.22)
    for step in range(-4,5):
        _make_box(branch,Vector3(0.12,0.055,3.0),Vector3(0,0.042,float(step)*cell_size/10.0),marking)
        _make_box(branch,Vector3(3.0,0.055,0.12),Vector3(float(step)*cell_size/10.0,0.042,0.0),marking)
    var palette_offset: int = abs(x*17+z*31)
    for building in cell.get("buildings",[]):
        if not (building is Dictionary):
            continue
        var p: Array = building.get("pos",[0,0,0])
        var dims: Array = building.get("size",[10,22,10])
        var size := Vector3(float(dims[0]),float(dims[1]),float(dims[2]))
        var pos := Vector3(float(p[0]),size.y*0.5,float(p[2]))
        var index: int = (palette_offset+int(building.get("color_id",0))) % palette.size()
        _make_box(branch,size,pos,_flat_mat(palette[index],0.22,0.39),true)
        if bool(building.get("neon",false)):
            var lit := _flat_mat(Color(0.06,0.67,0.98) if index%2==0 else Color(0.98,0.14,0.32),0.1,0.25,true)
            _make_box(branch,Vector3(size.x*0.72,1.35,0.08),Vector3(pos.x,size.y*0.63,pos.z-size.z*0.501),lit)
    if x==0 and z==0:
        var pole := OmniLight3D.new()
        pole.position = Vector3(0,9,0)
        pole.light_color = Color(0.31,0.71,1.0)
        pole.light_energy = 5.2
        pole.omni_range = cell_size*0.72
        branch.add_child(pole)
        var title := Label3D.new()
        title.text = "TRELLIS // FORGE   LIVE WORLD"
        title.font_size = 72
        title.pixel_size = 0.003
        title.position = Vector3(0,12,-cell_size*0.30)
        title.billboard = BaseMaterial3D.BILLBOARD_ENABLED
        branch.add_child(title)
    return branch

func _synthesize_cell(x: int, z: int) -> Dictionary:
    var plan: Dictionary = world_data.get("plan",{})
    var seed_text := str(plan.get("seed",42))+":"+str(x)+":"+str(z)
    var rng := RandomNumberGenerator.new()
    rng.seed = abs(seed_text.hash())
    var buildings: Array = []
    for k in range(int(plan.get("buildings_per_block",5))):
        var side := -1.0 if k%2==0 else 1.0
        var depth := (float(k/2)+0.5)/max(1.0,ceil(float(plan.get("buildings_per_block",5))/2.0))
        var pos := [side*(cell_size*.28+rng.randf_range(0,cell_size*.10)),0.0,(depth-.5)*cell_size*.82]
        buildings.append({"id":str(x)+","+str(z)+":"+str(k),"pos":pos,
            "size":[rng.randf_range(8,14),rng.randf_range(14,62),rng.randf_range(10,20)],
            "color_id":rng.randi_range(0,4),"neon":rng.randf()>0.52})
    return {"id":str(x)+","+str(z),"x":x,"z":z,"buildings":buildings,"source":"deterministic_runtime"}

func _fetch_cell(id: String, x: int, z: int) -> void:
    if not service_enabled or cell_requests.has(id) or cell_requests.size()>=3:
        return
    var req := HTTPRequest.new()
    add_child(req)
    cell_requests[id] = true
    req.timeout = 15.0
    req.request_completed.connect(_receive_cell.bind(id,req))
    var url := "http://127.0.0.1:%d/cell?x=%d&z=%d" % [service_port,x,z]
    var err := req.request(url)
    if err != OK:
        cell_requests.erase(id)
        req.queue_free()

func _receive_cell(_result: int, code: int, _headers: PackedStringArray, body: PackedByteArray, id: String, req: HTTPRequest) -> void:
    cell_requests.erase(id)
    req.queue_free()
    if code != 200 or body.size()>200000:
        return
    var value = JSON.parse_string(body.get_string_from_utf8())
    if not (value is Dictionary) or str(value.get("id",""))!=id:
        return
    if not value.has("buildings") or not (value["buildings"] is Array) or value["buildings"].size()>16:
        return
    for item in value["buildings"]:
        if not (item is Dictionary) or not item.has("pos") or not item.has("size"):
            return
    cell_map[id] = value
    if cell_nodes.has(id):
        (cell_nodes[id] as Node3D).queue_free()
        cell_nodes.erase(id)

func _stream_cells() -> void:
    if selected_agent == null:
        return
    var cx: int = roundi(selected_agent.global_position.x / cell_size)
    var cz: int = roundi(selected_agent.global_position.z / cell_size)
    var keep := {}
    for x in range(cx-stream_radius,cx+stream_radius+1):
        for z in range(cz-stream_radius,cz+stream_radius+1):
            var id := str(x)+","+str(z)
            if max(abs(x),abs(z))<=128:
                keep[id] = true
                if not cell_map.has(id):
                    cell_map[id] = _synthesize_cell(x,z)
                    _fetch_cell(id,x,z)
                if not cell_nodes.has(id):
                    cell_nodes[id] = _make_cell(cell_map[id])
    for id in cell_nodes.keys():
        if not keep.has(id):
            (cell_nodes[id] as Node3D).queue_free()
            cell_nodes.erase(id)

func _spawn_entities() -> void:
    for item in blueprint.get("entities",[]):
        if not (item is Dictionary):
            continue
        var p: Array = item.get("spawn",[0,0,0])
        var pos := Vector3(float(p[0]),float(p[1]),float(p[2]))
        if bool(item.get("controllable",false)):
            var actor: CharacterBody3D = ACTOR.new()
            actor.position = pos + Vector3.UP*0.55
            add_child(actor)
            actor.initialize(item,self)
            agents.append(actor)
        else:
            var prop: Node3D = ENTITY.new()
            prop.position = pos
            add_child(prop)
            prop.initialize(item)
            props.append(prop)
    if agents.is_empty():
        # The compiler always supplies a controllable avatar; this fallback is
        # explicit, not a claim that the user prompt's object was realized.
        var item := {"id":"player","controller":"character","size":[1,1.8,1],
            "capabilities":["walk","run","jump","inspect","interact"],"controllable":true}
        var player: CharacterBody3D = ACTOR.new()
        player.position = Vector3(0,1,12)
        add_child(player)
        player.initialize(item,self)
        agents.append(player)
    _select_actor(0)

func _select_actor(index: int) -> void:
    if agents.is_empty():
        return
    for agent in agents:
        agent.set_selected(false)
    selected_agent = agents[posmod(index,agents.size())]
    selected_agent.set_selected(true)
    last_event = "Controlling " + str(selected_agent.definition.get("label",selected_agent.name))

func _nearest_prop(max_distance: float = 7.0) -> Node3D:
    if selected_agent == null:
        return null
    var target: Node3D = null
    var best: float = max_distance
    for prop in props:
        if not prop.visible:
            continue
        var dist := selected_agent.global_position.distance_to(prop.global_position)
        if dist < best:
            best = dist
            target = prop
    return target

func _interact() -> void:
    var target := _nearest_prop()
    if target == null:
        last_event = "No nearby object"
        return
    var caps: Array = target.capabilities
    if caps.is_empty():
        last_event = "Object has no usable capability"
        return
    var preferred := ["open","collect","pick_up","talk","activate","operate","toggle","use","inspect","damage","repair"]
    var action := "inspect"
    for c in preferred:
        if c in caps:
            action = c
            break
    last_event = target.perform(action)
    if action in ["collect","pick_up"]:
        score += 20
    _mission_event(action,target.name)

func _mission_event(action: String, target_id: String) -> void:
    var objectives: Array = blueprint.get("objectives",[])
    if objective >= objectives.size():
        return
    var current = objectives[objective]
    if not (current is Dictionary):
        return
    if str(current.get("action","")) == action and (str(current.get("target","")) in ["",target_id]):
        objective += 1
        score += 100
        last_event += "  · objective complete"

func _process(delta: float) -> void:
    tick += 1
    if selected_agent == null:
        return
    if not capture_mode:
        if Input.is_action_just_pressed("switch_actor"):
            _select_actor((agents.find(selected_agent)+1)%agents.size())
        if Input.is_action_just_pressed("interact"):
            _interact()
        if Input.is_action_just_pressed("use"):
            var caps: Array = selected_agent.definition.get("capabilities",[])
            var usable := ["attack","shoot","activate","operate","use","inspect","heal","repair"]
            for c in usable:
                if c in caps:
                    last_event = selected_agent.perform(c)
                    if c in ["shoot","attack"]:
                        var hit_target := _nearest_prop(35.0)
                        if hit_target != null and hit_target.can("damage"):
                            last_event = hit_target.perform("damage")
                            _mission_event(c,hit_target.name)
                    else:
                        _mission_event(c,selected_agent.name)
                    break
        if Input.is_action_just_pressed("reset"):
            selected_agent.global_position = Vector3(0,1,12)
            selected_agent.velocity = Vector3.ZERO
    var objectives: Array = blueprint.get("objectives",[])
    if objective < objectives.size():
        var current: Dictionary = objectives[objective]
        var requested := str(current.get("action",""))
        if requested == "burnout" and selected_agent.burnout_seconds >= 0.75:
            objective += 1
            score += 100
            last_event = "Burnout objective completed"
        elif requested == "reach" and selected_agent.traveled > float((objective+1)*55):
            objective += 1
            score += 100
            last_event = "Checkpoint reached"
    if tick%12 == 0:
        _stream_cells()
    var behind := selected_agent.global_transform.basis.z*7.6
    var preferred := selected_agent.global_position + behind + Vector3(0,3.45,0)
    camera.global_position = camera.global_position.lerp(preferred,min(1.0,delta*5.0))
    camera.look_at(selected_agent.global_position+Vector3(0,1.45,0),Vector3.UP)
    if rain_enabled and rain_mesh != null:
        rain_mesh.global_position = selected_agent.global_position
    var obj: String = "Free exploration"
    objectives = blueprint.get("objectives",[])
    if objective < objectives.size():
        obj = str(objectives[objective].get("description","Complete current objective"))
    hud.text = "%s | %s | %s\nObjective %s/%s: %s\nE/X interact · F/A use · TAB/Y change actor · W A S D / left stick · Space jump · Score %s\n%s" % [str(blueprint.get("title","TRELLIS FORGE")),str(selected_agent.definition.get("label",selected_agent.name)),"RAIN" if rain_enabled else "CLEAR",objective+1,objectives.size(),obj,score,last_event]
    if capture_mode and not capture_busy and capture_count < capture_target:
        capture_busy = true
        _capture.call_deferred()

func _setup_rain() -> void:
    if not rain_enabled:
        return
    rain_mesh = MultiMeshInstance3D.new()
    var mesh := BoxMesh.new()
    mesh.size = Vector3(0.018,0.56,0.018)
    var mat := StandardMaterial3D.new()
    mat.albedo_color = Color(0.48,0.66,0.91,0.40)
    mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
    mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
    mesh.material = mat
    var mm := MultiMesh.new()
    mm.transform_format = MultiMesh.TRANSFORM_3D
    mm.mesh = mesh
    mm.instance_count = 360
    var rng := RandomNumberGenerator.new()
    rng.seed = 81
    for i in range(mm.instance_count):
        var p := Vector3(rng.randf_range(-28,28),rng.randf_range(1,25),rng.randf_range(-28,28))
        var t := Transform3D(Basis.IDENTITY,p)
        mm.set_instance_transform(i,t)
    rain_mesh.multimesh = mm
    add_child(rain_mesh)

func _parse_capture() -> void:
    for raw in OS.get_cmdline_user_args():
        var option := str(raw)
        if option.begins_with("--capture-dir="):
            capture_dir = option.trim_prefix("--capture-dir=")
        if option.begins_with("--capture-frames="):
            capture_target = clampi(int(option.trim_prefix("--capture-frames=")),1,900)
    if not capture_dir.is_empty() and capture_target > 0:
        capture_mode = true
        DirAccess.make_dir_recursive_absolute(capture_dir)
        # Autopilot for an unattended preview. It uses the same kinematic
        # controller rather than replacing the world with a pre-rendered image.
        if selected_agent:
            selected_agent.autoplay = true
        print("CAPTURE_STARTED ",capture_dir)

func _capture() -> void:
    await RenderingServer.frame_post_draw
    var path := capture_dir.path_join("frame_%05d.png" % capture_count)
    var image := get_viewport().get_texture().get_image()
    var err := image.save_png(path)
    if err != OK:
        push_error("Frame save failed: " + path)
        get_tree().quit(4)
        return
    capture_count += 1
    capture_busy = false
    if capture_count >= capture_target:
        print("CAPTURE_FINISHED ",capture_count)
        get_tree().quit()
