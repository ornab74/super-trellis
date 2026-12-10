extends Node3D
# Reviewed universal rigid-component assembler. Not a skinning/deformation solver.
const FIT = preload("res://scripts/asset_fit.gd")
var parts: Dictionary = {}
var front_chain: Dictionary = {}
var surface_materials: Dictionary = {}
var pivots: Dictionary = {"":Vector3.ZERO}
var moving: Array[Dictionary] = []
var emitters: Array[Dictionary] = []
var size_m: Vector3 = Vector3.ONE
var actual_bounds: AABB
var visual_count: int = 0
var travel_input: float = 0.0

func _vec(a: Array) -> Vector3:
    return Vector3(float(a[0]),float(a[1]),float(a[2]))

func _axis(name: String) -> Vector3:
    match name:
        "x": return Vector3.RIGHT
        "z": return Vector3.BACK
        _: return Vector3.UP

func _attach_mesh(pivot: Node3D, path: String, orientation: String, dims: Vector3, center: Vector3, label: String) -> Dictionary:
    if not ResourceLoader.exists(path):
        push_error("FORGE_ASSET_ERROR: missing agent mesh "+label)
        return {}
    var packed = load(path)
    if not packed is PackedScene:
        push_error("FORGE_ASSET_ERROR: invalid agent mesh "+label)
        return {}
    var inst: Node3D = packed.instantiate()
    match orientation:
        "yaw90": inst.rotate_y(PI*0.5)
        "yaw180": inst.rotate_y(PI)
        "yaw270": inst.rotate_y(PI*1.5)
        "wheel_x":
            var bounds: AABB = FIT.bounds_of(inst)
            if bounds.size.y < bounds.size.x and bounds.size.y < bounds.size.z:
                inst.rotate_z(PI*0.5)
            elif bounds.size.z < bounds.size.x and bounds.size.z < bounds.size.y:
                inst.rotate_y(PI*0.5)
            bounds = FIT.bounds_of(inst)
            var diameter: float = maxf(bounds.size.y,bounds.size.z)
            if diameter <= 0.00001 or bounds.size.x>diameter*0.82 or minf(bounds.size.y,bounds.size.z)<diameter*0.60:
                inst.free()
                push_error("FORGE_ASSET_ERROR: wheel axle/roundness check failed for "+label)
                return {}
    var fitted: Dictionary = FIT.attach(pivot,inst,dims,orientation=="long_z",0.0,label)
    if fitted.is_empty():
        return {}
    var visual: Node3D = fitted["visual"]
    var box: AABB = fitted["bounds"]
    visual.position = center-box.get_center()
    return {"radius":maxf(0.015,minf(box.size.y,box.size.z)*0.5),"size":box.size}

func _attach_surface(pivot: Node3D,path: String,dims: Vector3,center: Vector3,label: String) -> bool:
    var texture = load(path)
    if not texture is Texture2D:
        push_error("FORGE_ASSET_ERROR: missing generated diffuse surface "+label)
        return false
    var visual := MeshInstance3D.new()
    var box := BoxMesh.new()
    box.size = dims
    visual.mesh = box
    var material := StandardMaterial3D.new()
    material.albedo_texture = texture
    material.roughness = 0.78
    material.uv1_scale = Vector3(3,3,3)
    visual.material_override = material
    visual.position = center
    pivot.add_child(visual)
    surface_materials[str(pivot.name)] = material
    return true

