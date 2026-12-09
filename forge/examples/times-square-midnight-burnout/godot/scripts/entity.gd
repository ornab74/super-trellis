extends Node3D

var definition: Dictionary = {}
var capabilities: Array = []
var is_open: bool = false
var is_on: bool = false
var collected: bool = false
var hit_points: float = 100.0
var visual: Node3D

func initialize(item: Dictionary) -> void:
    definition = item.duplicate(true)
    name = str(item.get("id", "prop"))
    capabilities = item.get("capabilities", [])
    var scene_path = "res://assets/" + name + ".glb"
    if ResourceLoader.exists(scene_path):
        var scene = load(scene_path)
        if scene is PackedScene:
            visual = scene.instantiate()
            visual.name = "ImportedAsset"
            add_child(visual)
    if visual == null:
        var placeholder := MeshInstance3D.new()
        var mesh := BoxMesh.new()
        var dims: Array = item.get("size", [1.0, 2.0, 1.0])
        mesh.size = Vector3(float(dims[0]), float(dims[1]), float(dims[2]))
        placeholder.mesh = mesh
        placeholder.name = "PLACEHOLDER_NOT_NEURAL"
        placeholder.position.y = float(dims[1])*0.5
        var mat := StandardMaterial3D.new()
        mat.albedo_color = Color(0.83,0.60,0.23)
        mat.metallic = 0.15
        mat.roughness = 0.42
        placeholder.material_override = mat
        add_child(placeholder)
        visual = placeholder
    if item.get("collidable", true):
        var body := StaticBody3D.new()
        body.collision_layer = 4
        body.collision_mask = 0
        add_child(body)
        var collision := CollisionShape3D.new()
        var shape := BoxShape3D.new()
        var dims: Array = item.get("size", [1.0, 2.0, 1.0])
        shape.size = Vector3(float(dims[0]), max(0.3,float(dims[1])),float(dims[2]))
        collision.shape = shape
        collision.position.y = shape.size.y*0.5
        body.add_child(collision)

func can(cap: String) -> bool:
    return cap in capabilities and not collected

func perform(cap: String) -> String:
    if not can(cap):
        return "Unsupported ability: " + cap
    match cap:
        "open", "close":
            is_open = cap == "open"
            if visual:
                var goal := -PI*0.48 if is_open else 0.0
                create_tween().tween_property(visual,"rotation:y",goal,0.45)
            return "Opened" if is_open else "Closed"
        "toggle", "activate", "operate", "use":
            is_on = not is_on
            return "Activated" if is_on else "Deactivated"
        "collect", "pick_up":
            collected = true
            visible = false
            return "Collected " + str(definition.get("label",name))
        "damage", "attack", "shoot":
            hit_points -= 25.0
            if hit_points <= 0.0 and "destroy" in capabilities:
                visible = false
                return "Destroyed " + name
            return "Damaged " + name
        "repair":
            hit_points = min(100.0, hit_points+40.0)
            return "Repaired"
        "talk":
            return str(definition.get("dialogue","Hello, traveler."))
        "inspect":
            return str(definition.get("description",definition.get("label",name)))
        "equip":
            return "Equipped " + str(definition.get("label", name))
        "push":
            position.x += 0.5
            return "Pushed"
    return "Action " + cap + " is not implemented"
