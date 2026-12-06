# Classifier comparison and independent tests
The root metrics/predictions/results/protocol files reproduce the historical 720-frame Moses dataset and run-held-out comparisons. This is separate from the completed prospective experiment under prospective_v1 and final_results.

The prospective experiment completed 24 technical and 72 formal runs: six applications, four classes and three seed blocks, with 2,160 scored inputs. final_snapshot.json preserves recorded scoring inputs; models_frozen.json and frozen model files preserve the model identity. final_results contains predictions, per-run, per-seed, per-application and per-class metrics. Failed preparation attempts are not formal retries. Partial snapshots are historical checkpoints, superseded by final_snapshot.json and completion.json.

RF_table is the 30-tree historical-table configuration; RF_system_refit is the 100-tree system configuration. The final mean accuracies are 86.30% and 88.89%, respectively; SVM reaches 91.11%. This evidence does not support a universal RF accuracy advantage. Do not treat adjacent frames as independent experimental replicates. Historic feature-selection independence remains unproven.

The scoring scripts preserve the experimental implementation and source environment references. final_statistics.py writes a new final_results directory, so run it in a copy with a fresh output destination. Original raw perf/request arrays and the full training-source archives are not included. Frozen joblib files require the matching trusted Python/scikit-learn environment.
