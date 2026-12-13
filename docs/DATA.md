# Included data and interpretation

The [Xapian parameter sensitivity release](../data/parameter_sensitivity_20261211/README.md)
contains 60 original event runs and 30 supplementary no-pressure RF controls,
with compact evidence bundles, a 90-run index, event-level figure source data,
and a verification script. The RF controls use different seeds and are not
paired RF classifications of the original events; no resource actions were
executed. See the linked scope and provenance notes before combining results.

Included data are measured source tables, compact recorded traces, frozen model
arrays, training matrices, model metadata and result summaries. They are not
generated from simulated performance data.

* `output/BC_revision_20261124/BC_evidence.json` holds 60 recorded fixed-resource
  runs. The supplied analysis recomputes 122,520 relative-deviation terms,
  8,627 EIE values, 7,487 UCL values and 4,286 IIE values. It is a signal-level
  check, not a fresh audit of every raw perf line or request latency.
* Joint-control `.tar.gz` files hold periodic reports, driver events and summaries.
  They are data archives, not executable downloads. The compact main figure uses
  108 common runs and examples; the larger source set contains 126 runs.
* The baseline comparison has 45 physical runs and one declared seed per
  application/scenario/method. Do not treat time samples as independent runs.
* RF training matrices carry `X`, `y`, `case` and ordered `features`. The model
  export check uses training inputs only to verify serialization equivalence.
  It does not report those scores as held-out accuracy. Independent RF results
  are supplied separately.
* The six-app RF figure uses the 402-input Xapian configuration subset. Its
  99.00% differs from the pooled 2813-input validation accuracy. Both scopes must
  remain explicit.
* The six-app overhead data include all-request distribution summaries and
  per-run metrics, not all original request-latency arrays. Hidden outlier symbols
  in paper boxplots do not mean requests were removed.

The complete raw perf logs, all individual request arrays, historical profiling
datasets and benchmark inputs are not included in this repository. No external
data URL is claimed before the authors publish one. For a full raw-data release,
preserve the existing run IDs and original hashes, and publish bulky data as a
separate versioned artifact with a stable URL. Releasing this repository alone
does not establish that all raw traces have been released.

See [the December 6 experimental data update](EXPERIMENT_DATA_UPDATE_20261206.md) for additional event, classifier, joint-control, parameter and validity evidence.
