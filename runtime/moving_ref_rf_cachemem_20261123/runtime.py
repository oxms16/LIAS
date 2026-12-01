"""Owned perf sessions, complementary resource actuator and independent driver."""
import json
import math
import re
import subprocess
import threading
import time
from pathlib import Path
from common import APP_NAME, command, inspect, save, PerfFrames, stop_perf, partition, cpu_set


class Session:
    def __init__(self, root, kind, index, events, pid, start, p, interval_ms=1000):
        self.out=root/f'{kind}_{index:03d}';self.out.mkdir()
        self.kind,self.index,self.start,self.p=kind,index,start,p
        self.interval_ms=interval_ms
        self.log=(self.out/'launcher.log').open('w')
        self.started=time.monotonic();self.stop_requested=None;self.ended=None
        self.process=subprocess.Popen(['sudo','-n','sh','-c',
          'printf "%s\\n" "$$" > "$1"; shift; exec "$@"','sh',str(self.out/'perf.pid'),
          'perf','stat','-I',str(interval_ms),'-x',';','-e',','.join(events),'-p',str(pid),'-o',str(self.out/'events.txt')],
          stdout=self.log,stderr=subprocess.STDOUT)
        self.reader=PerfFrames(self.out/'events.txt',events,p['minimum_runtime_percent'])

    def poll(self):
        out=[]
        for f in self.reader.poll():
            f['kind'],f['segment']=self.kind,self.index
            f['end_seconds']=self.started-self.start+f['perf_seconds']
            f['begin_seconds']=f['end_seconds']-f['interval_seconds']
            f['perf_valid']=f['valid']
            scale=self.interval_ms/1000
            f['full_interval']=.8*scale<=f['interval_seconds']<=1.5*scale
            f['valid']=f['perf_valid'] and f['full_interval']
            out.append(f)
        return out

    def stop(self):
        if self.stop_requested is None:
            self.stop_requested=time.monotonic()
            stop_perf(self.process,self.out)
            self.ended=time.monotonic();self.log.close()
        return self.poll()

    def record(self):
        return {'kind':self.kind,'index':self.index,'interval_ms':self.interval_ms,'started_seconds':self.started-self.start,
          'stop_request_seconds':self.stop_requested-self.start if self.stop_requested is not None else None,
          'ended_seconds':self.ended-self.start if self.ended is not None else None,
          'returncode':self.process.poll(),'folder':str(self.out)}


class Actor:
    def __init__(self, base, be, owner, original_cat):
        self.base,self.be,self.owner=base,be,owner
        self.mapping={int(c):int(k) for c,k in re.findall(r'Core (\d+),[^\n]*=> COS(\d+)',original_cat) if int(c)<10}
        first=original_cat.split('L3CA COS definitions for Socket 1:')[0]
        self.masks={k:re.search(rf'L3CA COS{k} => MASK (0x[0-9a-f]+)',first)[1] for k in [1,2]}
        if len(self.mapping)!=10:raise RuntimeError('Incomplete original CAT mapping')
        self.cores,self.ways=3,8

    def be_state(self):
        if self.be is None:return None
        d=inspect(self.be)
        if d['Config']['Labels'].get('lias.core_control')!=self.owner:
            raise RuntimeError('BE ownership label changed')
        s=d['State']
        if s['OOMKilled'] or s['Status']=='exited' and s['ExitCode']!=0:
            raise RuntimeError('BE task failed/was OOM killed')
        return s

    def verify(self, p):
        if cpu_set(inspect(APP_NAME)['HostConfig']['CpusetCpus'])!=cpu_set(p['lc_cpus']):
            raise RuntimeError('LC CPU actuation mismatch')
        if self.be is not None and cpu_set(inspect(self.be)['HostConfig']['CpusetCpus'])!=cpu_set(p['be_cpus']):
            raise RuntimeError('BE CPU actuation mismatch')
        cat=command(['sudo','-n','pqos','--iface=os','-s'])
        first=cat.split('L3CA COS definitions for Socket 1:')[0]
        for cos,cpus,mask in [(1,p['lc_cpus'],p['lc_mask']),(2,p['be_cpus'],p['be_mask'])]:
            for cpu in map(int,cpus.split(',')):
                if not re.search(rf'Core {cpu},[^\n]*=> COS{cos}\b',cat):raise RuntimeError('CAT association mismatch')
            m=re.search(rf'L3CA COS{cos} => MASK (0x[0-9a-f]+)',first)
            if not m or int(m[1],16)!=int(mask,16):raise RuntimeError('CAT mask mismatch')

    def apply(self, cores, ways):
        state=self.be_state();p=partition(cores,ways)
        changes=[(APP_NAME,p['lc_cpus'])]+([(self.be,p['be_cpus'])] if self.be else [])
        if cores>=self.cores:changes.reverse()
        for name,cpus in changes:command(['docker','update','--cpuset-cpus='+cpus,name])
        masks=[(1,p['lc_mask']),(2,p['be_mask'])]
        if ways>=self.ways:masks.reverse()
        for cos,mask in masks:command(['sudo','-n','pqos','--iface=os','-e',f'llc@0:{cos}={mask}'])
        for cos,cpus in [(1,p['lc_cpus']),(2,p['be_cpus'])]:
            command(['sudo','-n','pqos','--iface=os','-a',f'llc:{cos}={cpus}'])
        self.verify(p);self.cores,self.ways=cores,ways
        return {'partition':p,'BE_running_at_action':state['Running'] if state else False,
                'BE_status_at_action':state['Status'] if state else None}

    def restore(self, original_cpuset):
        errors=[]
        jobs=[['docker','update','--cpuset-cpus='+original_cpuset,APP_NAME]]
        jobs += [['sudo','-n','pqos','--iface=os','-e',f'llc@0:{k}={v}'] for k,v in self.masks.items()]
        jobs += [['sudo','-n','pqos','--iface=os','-a','llc:'+str(cos)+'='+','.join(str(c) for c,k in self.mapping.items() if k==cos)] for cos in sorted(set(self.mapping.values()))]
        for args in jobs:
            try:command(args)
            except BaseException as e:errors.append(str(e))
        return errors


