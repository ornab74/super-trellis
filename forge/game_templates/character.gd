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
var previous_rotations: Array[Quaternion] = []
var max_bone_rotation_delta: float = 0.0
var root_planar_initial: Vector2
var root_planar_drift: float = 0.0
var pose_sampled: bool = false
var root_cycle_drift: float = 0.0
var loop_verified: bool = false
var clip_finished: bool = false
var walk_speed: float = 1.4
var run_speed: float = 2.8
var source_root_speed: float = 0.0
var action_clips: Dictionary = {}
var action_library_enabled: bool = false
var action_library_expected: bool = false
var action_state: String = ""
var action_transitions: Array[Dictionary] = []
var blended_transitions: int = 0
var state_pose_reference: Dictionary = {}
var state_pose_deltas: Dictionary = {}
var state_pose_samples: Dictionary = {}
var state_observed_clips: Dictionary = {}
var max_blend_bone_step: float = 0.0
var blend_frames_left: int = 0
var landing_remaining: float = 0.0
var ever_grounded: bool = false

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
    walk_speed = float(config.get("walk_speed_hint_m_s", 1.4))
    run_speed = float(config.get("run_speed_hint_m_s", 2.8))
    action_library_expected = bool(config.get("expected_action_library", false))
    if animation == null:
        return
    var speeds: Dictionary = {}
    # Imported resources are duplicated. The source GLB stays unchanged.
    for library_name in animation.get_animation_library_list():
        var library: AnimationLibrary = animation.get_animation_library(library_name).duplicate(true)
        animation.remove_animation_library(library_name)
        animation.add_animation_library(library_name, library)
    for name_in_player in animation.get_animation_list():
        var clip: Animation = animation.get_animation(name_in_player)
        if str(name_in_player).to_lower() == "reset":
            continue
        var action_name: String = _action_name(str(name_in_player))
        if action_name in ["idle", "walk", "run", "jump"]:
            action_clips[action_name] = name_in_player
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
                clip.track_set_key_value(track, key, Vector3(value.x-travel.x*phase, value.y, value.z-travel.y*phase))
            var fixed_final: Vector3 = clip.track_get_key_value(track, last_key)
            root_cycle_drift = maxf(root_cycle_drift, Vector2(fixed_final.x-initial.x, fixed_final.z-initial.z).length())
            root_tracks_neutralized += 1
        # Jump remains one-shot even if its resting endpoints match.
        clip.loop_mode = Animation.LOOP_LINEAR if action_name != "jump" and _can_loop(clip) else Animation.LOOP_NONE
        if selected_clip == &"":
            selected_clip = name_in_player
    var requested: StringName = StringName(str(config.get("clip", "")))
    if requested != &"" and animation.has_animation(requested):
        selected_clip = requested
    action_library_enabled = requested == &"" and action_clips.has_all(["idle", "walk", "run", "jump"])
    animation.animation_finished.connect(_clip_ended)
    if action_library_enabled:
        var measured_walk: float = float(speeds.get(action_clips["walk"], 0.0))
        var measured_run: float = float(speeds.get(action_clips["run"], 0.0))
        if measured_walk >= 0.2 and measured_walk <= 6.0:
            walk_speed = measured_walk
        if measured_run >= 0.2 and measured_run <= 8.0:
            run_speed = measured_run
        source_root_speed = measured_walk
        _transition_action("idle")
        animation.advance(0.0)
    elif selected_clip != &"":
        source_root_speed = float(speeds.get(selected_clip, 0.0))
        if source_root_speed >= 0.2 and source_root_speed <= 6.0:
            walk_speed = source_root_speed
        run_speed = walk_speed * 1.8
        loop_verified = animation.get_animation(selected_clip).loop_mode == Animation.LOOP_LINEAR
        animation.play(selected_clip)
        animation.advance(0.0)
        animation.pause()

func _action_name(value: String) -> String:
    return value.to_lower().split("/")[-1].split("|")[-1].trim_prefix("synthetic_")

func _can_loop(clip: Animation) -> bool:
    # Necessary endpoint agreement, not proof of continuous velocity for
    # arbitrary imports. The authored library also validates sampled seams.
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

