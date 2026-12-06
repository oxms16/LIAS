# Historical parameter studies
* sensitivity/: offline fixed-resource signal replays, event scores, per-run tables, aggregate results and recorded replay states. These use the historical mean absolute relative deviation IIE and smoothed-EIE UCL implementation; they do not validate later online monitoring revisions.
* sampling/: four calibration runs and eighteen tests comparing 1/2-second sampling and 5/8/10 counters. Counter subsets share physical 22-counter acquisition; results do not measure acquisition savings.
* learning/: twenty-four closed-loop runs comparing 10/20 valid learning samples at one-second sampling. Resumption times are measured after resource actions, not the next resource action. This does not test the current 0.5-second learning interval.

review/ preserves the audited analysis tables. recorded/ retains selected original frame, event, configuration and summary records under their original archive-relative paths. Raw perf files and individual-request arrays are excluded. manuscript_statistic_checks.json is a historical arithmetic cross-check, not evidence that these runs used the latest runtime.