class Driver:
    """Only the input driver sees requested QPS and BE schedule; not Controller."""
    def __init__(self, case, p, be, app_path, start, out):
        self.case,self.p,self.be,self.app_path,self.start,self.out=case,p,be,app_path,start,out
        self.stop_event=threading.Event();self.roi=None;self.events=[];self.error=None
        self.lock=threading.Lock()
        self.thread=threading.Thread(target=self.run,name='independent-input-driver',daemon=True)

    def set_roi(self, roi):
        with self.lock:self.roi=roi

    def snapshot(self):
        with self.lock:return [dict(e) for e in self.events]

    def run(self):
        try:
            pending=[('qps',self.case['switch_seconds'])]
            if self.case['with_be']:pending.append(('BE',self.p['be_start_seconds']))
            pending.sort(key=lambda x:x[1])
            while pending and not self.stop_event.wait(.03):
                with self.lock:roi=self.roi
                if roi is None:continue
                if time.monotonic()-self.start-roi<pending[0][1]:continue
                kind,scheduled=pending.pop(0)
                before=time.monotonic()-self.start
                if kind=='BE':command(['docker','start',self.be])
                else:command(['docker','exec',APP_NAME,'sh','-c','printf "%s\\n" "$1" > "$2"','sh',str(self.case['high_qps']),self.app_path+'/RPS_NOW'])
                event={'kind':kind,'scheduled_roi_seconds':scheduled,'start_seconds':before,
                       'observed_seconds':time.monotonic()-self.start,'roi_seconds':roi,
                       'requested_qps':self.case['high_qps'] if kind=='qps' else None,
                       'exact_effect_acknowledgement':False}
                with self.lock:self.events.append(event)
                save(self.out/'driver_events.json',self.snapshot())
        except BaseException as e:self.error=type(e).__name__+': '+str(e)

    def stop(self):
        self.stop_event.set();self.thread.join(timeout=35)
        if self.thread.is_alive():raise RuntimeError('Input driver did not stop before restoration')


class Reporter:
    """QoS evaluation telemetry independent of RF/control; never feeds decisions."""
    def __init__(self, app_path, initial_payload, parse, start, out, ready):
        self.app_path,self.last,self.parse,self.start,self.out,self.ready=app_path,initial_payload,parse,start,out,ready
        self.roi=None;self.reports=[];self.error=None;self.polls=0;self.max_gap=0.;self.last_poll=None
        self.poll_times=[]
        self.malformed=0;self.lock=threading.Lock();self.stop_event=threading.Event();self.stopped=False
        self.thread=threading.Thread(target=self.run,name='independent-QoS-reporter',daemon=True)

    def read(self):
        payload=command(['docker','exec',APP_NAME,'cat',self.app_path+'/latency_of_last_second.txt'])
        now=time.monotonic()-self.start
        if self.last_poll is not None:self.max_gap=max(self.max_gap,now-self.last_poll)
        self.last_poll=now;self.polls+=1
        self.poll_times.append(now)
        if payload==self.last:return
        self.last=payload
        try:report={'observed_seconds':now,**self.parse(payload)}
        except ValueError:
            self.malformed+=1;return
        first=False
        with self.lock:
            self.reports.append(report)
            if self.roi is None:self.roi=now;first=True
        with (self.out/'report_samples.jsonl').open('a') as f:f.write(json.dumps(report)+'\n')
        if first:self.ready(now)

    def run(self):
        try:
            while not self.stop_event.is_set():
                self.read();self.stop_event.wait(.05)
        except BaseException as exc:self.error=type(exc).__name__+': '+str(exc)

    def roi_value(self):
        with self.lock:return self.roi

    def snapshot(self):
        with self.lock:return [dict(x) for x in self.reports]

    def stop(self):
        if self.stopped:return
        self.stop_event.set();self.thread.join(timeout=35)
        if self.thread.is_alive():raise RuntimeError('Reporter did not stop before restoration')
        if self.error is None:self.read()  # final report written just before normal LC exit
        self.stopped=True

    def record(self):
        return {'polls':self.polls,'maximum_poll_gap_seconds':self.max_gap,'malformed_payloads':self.malformed,
                'poll_times_seconds':self.poll_times,
                'error':self.error,'report_count':len(self.reports),'independent_from_control':True}
