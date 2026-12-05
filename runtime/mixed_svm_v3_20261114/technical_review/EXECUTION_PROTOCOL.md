# Mixed-source recognition protocol, 2026-11-14

This fixed-resource diagnostic design tests whether IIE and EIE/A plus one
frozen SVM retain request-growth and external-stress information simultaneously.
It does not add a combined-source classifier label or interpret SVM class zero
as intrinsic pressure. Request/stress truth is used only for scoring.

Eight inputs are normal, request-only, CPU/cache/memory-only, and request growth
combined with each stress. Each uses seeds 2801/2802/2803 (24 runs), technical
seed 2851, 15 s warm-up at 600 QPS and 240 s nominal measurement. Dynamic QPS
is 600 to 1800 at 60 s and back at 180 s. Stress is active at 90-150 s. Thus
only request-first ordering is covered. Measurement totals are 5,184,000 requests
plus 216,000 warm-up. LC uses 3 cores/8 ways, ten threads, 16 GiB and NUMA0;
the 10-core/20-way budget leaves an idle 7-core/12-way witness.

CPU stress is three int64 workers on cores 0-2; cache is one 16 MiB worker on
6-9 sharing LC's high eight ways via COS3; memory is two 512 MiB write64 workers
on 6-9 with complementary LLC and common socket memory. Stress intensity and
placement are not tuned to predictions.

Continuous diagnostic observations contain IIE, EIE, A and SVM predictions from
the same intervals. The original joint gate is recorded separately as shadow
routing; it does not collect fresh post-alarm samples or execute actions. Missing
calls remain null, not class zero. Validity, unknown states, 15 s primary and
30 s supplementary event windows, onset edges, persistent states and source
confusion are reported separately. An alarm alone does not establish correct
identification of both sources. Post-stress source errors remain errors even
when latency stays high.

The SVM retains its original ten scaled-count inputs and training scaler.
Thirty collected events are independently projected onto the 22 main and ten
classifier events; missing values are never filled. Earlier 22-event archives
lack eight required classifier counters and cannot establish this experiment.
Three-frame confirmation, signed IIE and initial fixed references are retained
for this diagnostic batch. There are no resource actions or post-action learning.

The final v3 collector temporarily sets PMU multiplexing to 1 ms while retaining
1 s output and the original 10% runtime gate, then restores the saved setting.
Earlier failed collectors remain archived. Four completed technical runs and
original-model checks qualify the documented final entry; they are separate
from the 24-run evaluation. Further B/I/C action experiments are not started by
this protocol and require independent qualification, fresh RF/SVM sampling and
explicit class-zero handling.
