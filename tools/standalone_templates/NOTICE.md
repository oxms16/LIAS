# Attribution and license status

This package is extracted from the LIAS research artifact for *Quantifying
Colocation Interference via Performance Counters in Multi-tenant Clouds*:
https://github.com/oxms16/TPDS_interference

Algorithm source origins and their hashes are recorded in
`provenance/algorithm_sources.json`. Original model identity files accompany the
three frozen NumPy RF exports. Model arrays are copied without retraining or
modification. Synthetic regression vectors are software checks, not measured
classification accuracy evidence.

The project owners have not selected a project license. This notice does not
grant redistribution or modification rights. Obtain the owners' permission or
an agreed license for uses requiring such rights.

NumPy is installed separately and retains its own license. Setuptools is a build
dependency. Scikit-learn produced the historical RF models but is not required
for inference here. No benchmark binary, Docker image, Linux perf/pqos executable,
or upstream scheduling baseline is redistributed in this standalone package.
