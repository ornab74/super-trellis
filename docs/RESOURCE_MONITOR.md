# Memory receipts for actual work

The Colab notebook now records memory while local neural generation runs. It
also records CPU memory for Motion Studio, the optional action library and rig
audit. These receipts provide evidence for the particular completed or failed
attempt. They do not enforce a memory limit or establish that every asset fits
a T4.

The implementation is [`forge/resource_monitor.py`](../forge/resource_monitor.py).
It uses the Python standard library, Linux `/proc` and an available
`nvidia-smi`. It does not load CUDA or a model into the notebook kernel.

## What is measured

| Field | Meaning | Scope and limitation |
| --- | --- | --- |
| `host.sampled_peak_tree_rss_bytes` | Largest sampled sum of resident memory for the launched process and observed descendants | Shared pages can be counted once per process. This is not exclusive or proportional memory. |
| `host.largest_observed_process_hwm_bytes` | Largest observed Linux per-process resident high-water mark | It is a maximum of process high-water marks, not a simultaneous process-tree peak. An unobserved short-lived child can be missed. |
| `host.minimum_system_available_bytes` | Lowest observed system `MemAvailable` | Includes the effects of unrelated processes. |
| `gpu.sampled_peak_used_mib` | Largest observed used memory on the selected physical GPU | Whole-device accounting includes driver allocations, native CUDA libraries and other users of that device. |
| `gpu.minimum_sampled_free_mib` | Lowest sampled free device memory | Sampling may miss a shorter, lower point. |
| `gpu.first_sample_used_mib` | First valid used-memory sample | This is not a guaranteed pre-launch baseline. Allocations may already have started. |

The default interval is 0.2 seconds. A sampled maximum is a lower bound on the
true peak observed by that accounting system, not a safe upper bound. Linux
RSS accounting can itself be approximate. Device-wide GPU measurements complement
the existing PyTorch allocated/reserved counters; they cannot isolate the
command when other GPU work is running.

The monitor follows the process it launched and its observed descendants.
PID plus process start time prevents a reused PID from being treated as the
original child. It reads process identifiers, ancestry, start times and memory
fields, without reading command lines, environments or model contents.

## Colab behavior

`trellis-generate`, `one-shot` and optional local `image-prompt` commands get
GPU and host sampling. Hosted planning, hosted image generation, access checks
and checkpoint downloads do not need GPU telemetry. Motion Studio, action
generation and rig auditing request CPU-only sampling.

Each monitored attempt retains:

- A `*.resources.json` summary with completion status, return code, sample
  counts, observed peaks and limitations.
- A `*.resources.samples.jsonl` timeline with numeric observations.
- The timeline's SHA-256 in the summary; both files are hash-checked project
  artifacts and travel with the Drive mirror and project ZIP.

The raw timeline is capped at 100,000 rows by default. Aggregate measurements
continue after that cap, and `omitted_rows` records the missing timeline rows.
No automatic paid requests, inference retries, quality changes or downloads
are triggered by monitoring.

Missing `nvidia-smi`, an unsupported metric or the absence of a GPU produces
an explicit status and `null` measurements. **Unavailable GPU data is never
reported as zero VRAM consumption.** A CPU-only receipt is not a T4 benchmark.
If the GPU sampler exits or closes its stream before monitoring stops, valid
samples are retained but coverage is marked `partial`. The receipt records the
query's exit code, first/last sample times and stream-end time, distinguishing
an early failure from a sampler deliberately stopped during normal cleanup.

The child process's original failure remains the primary error. Finalization
of the monitor runs for successful, failed, timed-out and interrupted commands.
If finalization itself fails, the notebook preserves available partial rows
and logs that the receipt is incomplete. Abrupt termination of the whole Colab
VM can still prevent finalization or Drive synchronization.

## Standalone use

Run a command under the monitor from the repository root:

```bash
python forge/resource_monitor.py \
  --output run-01.resources.json \
  --interval 0.2 \
  --gpu-index 0 \
  -- python forge/trellis_forge.py --memory-profile 16gb doctor
```

That example checks the command path; a doctor command does not exercise full
inference. To measure a real generation, replace the command after `--` with
the exact generation invocation you intend to use. Preserve its generation
receipt alongside the memory receipt.

For a CPU operation:

```bash
python forge/resource_monitor.py \
  --output actions-01.resources.json --no-gpu \
  -- python forge/animation_library.py --output-root forge/outputs/actions
```

Choose a new output filename for every attempt. Existing summaries or sample
files are preserved. The CLI propagates the child's exit status and terminates
only its own launched process group when interrupted.

## Interpreting a T4 run

Keep the GPU model and total memory, software revision, reference-image hash,
generation settings, checkpoint identities, completed mesh and both receipts.
Report host RAM as well as VRAM. A run that produces a mesh after export is
stronger evidence than a loading-only observation; an OOM is also useful data
and must remain attached to its failed attempt.

Use minimum sampled free memory as an observed headroom measurement, with the
sampling limitation stated. Do not subtract the first sample and call the
result exclusive model memory. Do not call one passing reference a guarantee
for complex geometry or a different Colab allocation.

## Validation scope

[`tests/test_resource_monitor.py`](../tests/test_resource_monitor.py) starts
actual Python children and grandchildren that allocate memory, verifies
bounded raw logging while aggregates continue, records a failed command, and
checks packaging of the summary and raw samples. A fake GPU CSV executable
tests the sampling protocol and cleanup only. It is clearly a fixture, not a
measured GPU workload. No GPU is available in the development environment used
for this change.

## Accounting references

- [Linux kernel `/proc` documentation](https://docs.kernel.org/filesystems/proc.html)
  defines resident memory, process high-water marks and process start times.
- [NVIDIA System Management Interface documentation](https://docs.nvidia.com/deploy/nvidia-smi/index.html)
  defines the query fields, device selection and periodic CSV sampling.