func _add_light(spec: Dictionary) -> void:
    var parent_id: String = str(spec["parent"])
    var parent: Node3D = self if parent_id.is_empty() else parts[parent_id]
    var span: float = maxf(size_m.x,maxf(size_m.y,size_m.z))
    var light: Light3D
    if spec["kind"] == "spot":
        var spot := SpotLight3D.new()
        spot.spot_angle = 37.0
        spot.spot_range = clampf(span*7.0,1.5,60.0)
        light = spot
    else:
        var omni := OmniLight3D.new()
        omni.omni_range = clampf(span*3.0,0.5,30.0)
        light = omni
    var palette: Dictionary = {"white":Color(0.95,0.98,1.0),"warm":Color(1.0,0.76,0.48),"red":Color(1.0,0.045,0.02),
        "amber":Color(1.0,0.55,0.02),"green":Color(0.04,1.0,0.24),"blue":Color(0.12,0.45,1.0)}
    var color: Color = palette[spec["color"]]
    light.name = "Emitter_"+str(spec["id"])
    light.position = _vec(spec["position"])*size_m - (pivots[parent_id] as Vector3)
    match str(spec["direction"]):
        "backward": light.rotation.y = PI
        "down": light.rotation.x = -PI*0.5
        "up": light.rotation.x = PI*0.5
    light.light_color = color
    light.light_energy = 2.3 if spec["mode"]=="headlight" else 1.25
    parent.add_child(light)
    # Engine-authored emissive point; no claim this is neural lamp housing.
    var lens := MeshInstance3D.new()
    var sphere := SphereMesh.new()
    sphere.radius = clampf(span*0.012,0.008,0.12)
    sphere.height = sphere.radius*2.0
    lens.mesh = sphere
    var mat := StandardMaterial3D.new()
    mat.albedo_color = color
    mat.emission_enabled = true
    mat.emission = color
    mat.emission_energy_multiplier = 2.5
    lens.material_override = mat
    light.add_child(lens)
    emitters.append({"id":str(spec["id"]),"light":light,"mode":str(spec["mode"]),"on_seen":false,"off_seen":false})

func configure(asset_id: String, graph: Dictionary) -> bool:
    size_m = _vec(graph["size_m"])
    var sources: Dictionary = {}
    for m in graph["meshes"]:
        sources[str(m["id"])] = m
    for raw in graph["nodes"]:
        var spec: Dictionary = raw
        var id: String = str(spec["id"])
        var parent_id: String = str(spec["parent"])
        var parent: Node3D = self if parent_id.is_empty() else parts[parent_id]
        var absolute: Vector3 = _vec(spec["pivot"])*size_m
        var pivot := Node3D.new()
        pivot.name = id
        pivot.position = absolute - (pivots[parent_id] as Vector3)
        parent.add_child(pivot)
        parts[id] = pivot
        pivots[id] = absolute
        front_chain[id] = str(spec["driver"])=="steer" or bool(front_chain.get(parent_id,false))
        var mid: Vector3 = _vec(spec["center"])*size_m-absolute
        var dims: Vector3 = _vec(spec["extent"])*size_m
        var radius: float = maxf(0.015,minf(dims.y,dims.z)*0.5)
        var mesh_id: String = str(spec["mesh"])
        if not mesh_id.is_empty():
            var source: Dictionary = sources[mesh_id]
            var stem: String = "res://assets/agent/"+asset_id+"/"+mesh_id
            if source["kind"]=="surface":
                if not _attach_surface(pivot,stem+".png",dims,mid,mesh_id):
                    return false
            else:
                var info: Dictionary = _attach_mesh(pivot,stem+".glb",str(spec["orientation"]),dims,mid,mesh_id)
                if info.is_empty():
                    return false
                radius=float(info["radius"])
            visual_count += 1
        if spec["driver"]!="fixed":
            moving.append({"id":id,"node":pivot,"base":pivot.transform,"driver":str(spec["driver"]),"peak_delta":0.0,
                "axis":_axis(str(spec["axis"])),"radius":radius,"spin":0.0,"changed":false,"steered":bool(front_chain[id]),"wheel":str(spec["orientation"])=="wheel_x"})
    for light_spec in graph["lights"]:
        _add_light(light_spec)
    actual_bounds=FIT.bounds_of(self)
    if not FIT.usable(actual_bounds):
        push_error("FORGE_ASSET_ERROR: assembled asset has no usable bounds")
        return false
    # Approximate root collision envelope. Individual moving-part collision,
    # skinning, articulated dynamics and contact simulation are not inferred.
    var body := StaticBody3D.new()
    body.name = "ApproximateCollisionProxy"
    body.position = actual_bounds.get_center()
    add_child(body)
    var collider := CollisionShape3D.new()
    var shape := BoxShape3D.new()
    shape.size = Vector3(maxf(.01,actual_bounds.size.x),maxf(.01,actual_bounds.size.y),maxf(.01,actual_bounds.size.z))
    collider.shape = shape
    body.add_child(collider)
    return true

