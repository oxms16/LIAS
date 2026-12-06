"""Freeze all45 cases and scoring rules before computing any candidate score."""
from common import *
def main():
    BASE.mkdir(parents=True,exist_ok=True);assert not (BASE/'plan.json').exists()
    p=read(SOURCE/'protocol.json');assert len(p['cases'])==45 and p['tau']==1.2752883031965818
    assert read(SOURCE/'read_only_audit.json')['passed'] and read(SOURCE.parent/'local_audit.json')['passed']
    manifest={};total=0
    def add(f):manifest[f.relative_to(ROOT).as_posix()]=sha(f)
    for name in ['protocol.json','manifest.json','read_only_audit.json','analysis/analysis.json']:add(SOURCE/name)
    for c in p['cases']:
        d=SOURCE/c['id'];s=read(d/'summary.json');assert s['status']=='passed' and all(s['checks'].values()) and not s['actions'] and s['RF_calls']==0
        assert c['initial_cores']==3 and p['initial_ways']==8 and s['tau']==p['tau'];total+=s['requests']
        for name in ['case.json','summary.json','frames.jsonl','driver_events.json','reports.json']:add(d/name)
    assert total==10152000
    for f in [ROOT/'experiments/eie_screen_20261106/screen.py',ROOT/'experiments/core_abci_20261103/mechanisms.py',ROOT/'experiments/eie_validate_20261109/analyze.py']:add(f)
    plan=dict(version='one-factor-existing45-v1',date='2026-11-16',source=SOURCE.relative_to(ROOT).as_posix(),physical_runs=45,measurement_requests=total,
        evaluation_seeds=[1601,1602,1603],configurations=configurations(),default_tau=p['tau'],baseline_frames=20,
        baseline_rule='First20valideligibleROI samples;retain initialmu. Original10 EIE abs-mean, first-raw EWMA;raw-window populationstd+1e-6; no gap resets of EWMA/window.',
        isolation='Change W/alpha/L only on originalEIE;A always default. IIE readiness retains common20 UCL gate;onlyk andtau multiplier affectIIE. k varies originalEIE andIIE,notA.',
        event_rule='Actual new-edge timestamps within15s,one-to-one to corresponding onsets;secondary30s. Coverage>=80percent from complete ready intervals;unknown excluded explicitly,notnegative.',
        negative_windows='Original15sgrid ROI45..240,exclude overlap with matching onset15s. Report new-edgewindowFPR separately from stable controlled-state alarm duration.',
        stable_rule='Fullinterval contained in controlled state;exclude intervals within2s of any driver event. Describe normal, QPS-only,external-only,mixed contexts separately.',
        recovery_rule='For externaloff andQPSdown,30s window,>=80percent ready;first3fullcontiguousreadybelowthreshold intervals,constant3 across allsettings. Retain remaining controlled-source context.',
        scoring_time='Clip new-edge evaluation to nominalROI240 as sourceprotocol;rawlateframes retained separately.',
        performance_scope='Detection replay only;no new LC P99,BE times,RF classifications orresource action claims.',
        sample_status='Previously inspected development traces,not new independent validation. No model refit/PC selection/default retuning.',
        inputs=manifest)
    save(BASE/'plan.json',plan);print(__import__('json').dumps(dict(frozen=True,cases=45,configs=len(plan['configurations']),input_files=len(manifest))))
if __name__=='__main__':main()
