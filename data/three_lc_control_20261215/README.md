# Three-LC resource-control experiment

The original server files under `runs/` cover 12 runs using seeds 7051, 7053,
and 7055, with sequential and simultaneous RPS increases under fixed and
online resource control.

Each run includes the original perf logs, online event and latency reports,
application logs, plan, effective configuration, source hashes, observer
snapshots, original summaries, and restoration records. The effective
configuration records an initial two cores and four LLC ways for each LC.
The online configuration allows three cores and five ways per LC. The fixed
configuration retains the initial allocation. Seed 7051 online plans predate
the explicit resource-control label.

The [experiment source files](../../runtime/three_lc_control_20261215/) retain
their original server directory layout. Running these files requires the
original Linux host setup and benchmark assets. The files and summaries were
copied from the server without recomputing results.
