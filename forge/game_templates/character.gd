extends CharacterBody3D

var visual: Node3D
var animation: AnimationPlayer
var selected_clip: StringName = &""
var smoke_mode: bool = false
var tick: int = 0
var max_height: float = 0.0
var floor_contacts: int = 0
var root_tracks_neutralized: int = 0
var imported_meshes: int = 0
var imported_skins: int = 0
var imported_bones: int = 0
var skeleton: Skeleton3D
var reference_rotations: Array[Quaternion] = []
var max_bone_rotation_delta: float = 0.0
var root_planar_initial: Vector2
var root_planar_drift: float = 0.0
var pose_sampled: bool = false
var root_cycle_drift: float = 0.0
var loop_verified: bool = false
var clip_finished: bool = false
var walk_speed: float = 1.4
var source_root_speed: float = 0.0

func _ready() -> void:
    var capsule := CapsuleShape3D.new()
    capsule.radius = 0.30
    capsule.height = 1.90
    var shape := CollisionShape3D.new()
    shape.shape = capsule
    shape.position.y = 0.95
    add_child(shape)
    floor_snap_length = 0.20
    var packed: PackedScene = load("res://assets/character.glb")
    visual = packed.instantiate() as Node3D
    add_child(visual)
    visual.rotation.y = PI
    _inspect_tree(visual)
    var config: Dictionary = JSON.parse_string(FileAccess.get_file_as_string("res://character_config.json"))
    if animation != null:
        var speeds: Dictionary = {}
        # Duplicate imported resources; the input GLB stays unchanged.
        for library_name in animation.get_animation_library_list():
            var library: AnimationLibrary = animation.get_animation_library(library_name).duplicate(true)
            animation.remove_animation_library(library_name)
            animation.add_animation_library(library_name, library)
        for name_in_player in animation.get_animation_list():
            var clip: Animation = animation.get_animation(name_in_player)
            if str(name_in_player).to_lower() == "reset":
                continue
            for track in range(clip.get_track_count()):
                if clip.track_get_type(track) != Animation.TYPE_POSITION_3D:
                    continue
                var path: NodePath = clip.track_get_path(track)
                var bone: String = str(path.get_subname(0)).to_lower() if path.get_subname_count() > 0 else ""
                if bone not in ["hips", "root", "pelvis"] or clip.track_get_key_count(track) == 0:
                    continue
                var initial: Vector3 = clip.track_get_key_value(track, 0)
                var last_key: int = clip.track_get_key_count(track)-1
                var final: Vector3 = clip.track_get_key_value(track, last_key)
                var start_time: float = clip.track_get_key_time(track, 0)
                var track_duration: float = clip.track_get_key_time(track, last_key)-start_time
                var travel := Vector2(final.x-initial.x, final.z-initial.z)
                if track_duration > 0.01:
                    speeds[name_in_player] = travel.length()/track_duration
                for key in range(clip.track_get_key_count(track)):
                    var value: Vector3 = clip.track_get_key_value(track, key)
                    var phase: float = (clip.track_get_key_time(track, key)-start_time)/track_duration if track_duration > 0.0 else 0.0
                    # Remove accumulated travel, retaining periodic lateral sway.
                    clip.track_set_key_value(track, key, Vector3(value.x-travel.x*phase, value.y, value.z-travel.y*phase))
                var fixed_final: Vector3 = clip.track_get_key_value(track, last_key)
                root_cycle_drift = maxf(root_cycle_drift, Vector2(fixed_final.x-initial.x, fixed_final.z-initial.z).length())
                root_tracks_neutralized += 1
            clip.loop_mode = Animation.LOOP_LINEAR if _can_loop(clip) else Animation.LOOP_NONE
            if selected_clip == &"":
                selected_clip = name_in_player
        var requested: StringName = StringName(str(config.get("clip", "")))
        if requested != &"" and animation.has_animation(requested):
            selected_clip = requested
        if selected_clip != &"":
            source_root_speed = float(speeds.get(selected_clip, 0.0))
            if source_root_speed >= 0.2 and source_root_speed <= 6.0:
                walk_speed = source_root_speed
            loop_verified = animation.get_animation(selected_clip).loop_mode == Animation.LOOP_LINEAR
            animation.animation_finished.connect(_clip_ended)
            animation.play(selected_clip)
            animation.advance(0.0)
            animation.pause()

