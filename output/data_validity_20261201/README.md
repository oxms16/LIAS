# Recorded counter validity audit
This audit covers 384 selected formal run folders, not every dataset in the study. It excludes historical characterization, profiling, technical checks and incompatible schemas.

There are 253 invalid event observations among 1,399,128 complete event observations (0.018083%), and 77 invalid complete frames among 68,344 complete frames (0.112665%). There are also 2,291 incomplete frames. These are different denominators. Monitoring-off runs can have no counter records. Do not interpret the absence of records as zero invalid measurements.

The result does not substantiate a study-wide upper bound of 0.0018%. Per-run hashes, invalidity reasons and family totals are preserved in formal_evaluation_validity.json. Raw perf logs are not included.