func advance(delta: float,elapsed: float,distance: float,steer: float,throttle: float,brake: bool,opened: bool,headlights: bool) -> void:
    travel_input += absf(distance)
    for i in range(moving.size()):
        var row: Dictionary = moving[i]
        var part: Node3D = row["node"]
        var base: Transform3D = row["base"]
        var axis: Vector3 = row["axis"]
        var angle: float = 0.0
        var offset: float = 0.0
        match str(row["driver"]):
            "spin":
                var slip: float = throttle*delta*2.0 if brake and row["wheel"] and not row["steered"] else 0.0
                row["spin"]=float(row["spin"])-(distance+slip)/float(row["radius"])
                angle=fposmod(float(row["spin"]),TAU)
            "steer": angle=clampf(steer,-1.0,1.0)*0.48
            "hinge": angle=1.10 if opened else 0.0
            "slide": offset=size_m.length()*0.065 if opened else 0.0
            "sway": angle=0.15*sin(elapsed*1.7)
            "flap": angle=0.38*sin(elapsed*3.2)
            "bob": offset=size_m.length()*0.035*sin(elapsed*2.0)
        var observed: float = maxf(absf(angle),absf(offset))
        if row["driver"]=="surface_scroll" or row["driver"]=="emission_pulse":
            var material: StandardMaterial3D = surface_materials.get(str(row["id"]))
            if material == null:
                push_error("FORGE_ASSET_ERROR: animated surface missing material")
                continue
            if row["driver"]=="surface_scroll":
                material.uv1_offset = Vector3(fposmod(elapsed*0.22,1.0),0,0)
                observed=absf(material.uv1_offset.x)
            else:
                material.emission_enabled=true
                material.emission_texture=material.albedo_texture
                material.emission=Color.WHITE
                material.emission_energy_multiplier=0.3+0.7*(0.5+0.5*sin(elapsed*3.0))
                observed=absf(material.emission_energy_multiplier-0.65)
            row["changed"]=bool(row["changed"]) or observed>0.001
        else:
            part.basis=base.basis*Basis(axis,angle)
            part.position=base.origin+axis*offset
            row["changed"]=bool(row["changed"]) or not part.transform.is_equal_approx(base)
        row["peak_delta"]=maxf(float(row["peak_delta"]),observed)
        moving[i]=row
    for i in range(emitters.size()):
        var row: Dictionary = emitters[i]
        var lamp: Light3D = row["light"]
        var on: bool = true
        match str(row["mode"]):
            "headlight": on=headlights
            "brake": on=brake
            "indicator","signal": on=fposmod(elapsed,0.8)>=0.4
        lamp.visible=on
        row["on_seen"]=bool(row["on_seen"]) or lamp.visible
        row["off_seen"]=bool(row["off_seen"]) or not lamp.visible
        emitters[i]=row

func statistics() -> Dictionary:
    var changed: int = 0
    var dynamic: int = 0
    var switched: int = 0
    var active: int = 0
    var lit: int = 0
    var joint_details: Array = []
    var light_details: Array = []
    for row in moving:
        joint_details.append({"id":row["id"],"driver":row["driver"],"changed":row["changed"],
            "peak_delta":row["peak_delta"],"spin_rad":row["spin"]})
        if row["changed"]:
            changed+=1
    for row in emitters:
        var light: Light3D = row["light"]
        if light.visible:active+=1
        if row["on_seen"]:lit+=1
        light_details.append({"id":row["id"],"mode":row["mode"],"on_seen":row["on_seen"],"off_seen":row["off_seen"]})
        if row["mode"]!="always":
            dynamic+=1
            if row["on_seen"] and row["off_seen"]:switched+=1
    return {"visual_instances":visual_count,"moving_joints":moving.size(),"joints_exercised":changed,
        "light_emitters":emitters.size(),"lights_ever_on":lit,"dynamic_lights":dynamic,"lights_switched":switched,
        "simulated_travel_input_m":travel_input,"joint_details":joint_details,"light_details":light_details}
