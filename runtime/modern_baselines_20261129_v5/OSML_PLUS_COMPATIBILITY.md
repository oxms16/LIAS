# OSML+ adapter compatibility

Source: Sys-Inventor-Lab/AI4System-OSML commit
`bd0eaa480a6a8bb67100f479dbd612fd5d0ce189`, specifically
`OSML+_on_server_with_Intel_Xeon_E5_2697_v4`, not the older OSML implementation.

The actual A/B/C checkpoints have architectures A:12-32-64-32-4,
B:14-32-64-32-1 and C actor:8-32-64-32-5. `export_osml_plus.py` reads real
variables and interprets the original MetaGraphDef inference subgraphs.
Independent PyTorch CPU forward checks use 64 inputs: subgraph differences are
zero; PyTorch/NumPy maxima are about 3.05e-5, 7.63e-6 and 1.19e-7.
The full TensorFlow runtime was not executed: verification used a read-only
Python checkpoint reader, graph interpreter and PyTorch. The identity file
records these actual backends. Runtime inference requires only NumPy; missing or
wrong-hash exports are rejected rather than replaced with random weights.

The adapter extracts the authors' manager methods by AST to avoid top-level
model, monitoring and logging side effects. Offline fixtures check initialization,
actor choice, B prediction, resource bounds and missing-input rejection.

This is a single-LC CPU/LLC adapter using pretrained frozen weights. The selected
E5-v4 branch already sets MBA_SUPPORT=False. Evaluation does not train C or refit
A/B. Original actor Normal(softmax,0.6) exploration is retained with a fixed
independent seed. Actor hidden linear layers retain the original absence of
ReLU; A/B retain three ReLU layers. Original normalization constants are retained.

LC is limited to 6 cores/12 ways within 10 cores/20 ways, leaving BE the rest.
Actual MiB per LLC way must come from the target machine. History length is five;
QoS/slack conditions follow the author implementation. Its intended 0.1 s
scheduling and 0.5 s latency updates require real acquisition, not renamed 1 s
records. The original weights were trained on E5-2697v4 and were not retrained
on this test machine.

Required inputs are all 12 A_FEATURES: CPU_Utilization, Frequency, IPC, Misses,
MBL, Virt_Memory, Res_Memory, Allocated_Cache, Allocated_Core, MBL_N,
Allocated_Cache_N and Allocated_Core_N, plus P99, actual allocation, unique sample
ID and provenance. Missing measurements are not confirmed absent-neighbor zeros.
Bandwidth, pqos miss units, memory fields and frequency require actual telemetry.

```bash
python check_osml_plus.py
python replay_osml_plus.py trace.json --output decisions.json
```

The trace root has `settings:{seed,mb_per_way,qos_ms}` and `observations` with
`features,p99_ms,cores,ways,sample_id,provenance`. Offline replay of another
controller's observations cannot produce a new OSML+ closed-loop P99 result.
