#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
/home/yfqiao/miniconda3/bin/python - <<'PYTHON'
import json,subprocess
from pathlib import Path
p=Path.cwd();out=dict(started=(p/'experiment_started.json').exists(),planned=24,completed=0,acquisition_complete=False,official_model_verification_pending=True)
root=None
if (p/'latest_run.txt').exists():
    root=Path((p/'latest_run.txt').read_text().strip());out['root']=str(root)
    out['completed']=sum(json.loads(q.read_text()).get('status')=='passed' for q in (root/'data').glob('evaluation_*/summary.json'))
    if (root/'data/progress.json').exists():out['progress']=json.loads((root/'data/progress.json').read_text())
if root and (p/'completion.json').exists():out['acquisition_complete']=Path(json.loads((p/'completion.json').read_text())['root'])==root/'data'
if (p/'official_model_verified.json').exists():
    v=json.loads((p/'official_model_verified.json').read_text());out['official_model_verified']=v['official_model_verified'];out['official_model_verification_pending']=not v['official_model_verified']
exists=subprocess.run(['tmux','has-session','-t','=tpds_mixed_svm_1114'],capture_output=True).returncode==0
out['tmux_session_exists']=exists
if exists:out['tmux_pane']=subprocess.check_output(['tmux','display-message','-p','-t','=tpds_mixed_svm_1114:0.0','#{pane_dead}|#{pane_dead_status}|#{pane_current_command}'],text=True).strip()
if (p/'experiment_exit.json').exists():out['exit']=json.loads((p/'experiment_exit.json').read_text())
out['log']=str(p/'experiment_run.log');print(json.dumps(out,indent=2))
PYTHON
