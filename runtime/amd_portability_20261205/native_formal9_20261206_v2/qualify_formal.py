"""Static exclusion, real trace replay, I/C identity and paired-matrix checks."""
import math
from pathlib import Path
from types import SimpleNamespace
from common_io import BASE,read,sha,save
from controller import Joint
from policy_adapter import make_controller
from detector_bank import Bank
import qualify_realBE_offline
from analyze_formal import summarize
from terminal_observation import censor_ticket


def main():
    qualify_realBE_offline  # Imported checks executed on import, no hardware.
    plan=read(BASE/'plan.json');adapter=read(BASE/'adapter.json')
    parent=BASE.parent/'native_realbe_technical_20261206'
    for name in ('controller.py','signals_live.py','moving_signals.py','detector_bank.py','native_perf.py',
                 'rf_inference.py','model_arrays.npz','model_identity.json','adapter.json','productive_BE.py'):
        assert sha(BASE/name)==sha(parent/name),name
    assert len(plan['cases'])==9
    assert [(c['seed'],c['mode']) for c in plan['cases']]==[(s,m) for s,ms in [(6501,'SIC'),(6502,'ICS'),(6503,'CSI')] for m in ms]
    assert all(c['expected_records']==600*65+1800*(600-65)==1002000 for c in plan['cases'])
    class AlarmBank:
        def __init__(self):self.members={};self.streak=0;self.previous=False;self.last=None
        def observe(self,f,common):
            return dict(original10=dict(alarm=True,ready=True),stall2_per_instruction=dict(alarm=True,ready=True)),{}
        def snapshot(self):return {}
    static=make_controller(plan,.1,AlarmBank(),'S',1)
    for i in range(10):
        frame=dict(stream_frame_id=i,valid=True,begin_seconds=i,end_seconds=i+1,observed_seconds=i+1)
        _,_,decision=static.observe(frame,dict(state='observed',iie=.2,ucl_ready=True),None,2,8)
        assert decision['ticket'] is None and not decision['rf_requested'] and not decision['iie_requested']
    assert static.s3.count==3 and not static.s3.epochs and static.s3.tau==.1
    blocked=0
    for method in ('resolve','finish'):
        try:getattr(static,method)({})
        except AssertionError:blocked+=1
    assert blocked==2
    static=make_controller(plan,adapter['initial_tau'],Bank(adapter),'S',6495)
    source=parent/'runs/xapian_freqmine_C_s6495/frames.jsonl'
    replayed=0
    for line in source.read_text().splitlines():
        row=__import__('json').loads(line)
        if 'signals' not in row or not .8<=row['interval_seconds']<=1.5:continue
        _,_,decision=static.observe(row,row['signals'],None,2,8)
        assert decision['ticket'] is None and not decision['rf_requested'];replayed+=1
    assert replayed>=100 and not static.s3.epochs
    for mode in 'IC':assert type(make_controller(plan,adapter['initial_tau'],Bank(adapter),mode,6501)) is Joint
    ledger=[]
    for mode in 'IC':
        for reason in ('LC_completed_before_resource_request','LC_completed_before_actuator','LC_completed_during_RF_observation'):
            control=make_controller(plan,adapter['initial_tau'],Bank(adapter),mode,6501)
            ticket=dict(id=1,action_role='counter_triggered');control.pending=dict(ticket)
            censor_ticket(control,ticket,None,ledger,1.,reason)
            assert control.pending is None and not control.s3.epochs and control.s3.tau==adapter['initial_tau']
    assert len(ledger)==6 and all(not row['resource_action_applied'] for row in ledger)
    fake=[dict(seed=c['seed'],mode=c['mode'],P99_ms={'S':10.,'I':8.,'C':5.}[c['mode']],BE_throughput={'S':100.,'I':90.,'C':95.}[c['mode']]) for c in plan['cases']]
    result=summarize(fake)
    assert len(result['paired_vs_static'])==6
    for pair in result['paired_vs_static']:
        assert math.isclose(pair['P99_change_percent'],-20. if pair['mode']=='I' else -50.)
        assert math.isclose(pair['BE_throughput_change_percent'],-10. if pair['mode']=='I' else -5.)
    rejected=False
    try:summarize(fake[:-1]+[fake[0]])
    except AssertionError:rejected=True
    assert rejected,'Duplicate/missing seed pair must fail'
    record=dict(passed=True,source_manifest_sha256=sha(BASE/'source_manifest.json'),
        methods=['S','I','C'],paired_cases=9,static_alarm_frames=10,static_real_trace_frames=replayed,
        static_action_entrypoints_blocked=2,I_C_identity_verified=True,paired_statistics_checked=True,
        duplicate_pair_rejected=True,formal_hardware_started=False)
    record['normal_terminal_observation_checks']=6
    save(BASE/'formal_offline_qualification.json',record)
    print(__import__('json').dumps(record,indent=2))


if __name__=='__main__':main()