func _transition_action(next_state: String) -> void:
    if next_state == action_state:
        return
    var previous: String = action_state
    action_state = next_state
    # Landing is a grounded blend toward idle, not an invented fifth clip.
    var source_action: String = "idle" if next_state == "landing" else next_state
    var target: StringName = action_clips[source_action]
    var blend: float = 0.12 if next_state in ["jump", "landing"] else 0.16
    if previous == "":
        blend = 0.0
    if selected_clip != target or not animation.is_playing():
        animation.play(target, blend)
        if blend > 0.0:
            blended_transitions += 1
            blend_frames_left = ceili(blend * 60.0) + 2
    selected_clip = target
    clip_finished = false
    loop_verified = animation.get_animation(target).loop_mode == Animation.LOOP_LINEAR
    action_transitions.append({"from": previous, "to": next_state, "source_clip": str(target),
                               "tick": tick, "blend_seconds": blend})
    if action_transitions.size() > 256:
        action_transitions.pop_front()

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
            previous_rotations.append(skeleton.get_bone_pose_rotation(index))
        root_planar_initial = planar
        pose_sampled = true
    if action_library_enabled and not state_pose_reference.has(action_state):
        var initial: Array[Quaternion] = []
        for index in range(skeleton.get_bone_count()):
            initial.append(skeleton.get_bone_pose_rotation(index))
        state_pose_reference[action_state] = initial
        state_pose_deltas[action_state] = 0.0
        state_pose_samples[action_state] = 0
        state_observed_clips[action_state] = []
    for index in range(skeleton.get_bone_count()):
        var rotation: Quaternion = skeleton.get_bone_pose_rotation(index)
        max_bone_rotation_delta = maxf(max_bone_rotation_delta, reference_rotations[index].angle_to(rotation))
        if action_library_enabled:
            var first: Quaternion = state_pose_reference[action_state][index]
            state_pose_deltas[action_state] = maxf(float(state_pose_deltas[action_state]), first.angle_to(rotation))
            if blend_frames_left > 0:
                max_blend_bone_step = maxf(max_blend_bone_step, previous_rotations[index].angle_to(rotation))
        previous_rotations[index] = rotation
    if action_library_enabled:
        state_pose_samples[action_state] = int(state_pose_samples[action_state]) + 1
        var playing: String = str(animation.current_animation)
        if playing not in state_observed_clips[action_state]:
            state_observed_clips[action_state].append(playing)
    root_planar_drift = maxf(root_planar_drift, planar.distance_to(root_planar_initial))

func _physics_process(delta: float) -> void:
    tick += 1
    blend_frames_left = maxi(0, blend_frames_left - 1)
    landing_remaining = maxf(0.0, landing_remaining - delta)
    var input_axis: Vector2 = Input.get_vector("move_left", "move_right", "move_forward", "move_back")
    var jumping: bool = Input.is_action_just_pressed("jump")
    var running: bool = Input.is_action_pressed("run")
    if smoke_mode:
        # Stable idle, complete gait cycles, real collider jump, landing, idle.
        input_axis = Vector2(0.0, -1.0) if tick >= 60 and tick < 240 else Vector2.ZERO
        running = tick >= 150 and tick < 240
        jumping = tick == 240
    if Input.is_action_just_pressed("reset"):
        position = Vector3(0.0, 0.08, 0.0)
        velocity = Vector3.ZERO
        ever_grounded = false
        landing_remaining = 0.0
    var direction := Vector3(input_axis.x, 0.0, input_axis.y)
    var speed: float = run_speed if running else walk_speed
    var was_grounded: bool = is_on_floor()
    var launched: bool = false
    velocity.x = move_toward(velocity.x, direction.x*speed, 18.0*delta)
    velocity.z = move_toward(velocity.z, direction.z*speed, 18.0*delta)
    if not was_grounded:
        velocity.y -= 18.0*delta
    elif jumping:
        velocity.y = 6.2
        launched = true
    if direction.length_squared() > 0.01:
        visual.rotation.y = lerp_angle(visual.rotation.y, atan2(direction.x, direction.z), 12.0*delta)
    move_and_slide()
    var grounded: bool = is_on_floor()
    var planar_speed: float = Vector2(velocity.x, velocity.z).length()
    if action_library_enabled:
        var desired: String = "idle"
        if launched or (ever_grounded and not grounded):
            desired = "jump"
        elif ever_grounded and not was_grounded and grounded:
            landing_remaining = 0.18
            desired = "landing"
        elif landing_remaining > 0.0:
            desired = "landing"
        elif planar_speed > 0.08:
            desired = "run" if running else "walk"
        _transition_action(desired)
        animation.speed_scale = clampf(planar_speed / (run_speed if desired == "run" else walk_speed), 0.2, 1.8) if desired in ["walk", "run"] else 1.0
    elif animation != null and selected_clip != &"":
        # Compatibility: one source clip, paused on idle; no missing-clip synthesis.
        if direction.length_squared() > 0.01:
            if not animation.is_playing() and not clip_finished:
                animation.play(selected_clip)
            animation.speed_scale = clampf(planar_speed / walk_speed, 0.05, 2.5)
        else:
            animation.pause()
            if clip_finished:
                animation.seek(0.0, true)
            clip_finished = false
    if grounded:
        ever_grounded = true
        floor_contacts += 1
    max_height = maxf(max_height, position.y)
    if position.y < -5.0:
        position = Vector3(0.0, 0.08, 0.0)
        velocity = Vector3.ZERO
