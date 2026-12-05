# Shared control changes, 2026-11-03

The protocol defines A/B/C/I, initial fixed references, common budgets,
on-demand RF gaps and an independent 6+12 calibration/evaluation workflow.
`controller.py` requires fresh RF samples, validates single-use tickets,
merges requests and enforces limits. `check_controller.py` checks these rules.

`audit_completed.py` independently rebuilds causal references, absolute EIE,
raw-window UCL and signed IIE, checks three-interval confirmation, replays RF
vectors and checks action order, budgets and input timing. `check_cal_entry.py`
uses independent seed 553 to check the observer path. `check_workflow.py` uses
explicit synthetic fixtures to verify calibration/evaluation separation,
highest-qualifying-level selection and refusal to overwrite outputs.

Version 2 separates the evaluation Reporter from synchronous RF so reporting
is not blocked. The independent input driver remains separate. It records
polling and enforces a 0.9 s maximum gap. Updated source identities and new
preflight/calibration checks are required; version-1 qualification is not reused.