func _can_loop(clip: Animation) -> bool:
    # Pose endpoint agreement is necessary, though not a proof of a seamless
    # velocity transition. Whole-cycle Motion Search exports supply both.
    for track in range(clip.get_track_count()):
        var count: int = clip.track_get_key_count(track)
        if count < 2:
            continue
        var kind: int = clip.track_get_type(track)
        if kind == Animation.TYPE_ROTATION_3D:
            var a: Quaternion = clip.track_get_key_value(track, 0)
            var b: Quaternion = clip.track_get_key_value(track, count-1)
            if a.angle_to(b) > 0.025:
                return false
        elif kind == Animation.TYPE_POSITION_3D or kind == Animation.TYPE_SCALE_3D:
            var a: Vector3 = clip.track_get_key_value(track, 0)
            var b: Vector3 = clip.track_get_key_value(track, count-1)
            if a.distance_to(b) > 0.005:
                return false
    return true

func _clip_ended(_name: StringName) -> void:
    clip_finished = true

func _inspect_tree(node: Node) -> void:
    if node is AnimationPlayer and animation == null:
        animation = node as AnimationPlayer
    if node is MeshInstance3D:
        imported_meshes += 1
        if (node as MeshInstance3D).skin != null:
            imported_skins += 1
    if node is Skeleton3D:
        imported_bones += (node as Skeleton3D).get_bone_count()
        if skeleton == null:
            skeleton = node as Skeleton3D
    for child in node.get_children():
        _inspect_tree(child)

func _process(_delta: float) -> void:
    if not smoke_mode or skeleton == null:
        return
    var root: int = skeleton.find_bone("hips")
    var planar := Vector2.ZERO
    if root >= 0:
        var at: Vector3 = skeleton.get_bone_pose_position(root)
        planar = Vector2(at.x, at.z)
    if not pose_sampled:
        for index in range(skeleton.get_bone_count()):
            reference_rotations.append(skeleton.get_bone_pose_rotation(index))
        root_planar_initial = planar
        pose_sampled = true
    for index in range(skeleton.get_bone_count()):
        max_bone_rotation_delta = maxf(max_bone_rotation_delta,
            reference_rotations[index].angle_to(skeleton.get_bone_pose_rotation(index)))
    root_planar_drift = maxf(root_planar_drift, planar.distance_to(root_planar_initial))

func _physics_process(delta: float) -> void:
    tick += 1
    var input_axis: Vector2 = Input.get_vector("move_left", "move_right", "move_forward", "move_back")
    var jumping: bool = Input.is_action_just_pressed("jump")
    var running: bool = Input.is_action_pressed("run")
    if smoke_mode:
        input_axis = Vector2(0.0, -1.0) if tick < 150 else Vector2(1.0, 0.0)
        jumping = tick == 90
        running = false
    if Input.is_action_just_pressed("reset"):
        position = Vector3(0.0, 0.08, 0.0)
        velocity = Vector3.ZERO
    var direction := Vector3(input_axis.x, 0.0, input_axis.y)
    var speed: float = walk_speed*(1.8 if running else 1.0)
    velocity.x = move_toward(velocity.x, direction.x*speed, 18.0*delta)
    velocity.z = move_toward(velocity.z, direction.z*speed, 18.0*delta)
    if not is_on_floor():
        velocity.y -= 18.0*delta
    elif jumping:
        velocity.y = 6.2
    if direction.length_squared() > 0.01:
        visual.rotation.y = lerp_angle(visual.rotation.y, atan2(direction.x, direction.z), 12.0*delta)
        if animation != null and selected_clip != &"":
            if not animation.is_playing() and not clip_finished:
                animation.play(selected_clip)
            animation.speed_scale = clampf(Vector2(velocity.x, velocity.z).length()/walk_speed, 0.05, 2.5)
    elif animation != null:
        animation.pause()
        if clip_finished:
            animation.seek(0.0, true)
        clip_finished = false
    move_and_slide()
    max_height = maxf(max_height, position.y)
    if is_on_floor():
        floor_contacts += 1
    if position.y < -5.0:
        position = Vector3(0.0, 0.08, 0.0)
        velocity = Vector3.ZERO
