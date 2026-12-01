"""CPU/LLC OSML+ pretrained evaluation adapter; no OS or benchmark side effects.

Uses the author's actual A/B/C manager methods and validated exported checkpoints.
Hardware observations are required; this module never substitutes synthetic inputs.
"""
import ast
from collections import defaultdict,deque
from copy import deepcopy
import hashlib
import json
import logging
import time
from pathlib import Path
from types import SimpleNamespace
import numpy as np

ROOT=Path(__file__).resolve().parent
SOURCE=ROOT/'upstream/AI4System-OSML/OSML+_on_server_with_Intel_Xeon_E5_2697_v4'


def plain(value):
    if isinstance(value,np.ndarray):return value.tolist()
    if isinstance(value,np.generic):return value.item()
    if isinstance(value,dict):return {k:plain(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [plain(v) for v in value]
    return value


class Network:
    def __init__(self,name,metadata):
        path=ROOT/'osml_plus_models'/f'{name}.npz'
        if hashlib.sha256(path.read_bytes()).hexdigest()!=metadata['export_sha256'][path.name]:
            raise ValueError('Exported real checkpoint identity mismatch')
        self.data=np.load(path,allow_pickle=False)
        self.name,self.config=name,metadata['configuration']

    def raw(self,x):
        x=np.asarray(x,dtype=np.float32)
        for i in range(4):
            x=x@self.data[f'w{i}']+self.data[f'b{i}']
            if self.name!='C' and i<3:x=np.maximum(x,0)
        if self.name=='C':
            x=np.exp(x-np.max(x,axis=-1,keepdims=True));x=x/x.sum(axis=-1,keepdims=True)
        return x

    def use_model(self,values):
        features=self.config[f'{self.name}_FEATURES']
        lo=np.array([self.config['MIN_VAL'][k] for k in features])
        hi=np.array([self.config['MAX_VAL'][k] for k in features])
        return self.raw((np.array(values,dtype=float)-lo)/(hi-lo))


class Actor:
    def __init__(self,network,seed):
        self.network=network;self.rng=np.random.RandomState(seed+200000)
        self.calls=0;self.last_probabilities=None

    def choose_action(self,state):
        self.calls+=1
        self.last_probabilities=self.network.raw(state)
        # Author ActorNetwork.action uses Normal(softmax_probability,0.6),
        # including its nominal evaluation choose_action path.
        noise=self.rng.normal(self.last_probabilities,.6)
        return int(np.argmax(noise)),noise.tolist()


def author_methods(namespace):
    wanted={'use_model_A','use_model_B','adjust_using_model_B','use_model_C','get_normalized_features','model_C_reward'}
    tree=ast.parse((SOURCE/'program_mgr.py').read_text())
    cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='program_mgr')
    functions=[n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name in wanted]
    assert len(functions)==len(wanted)
    module=ast.Module(body=functions,type_ignores=[])
    exec(compile(module,str(SOURCE/'program_mgr.py')+'[selected_author_methods]','exec'),namespace)
    return {k:namespace[k] for k in wanted}


class OSMLPlus:
    def __init__(self,seed=42,mb_per_way=None,qos_ms=10.):
        if mb_per_way is None or mb_per_way<=0:
            raise ValueError('Supply actual target-platform MiB per LLC way, not the source platform constant')
        self.mb_per_way=float(mb_per_way);self.qos_ms=float(qos_ms)
        self.metadata=json.loads((ROOT/'osml_plus_models/identity.json').read_text())
        if self.metadata['variant']!='OSML+_on_server_with_Intel_Xeon_E5_2697_v4':
            raise ValueError('OSML+ identity required; legacy OSML is not accepted')
        self.config=self.metadata['configuration']
        self.models={name:Network(name,self.metadata) for name in ['A','B','C']}
        actor=Actor(self.models['C'],seed)
        self.actor=actor
        env=dict(np=np,time=time,defaultdict=defaultdict,deepcopy=deepcopy,
                 logger=logging.getLogger('osml_plus_adapter'),print_color=lambda *a:None,
                 N_CORES=6,N_WAYS=12,MB_PER_WAY=self.mb_per_way,MBA_SUPPORT=False,
                 SHARING=0,QOS_TARGET={'LC':self.qos_ms},
                 cache_2_way=lambda cache,unit:int(round(cache/unit)),
                 way_2_cache=lambda ways,unit:ways*unit,model_a=self.models['A'],
                 model_b=self.models['B'],model_c=actor,**self.config)
        manager_type=type('AuthorOSMLPlusManager',(object,),author_methods(env))
        self.manager=manager_type()
        self.program=SimpleNamespace(name='LC',core_len=3,way_len=8,A_points=None)
        self.manager.programs={'LC':self.program}
        self.manager.last_action=[]
        self.history=deque(maxlen=5);self.last_sample=None;self.initialized=False
        self.last_latency_report=None
        self.manager.resource_idle=self.resource_idle
        self.manager.allocate_diff=self.allocate_diff
        self.manager.get_features=self.get_features
        self.manager.get_neighbor_features=lambda name:[self.features[k] for k in self.config['A_FEATURES'][-3:]]
        self.manager.get_colocated_features=lambda names:{'LC':[self.features[k] for k in self.config['A_FEATURES']]+[self.latency]}
        self.manager.process_last_model_C_action=lambda:None
        self.manager.get_latency=lambda name:self.latency
        self.manager.get_latency_for_all=lambda:{'LC':self.latency}
        self.manager.get_slack=lambda name:np.mean(self.history)/self.qos_ms-1
        self.manager.get_under_provision_apps=lambda:['LC'] if self.under() else []
        self.program.is_under_provision=self.under

    def resource_idle(self,exclude=None):
        return dict(cores=6 if exclude else 6-self.program.core_len,
                    ways=12 if exclude else 12-self.program.way_len)

    def allocate_diff(self,name,action,propagate=True):
        c=self.program.core_len+action.get('cores',0)
        w=self.program.way_len+action.get('ways',0)
        if not 1<=c<=6 or not 1<=w<=12:raise ValueError('Author proposal outside configured allocation domain')
        self.program.core_len=c;self.program.way_len=w

    def get_features(self,names,keys):
        values=[self.features[k] if k!='QoS' else self.qos_ms/float(np.mean(self.history)) for k in keys]
        return {'LC':values} if isinstance(names,list) else values

    def met(self):
        return np.mean(self.history)<=self.qos_ms or self.latency<=self.qos_ms

    def under(self):
        return not self.met() and self.latency/np.mean(self.history)>.95

    def observe(self,features,p99_ms,cores,ways,sample_id,provenance,latency_report_id=None):
        if sample_id==self.last_sample or not provenance:raise ValueError('Unique real observation identity and provenance required')
        if not np.isfinite(p99_ms) or p99_ms<=0:raise ValueError('Positive real P99 required')
        if not 1<=cores<=6 or not 1<=ways<=12:raise ValueError('Actual allocation outside common domain')
        required=self.config['A_FEATURES']
        missing=set(required)-features.keys()
        if missing:raise ValueError('Missing actual OSML+ telemetry: '+str(sorted(missing)))
        if any(not np.isfinite(features[k]) or features[k]<0 for k in required):raise ValueError('Invalid telemetry')
        if features['Allocated_Core']!=cores or abs(features['Allocated_Cache']-ways*self.mb_per_way)>1e-6:
            raise ValueError('Telemetry/allocation identity mismatch')
        self.features=dict(features);self.latency=float(p99_ms)
        if latency_report_id is None or latency_report_id!=self.last_latency_report:
            self.history.append(self.latency);self.last_latency_report=latency_report_id
        self.last_sample=sample_id
        self.program.core_len=cores;self.program.way_len=ways
        before=[cores,ways];branch='hold'
        if not self.initialized:
            points=self.manager.use_model_A('LC')
            idle=self.resource_idle(exclude='LC')
            solution=points['OAA'] if all(points['OAA'][k]<=idle[k] for k in idle) else points['RCliff']
            self.manager.adjust_using_model_B('LC',dict(cores=solution['cores']-cores,ways=solution['ways']-ways))
            branch='author_A_initial_allocation';self.initialized=True
        elif self.under() or self.met() and np.mean(self.history)/self.qos_ms-1<-.2:
            self.manager.use_model_C('LC');branch='author_C_actor_and_B_prediction'
        return plain(dict(method='OSML+',variant='pretrained_CPU_LLC_single_LC_evaluation',
            target_cores=self.program.core_len,target_ways=self.program.way_len,
            measured_allocation=before,sample_id=sample_id,provenance=provenance,branch=branch,
            model_A_points=deepcopy(self.program.A_points),
            actor_calls=self.actor.calls,actor_probabilities=self.actor.last_probabilities.tolist() if self.actor.last_probabilities is not None else None,
            last_author_action=deepcopy(self.manager.last_action[-1]) if self.manager.last_action else None,
            online_training=False,hardware_verified=False))
