"""Application adapters with full executable identity and owned-startup cleanup."""
import json,subprocess
from pathlib import Path
from design import APP_NAME
APP='/home/OSML_Artifact/apps/tailbench-v0.9/'+APP_NAME
FILES=['RPS_NOW','latency_of_last_second.txt','lats.bin']+(['moses.ini'] if APP_NAME=='moses' else [])
def command(args,timeout=30):return subprocess.run(args,check=True,capture_output=True,text=True,timeout=timeout).stdout
def app_pids(container):
    executable={'xapian':'xapian_integrated','moses':'moses_integrated','img-dnn':'img-dnn_integrated'}[container];result=[]
    for line in command(['docker','top',container,'-eo','pid,comm,args']).splitlines()[1:]:
        fields=line.split(None,2)
        if len(fields)==3 and Path(fields[2].split()[0]).name==executable:result.append(int(fields[0]))
    return result
def snapshot(container):
    d=json.loads(command(['docker','inspect',container]))[0];h=d['HostConfig']
    return dict(container_id=d['Id'],image=d['Image'],cpuset=h['CpusetCpus'],memory_limit=h['Memory'],cpu_quota=h['CpuQuota'],
        cpu_period=h['CpuPeriod'],online_cpus=Path('/sys/devices/system/cpu/online').read_text().strip())
def owned_app_pids(case,expected,p):
    result=[]
    for pid in app_pids(APP_NAME):
        raw=subprocess.run(['sudo','-n','cat',f'/proc/{pid}/environ'],check=True,capture_output=True).stdout
        env=dict(x.split('=',1) for x in raw.decode().split('\0') if '=' in x)
        if all(env.get(k)==str(v) for k,v in dict(TBENCH_RANDSEED=case['seed'],TBENCH_MAXREQS=expected,
            TBENCH_QPS=p['low_qps'],TBENCH_WARMUPREQS=p['low_qps']*p['warmup_seconds']).items()):result.append(pid)
    return result
def parse_report(payload):
    f=payload.strip().splitlines()
    if len(f)!=3 or not f[1].startswith('RPS:'):raise ValueError('Unknown periodic report')
    return dict(harness_timestamp=f[0],completed_since_last_report=int(f[1][4:]),p99_ns=int(f[2]),p99_ms=int(f[2])/1e6)
def prepare_config():
    if APP_NAME=='moses':
        script="from pathlib import Path; p=Path(%r); p.joinpath('moses.ini').write_text(p.joinpath('moses.ini.template').read_text().replace('@DATA_ROOT',%r))"%(APP,APP+'/../tailbench.inputs')
        command(['docker','exec',APP_NAME,'python3','-c',script])
def launch(p,case,expected):
    env=dict(TBENCH_QPS=p['low_qps'],TBENCH_MAXREQS=expected,TBENCH_WARMUPREQS=p['low_qps']*p['warmup_seconds'],
        TBENCH_MINSLEEPNS=100000 if APP_NAME=='xapian' else 10000,TBENCH_RANDSEED=case['seed'])
    if APP_NAME=='xapian':env['TBENCH_TERMS_FILE']=p['input_root']+'/xapian/terms.in'
    if APP_NAME=='img-dnn':env['TBENCH_MNIST_DIR']=p['input_root']+'/img-dnn/mnist'
    args=['docker','exec','--workdir',APP]
    for k,v in env.items():args+=['--env',f'{k}={v}']
    if APP_NAME=='xapian':return args+[APP_NAME,APP+'/xapian_integrated','-n',str(p['threads']),'-d',p['input_root']+'/xapian/wiki','-r','1000000000']
    if APP_NAME=='moses':return args+[APP_NAME,APP+'/bin/moses_integrated','-config',APP+'/moses.ini','-input-file',p['input_root']+'/moses/testTerms',
        '-threads',str(p['threads']),'-num-tasks',str(expected+p['low_qps']*p['warmup_seconds']),'-verbose','0']
    return args+[APP_NAME,APP+'/img-dnn_integrated','-r',str(p['threads']),'-f',p['input_root']+'/img-dnn/models/model.xml','-n','100000000']
