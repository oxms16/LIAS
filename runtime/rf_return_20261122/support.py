"""Whole workspace identity, idle ownership and per-app immutable asset guards."""
import sys
from pathlib import Path
from design import HERE,ROOT,APP_NAME,CORE,PREP,OLD,TAU,read,save,sha,parameters
from common import META,command,inspect,MODEL,RF_FEATURES,IMAGE,Signals,load_base,asset_check
sys.path.insert(0,str(ROOT/'iie_policy_20261104_v2'));sys.path.insert(0,str(HERE));protocol=parameters
def identities():
    deps=[PREP/'be_readiness.py',PREP/'mechanisms.py',OLD/'perf_frames.py',OLD/'perf_lifecycle.py',TAU/'audit_batch.py',
        ROOT/'eie_screen_20261106/screen.py',ROOT/'iie_policy_20261104_v2/clock_guard.py']
    return dict(new_sources={n:sha(HERE/n) for n in read(HERE/'source_files.json')},
        dependencies={p.relative_to(ROOT).as_posix():sha(p) for p in deps},model_sha256=sha(MODEL))
def state():
    b=load_base();paths=read(HERE/'app_specs.json')[APP_NAME]['original_assets'];files={n:command(['docker','exec',APP_NAME,'sha256sum',b.APP+'/'+n]).split()[0] for n in b.FILES}
    originals={n:command(['docker','exec',APP_NAME,'sha256sum',b.APP+'/'+n]).split()[0] for n in paths}
    active={n:bool(b.app_pids(n)) for n in ['xapian','moses','img-dnn']}
    active.update({n:marker in command(['docker','top',n,'-eo','pid,comm']) for n,marker in [('FM','freqmine'),('SC','streamcluster')]})
    return dict(resources=b.snapshot(APP_NAME),numa=inspect(APP_NAME)['HostConfig']['CpusetMems'],files=files,originals=originals,
        CAT=command(['sudo','-n','pqos','--iface=os','-s']),active_benchmarks=active,
        owned_witness=command(['docker','ps','-aq','--filter','label=lias.core_control']).strip(),
        owned_pressure=command(['docker','ps','-aq','--filter','label=lias.typed_pressure']).strip(),
        cpu_pmu_mux_interval_ms=Path('/sys/bus/event_source/devices/cpu/perf_event_mux_interval_ms').read_text().strip())
def require_idle(s):
    assert not any(s['active_benchmarks'].values()) and not s['owned_witness'] and not s['owned_pressure'],'Benchmark active or owned job retained'
    assert s['resources']['cpuset']=='0-2' and s['resources']['memory_limit']==16*1024**3 and s['resources']['cpu_quota']==0 and s['numa']=='0'
