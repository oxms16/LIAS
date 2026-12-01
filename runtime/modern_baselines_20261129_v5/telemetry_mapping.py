"""Declared Orchid adaptation for the public artifact's missing collection code.

Not a claim to recover the author's unspecified 18-PMC selection. Real monitored
states, common fixed scales, across-active-jobs mean/SD and independent references.
"""
import numpy as np

FEATURES=['CPU_Utilization','Frequency','IPC','Misses','MBL','Virt_Memory','Res_Memory','Allocated_Core','Allocated_Cache']
SCALES=np.array([6400.,3200.,2.75,337291.,134829.4,9.151636e11,1.048566e11,64.,48.])
DEFINITION='Orchid-adapted-v1: nine real shared OSML monitor states; across-active-jobs mean/std18; common context for CPU/LLC/MBA'
REWARD='Orchid-adapted-v1: speedup=shared_IPC/independent_isolated_IPC; throughput=sum(speedup); fairness=min(speedup)/max(speedup); active jobs only'


def map_orchid(snapshot,isolated_ipc):
    jobs=snapshot['orchid_workloads']
    if not 1<=len(jobs)<=2:raise ValueError('One LC and optionally one active pressure workload required')
    raw=np.array([[job[k] for k in FEATURES] for job in jobs],dtype=float)
    if np.any(~np.isfinite(raw)) or np.any(raw<0):raise ValueError('Invalid real telemetry')
    normalized=raw/SCALES
    mean=normalized.mean(axis=0);std=normalized.std(axis=0)
    context=np.concatenate([mean,std]).reshape(1,18)
    contexts=np.stack([context,context,context])
    ipc=raw[:,2];alone=np.array(isolated_ipc,dtype=float)
    if alone.shape!=ipc.shape or np.any(~np.isfinite(alone)) or np.any(alone<=0):
        raise ValueError('Missing genuine independent isolated IPC for an active job')
    speedups=ipc/alone
    fairness=float(speedups.min()/speedups.max()) if speedups.max()>0 else 0.
    return dict(ipc=ipc.tolist(),isolated_ipc=alone.tolist(),contexts=contexts.tolist(),
                fair_reward=fairness,th_reward=float(speedups.sum()),
                reward_definition=REWARD,context_definition=DEFINITION)
