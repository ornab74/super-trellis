extends "res://scripts/agent_rig.gd"
# A reusable engine-authored scene wrapper for a validated neural component graph.
# Call advance(delta, elapsed, distance, steer, throttle, brake, opened,
# headlights) from a reviewed gameplay controller to drive the rigid joints.
@export var asset_id: String = ""
@export_file("*.json") var graph_path: String = ""
var configured_ok: bool = false

func _ready() -> void:
    var data = JSON.parse_string(FileAccess.get_file_as_string(graph_path))
    if not data is Dictionary:
        push_error("FORGE_ASSET_ERROR: missing component graph "+asset_id)
        return
    configured_ok=configure(asset_id,data)
    if not configured_ok:
        push_error("FORGE_ASSET_ERROR: component graph did not assemble "+asset_id)
