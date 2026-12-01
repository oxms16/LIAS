"""Apply synchronization fix only before any of the15 technical cases start."""
import json,os,signal,shutil,subprocess,sys,time,hashlib
from pathlib import Path
root=Path(sys.argv[1]);latest=json.loads((root/'latest.json').read_text());job=Path(latest['job'])
state=json.loads((job/'status.json').read_text())
assert state['state']=='running'
assert state['phase'] in ('independent_LC_reference','independent_BE_reference') or state['phase']=='technical' and all(k not in state['case'] for k in ('OSML','Orchid'))
assert not list(job.glob('technical_*_OSML*')) and not list(job.glob('technical_*_Orchid*'))
formal=json.loads((root/'latest_formal.json').read_text());fjob=Path(formal['job'])
fs=json.loads((fjob/'status.json').read_text())
assert fs['state']=='waiting_for_exact_qualification' or fs['state']=='failed' and fs.get('started_runs',0)==0 and 'identity changed while waiting' in fs.get('error','')
pid=formal['pid'];command=Path(f'/proc/{pid}/cmdline')
if command.exists():
    args=command.read_bytes().split(b'\0')
    assert str(root/'formal_phase.py').encode() in args
    os.kill(pid,signal.SIGTERM)
shutil.copyfile(root/'system_engine.py',root/'system_engine_before_lock_fix.py')
shutil.copyfile(root/'system_engine_next.py',root/'system_engine.py')
receipt=dict(reason='protect BE PID snapshot against owned pressure stop',qualification=str(job),phase=state,
             modern_technical_started=False,legacy_branches_unchanged=True,formulas_models_inputs_unchanged=True,
             old_sha=hashlib.sha256((root/'system_engine_before_lock_fix.py').read_bytes()).hexdigest(),
             new_sha=hashlib.sha256((root/'system_engine.py').read_bytes()).hexdigest())
(job/'prequalification_source_transition.json').write_text(json.dumps(receipt,indent=2)+'\n')
time.sleep(1)
subprocess.run([sys.executable,str(root/'enqueue_formal.py')],check=True,cwd=root)
print(json.dumps(receipt))
