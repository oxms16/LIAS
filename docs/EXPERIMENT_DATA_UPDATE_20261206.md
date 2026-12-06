# Experimental data update (2026-12-06)

| Evidence | Location | Boundary |
|---|---|---|
| Mixed-cause event/action audit | output/R2_1_audit_20261206 | Retrospective 126 runs; event-window scoring |
| Classifier comparisons | data/classifier_comparison_20261205 | Historical reproduction plus completed 72-run prospective test |
| Full B/I/C aggregation | output/E_all189_20261204 | 189 unique runs, 63 triplets |
| Historical parameter studies | data/parameter_studies_20261116 | Replays, 22 sampling/calibration and 24 learning runs |
| Counter validity audit | output/data_validity_20261201 | Selected formal batches; explicit frame/event denominators |

No new hardware experiment was started for this repository update. Runtime code, models used by existing result families and manuscript text are unchanged. The new prospective classifiers are published separately and do not replace runtime models. Data files preserve source values and run identities. The validity audit does not support the draft response's 0.0018% bound. The prospective classifier test was completed before this update; earlier candidate-only notes are historical.


Offline checks: `python tools/verify_experiment_data.py` verifies all added source hashes, all 15,120 prospective classifier predictions, and the 189-run/63-triplet inventory. The event audit commands are listed in its README. Source collection scripts require the original experiment environment; no hardware collection is needed for these checks.
