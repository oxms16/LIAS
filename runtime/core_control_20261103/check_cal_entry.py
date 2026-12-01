"""One isolated smoke of the no-BE observer path; not one of the six calibrations."""
import argparse
import contextlib
import fcntl
from pathlib import Path
from common import ROOT,HERE,protocol,identities,load_base,asset_check,save,sha
from run_cases import run_case


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path,required=True);parser.add_argument('--execute',action='store_true')
    a=parser.parse_args()
    if not a.execute:parser.error('--execute required')
    out=a.out.resolve();out.mkdir(parents=True,exist_ok=False)
    p=protocol();frozen=identities();asset_check()
    case={'id':'entry_cal_q600_s553','mode':'B','observer':True,'seed':553,'with_be':False,
          'high_qps':600,'switch_seconds':p['calibration_switch_seconds'],'high_seconds':p['calibration_high_seconds'],
          'role':'development calibration-entry smoke; excluded from numeric tau calibration'}
    save(out/'protocol.json',{**p,'phase':'preflight_calibration_entry','cases':[case],'tau':None})
    save(out/'manifest.json',{'source_identities':frozen,'entry_driver_sha256':sha(__file__),'phase':'preflight_calibration_entry'})
    with contextlib.ExitStack() as stack:
        for path in [ROOT/'xapian_experiment.lock',HERE/'acquisition.lock']:
            f=stack.enter_context(path.open('a'));fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        r=run_case(out,case,p,None,load_base(),frozen)
        save(out/'batch_summary.json',{'planned':1,'completed':1,'passed':int(r['status']=='passed'),'all_passed':r['status']=='passed'})
        if r['status']!='passed':raise RuntimeError('Entry check failed; retain attempt, no retry')
