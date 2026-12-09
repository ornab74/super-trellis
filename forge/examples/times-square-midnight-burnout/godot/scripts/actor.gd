extends CharacterBody3D

# Generic composition-oriented actor: the same input path works for vehicles,
# flying things, watercraft and characters. Assets remain replaceable GLBs.
var definition: Dictionary = {}
var active: bool = false
var current_speed: float = 0.0
var vertical_speed: float = 0.0
var traveled: float = 0.0
var burnout_seconds: float = 0.0
var damaged: float = 0.0
var visual: Node3D
var visual_base: Transform3D
var wheel_nodes: Array[Node3D] = []
var last_position: Vector3 = Vector3.ZERO
var autoplay: bool = false
var behavior: String = "character"
var world: Node3D

func initialize(item: Dictionary, runtime: Node3D, auto: bool = false) -> void:
    definition = item.duplicate(true)
    world = runtime
    autoplay = auto
    behavior = str(definition.get("controller", "character"))
    name = str(definition.get("id", "actor"))
    collision_layer = 2
    collision_mask = 1 | 4
    var collision := CollisionShape3D.new()
    var box := BoxShape3D.new()
    var extent: Array = definition.get("size", [1.3, 1.8, 2.4])
    box.size = Vector3(float(extent[0]), max(0.6, float(extent[1])), float(extent[2]))
    collision.shape = box
    collision.position.y = box.size.y * 0.45
    add_child(collision)
    _make_visual()
    last_position = global_position

func _make_visual() -> void:
    var path := "res://assets/" + str(definition.get("id", "actor")) + ".glb"
    if ResourceLoader.exists(path):
        var packed = load(path)
        if packed is PackedScene:
            var instance: Node3D = packed.instantiate()
            visual = instance
            visual.name = "ImportedNeuralOrExternalAsset"
            add_child(visual)
            var scale_hint: Array = definition.get("visual_scale", [1.0, 1.0, 1.0])
            visual.scale = Vector3(float(scale_hint[0]), float(scale_hint[1]), float(scale_hint[2]))
    if visual == null:
        var marker := Node3D.new()
        marker.name = "PLACEHOLDER_NOT_NEURAL"
        add_child(marker)
        var hull := MeshInstance3D.new()
        var mesh := BoxMesh.new()
        var dims: Array = definition.get("size", [1.4, 1.5, 2.6])
        mesh.size = Vector3(float(dims[0]), float(dims[1])*0.60, float(dims[2]))
        hull.mesh = mesh
        hull.position.y = max(0.5, float(dims[1])*0.50)
        var material := StandardMaterial3D.new()
        material.albedo_color = Color(0.68, 0.82, 0.94, 1.0)
        material.metallic = 0.45
        material.roughness = 0.27
        hull.material_override = material
        marker.add_child(hull)
        if behavior == "vehicle" or behavior == "watercraft":
            for side in [-1.0, 1.0]:
                for fore in [-0.85, 0.85]:
                    var wheel := MeshInstance3D.new()
                    var cyl := CylinderMesh.new()
                    cyl.top_radius = 0.4
                    cyl.bottom_radius = 0.4
                    cyl.height = 0.14
                    wheel.mesh = cyl
                    wheel.rotation.z = PI/2
                    wheel.position = Vector3(side * float(dims[0]) * 0.5, 0.46, fore * float(dims[2]) * 0.33)
                    marker.add_child(wheel)
                    wheel_nodes.append(wheel)
        visual = marker
    visual_base = visual.transform

func capability(cap: String) -> bool:
    return cap in definition.get("capabilities", [])

func set_selected(value: bool) -> void:
    active = value

func _physics_process(delta: float) -> void:
    if not active and not autoplay:
        velocity.x = move_toward(velocity.x, 0.0, delta*2.0)
        velocity.z = move_toward(velocity.z, 0.0, delta*2.0)
        if not is_on_floor() and behavior != "aircraft":
            velocity.y -= 12.0 * delta
        move_and_slide()
        return
    var steer: float = Input.get_axis("move_left", "move_right") if not autoplay else 0.13*sin(float(Time.get_ticks_msec())/900.0)
    var throttle: float = Input.get_action_strength("move_forward") if not autoplay else 0.84
    var brake: float = Input.get_action_strength("move_backward") if not autoplay else (0.40 if int(Time.get_ticks_msec()/1500)%5==0 else 0.0)
    var start: Vector3 = global_position
    if behavior in ["vehicle", "watercraft"]:
        var acceleration: float = 22.0 if capability("drive") else 8.0
        var max_speed: float = 42.0 if capability("drive") else 12.0
        var wet: float = 0.68 if world.get("rain_enabled") else 1.0
        var target := throttle * max_speed
        if brake > 0.1:
            target = 0.0
        current_speed = move_toward(current_speed, target, (acceleration if throttle>0.1 else 15.0) * wet * delta)
        rotation.y -= steer * (0.25 + min(current_speed / 15.0, 1.0)) * 1.2 * delta
        velocity.x = -global_transform.basis.z.x * current_speed
        velocity.z = -global_transform.basis.z.z * current_speed
        velocity.y = -2.0 if is_on_floor() else velocity.y-12.0*delta
        burnout_seconds += delta if (capability("burnout") and throttle>0.4 and brake>0.3) else 0.0
        if visual:
            visual.rotation.z = -steer * min(current_speed/25.0, 1.0) * 0.18
        for wheel in wheel_nodes:
            wheel.rotate_y(current_speed*delta*1.4)
    elif behavior == "aircraft":
        current_speed = move_toward(current_speed, 15.0 + throttle*28.0, 12.0*delta)
        rotation.y -= steer * delta * 1.0
        velocity = -global_transform.basis.z*current_speed
        var climb: float = Input.get_axis("descend", "ascend") if not autoplay else 0.08
        velocity.y += climb*8.0
        if global_position.y < 3.0 and velocity.y < 0.0:
            velocity.y = 0.0
    else:
        var movement: Vector2 = Input.get_vector("move_left", "move_right", "move_forward", "move_backward") if not autoplay else Vector2(0.0, -1.0)
        var forward := -global_transform.basis.z
        var sideways := global_transform.basis.x
        var direction := (sideways*movement.x - forward*movement.y).normalized()
        var walk_speed: float = 8.5 if capability("run") else 5.5
        velocity.x = direction.x * walk_speed
        velocity.z = direction.z * walk_speed
        if is_on_floor() and Input.is_action_just_pressed("jump") and capability("jump"):
            velocity.y = 6.5
        else:
            velocity.y -= 16.0*delta
        if direction.length()>0.01:
            rotation.y = lerp_angle(rotation.y, atan2(-direction.x,-direction.z), delta*8.0)
    move_and_slide()
    traveled += Vector2(global_position.x-start.x,global_position.z-start.z).length()

func perform(cap: String) -> String:
    if not capability(cap):
        return "Capability unavailable: " + cap
    if cap == "repair":
        damaged = max(0.0, damaged-0.25)
        return "Repair applied"
    if cap == "jump" and is_on_floor():
        velocity.y = 7.0
        return "Jump"
    if cap in ["attack", "shoot", "use", "operate", "activate", "inspect", "talk", "equip", "heal"]:
        return cap.capitalize() + " event dispatched"
    return cap.capitalize() + " available"
