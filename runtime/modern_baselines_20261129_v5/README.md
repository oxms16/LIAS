# Modern baseline preparation

This preparation snapshot contains OSML+ and Orchid decision adapters and
offline checks. Its preparation status predates the completed 45-run scheduling
comparison; current result tables are under `data/baselines/` at the repository
root. Synthetic adapter checks do not establish latency or throughput results.

```bash
python check_osml_plus.py
python check_orchid.py
python check_plugins.py
python replay_osml_plus.py trace.json --output decisions.json
python orchid_adapter.py orchid_synthetic_trace_input.json --output orchid_decisions.json
```

OSML+ uses real exported A/B/C weights. Runtime inference requires NumPy;
checkpoint conversion dependencies are not online requirements. The selected
OSML+ branch, upstream commits and adapter differences are in the COMPATIBILITY
documents. Orchid requires explicitly measured context/reward inputs; missing
inputs must not be filled with zero or interpreted as hardware qualification.
Hardware jobs require the documented dedicated environment, original upstream
files and matching technical qualification.
