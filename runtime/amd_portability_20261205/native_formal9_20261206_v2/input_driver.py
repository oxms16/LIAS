"""Independent timed inputs; QPS and pressure never enter controller.observe()."""
import os
import signal
import subprocess
import threading
import time
from common_io import BASE,save

class Driver:
    def __init__(self,case,plan,out,start):
        self.case,self.plan,self.out,self.start=case,plan,out,start
        self.roi=None;self.events=[];self.children=[];self.handles=[];self.error=None
        self.stop_event=threading.Event();self.started=False;self.stopped=False
        self.thread=threading.Thread(target=self.run,daemon=True)
    def stop_pressure(self):
        if self.stopped:return
        for child in self.children:
            if child.poll() is None:os.killpg(child.pid,signal.SIGTERM)
        for child in self.children:
            try:child.wait(timeout=3)
            except subprocess.TimeoutExpired:os.killpg(child.pid,signal.SIGKILL);child.wait(timeout=3)
        self.stopped=True
        self.events.append(dict(kind='pressure_stopped',seconds=time.monotonic()-self.start))
    def run(self):
        switched=False;written=-1;be_started=False
        try:
            while not self.stop_event.wait(.025):
                now=time.monotonic()-self.start
                if self.roi is None:continue
                t=now-self.roi
                if self.case.get('real_BE') and not be_started and t>=self.plan['BE_start_roi_seconds']:
                    save(self.out/'BE_start_request.json',dict(role='productive_fixed_work_freqmine',seconds=now))
                    self.events.append(dict(kind='BE_start_requested',seconds=now));be_started=True
                if self.case['switch_roi_seconds'] is not None and not switched and t>=self.case['switch_roi_seconds']:
                    temporary=self.out/'RPS_NEXT';temporary.write_text(str(self.case['high_qps'])+'\n')
                    temporary.replace(self.out/'RPS_NOW');switched=True
                    self.events.append(dict(kind='qps_write',seconds=now,qps=self.case['high_qps'],effect_acknowledged=False))
                if self.case['external_cpu'] and not self.started and t>=self.plan['pressure_start_roi_seconds']:
                    self.started=True
                    for cpu in (44,45):
                        handle=(self.out/('pressure_cpu%s.log'%cpu)).open('w');self.handles.append(handle)
                        child=subprocess.Popen(['taskset','-c',str(cpu),str(BASE/'pressure_worker'),'cpu'],
                            stdout=handle,stderr=handle,start_new_session=True)
                        self.children.append(child)
                    deadline=time.monotonic()+3
                    while not all('READY' in (self.out/('pressure_cpu%s.log'%cpu)).read_text() for cpu in (44,45)):
                        assert time.monotonic()<deadline,'Pressure readiness deadline'
                        assert all(child.poll() is None for child in self.children)
                        time.sleep(.025)
                    self.events.append(dict(kind='pressure_ready',seconds=time.monotonic()-self.start,
                                            pids=[child.pid for child in self.children],cpus=[44,45]))
                if self.started and not self.stopped:
                    assert all(child.poll() is None for child in self.children),'Bounded pressure exited unexpectedly'
                    if t>=self.plan['pressure_stop_roi_seconds']:self.stop_pressure()
                if written!=len(self.events):
                    save(self.out/'driver_events.json',self.events);written=len(self.events)
        except Exception as error:self.error=repr(error)
    def stop(self):
        self.stop_event.set();self.thread.join(timeout=8)
        assert not self.thread.is_alive(),'Driver did not finish'
        if self.children and not self.stopped:self.stop_pressure()
        for handle in self.handles:handle.close()
        save(self.out/'driver_events.json',self.events)
