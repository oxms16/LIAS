# Offline screening of existing EIE records

These local tools inspect existing archives without SSH, Docker, PMU access,
CPU/CAT changes or new benchmark runs. They are not online experiment entry points.
`plan.json`, `extension_plan.json` and `final_plan.json` describe the original
subset/ratio screening, 22-counter diagnostics and final candidate/2x2 ablation.

Run `screen.py`, `extend.py` and `finalize.py` only with new output directories.
The original 45 acquisitions comprise 24 earlier fixed-source runs, 12 newer
fixed-resource runs and nine B/I/C runs truncated before their first action.
The 144 input hashes and 4044 stored formula frames were checked. Full candidate,
event, 42-ratio and native-unit/floor diagnostics are retained. Results already
examined are development evidence, not blind independent confirmation.

The preferred auxiliary candidate combines `resource_stalls.any` and
`cycle_activity.stalls_l1d_miss`, normalized by instructions in the same frame.
Each uses a 20-frame initial reference, alpha 0.3, the original raw-window-20
UCL and three-frame confirmation. This is a separate signal with its own UCL.
CPU coverage and internal-load cross-response require validation; this screening
does not qualify a production replacement. `audit_selected.py` independently
rebuilds four combinations with NumPy: 11,592 observations and 114 actual edges
were checked, and the 144 inputs matched the saved remote copies.
