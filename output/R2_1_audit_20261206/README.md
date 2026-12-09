# Mixed-cause event and action audit
Retrospective analysis of 126 recorded B/I/C runs, including 27 mixed runs per policy; no new hardware runs were performed by this audit. B evaluates the implemented external-interference handling path and is not a strict EIE-only ablation.

Run from the repository root:
```
python output/R2_1_audit_20261206/analyze_existing.py
python output/R2_1_audit_20261206/event_decision_metrics.py
```
The scripts use the existing archives in output/figures/bic90_fig13_style.
Read event_scoring_protocol.txt first. FPR uses negative event windows, not all time samples. Delays condition on detection; lead times can be negative. RF-only action matching excludes joint IIE actions and boundary samples, and is not an overall incorrect-mitigation rate. audit_findings.txt is an earlier audit; its missing-scoring status is superseded by event_decision_metrics.csv.
