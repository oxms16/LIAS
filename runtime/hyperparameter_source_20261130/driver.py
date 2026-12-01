"""Independent atomic-QPS and owned-pressure driver; no detector/classifier inputs."""
import threading
import time
from design import APP_NAME,save
from atomic_io import set_qps
from support import command


class Driver:
    def __init__(self,case,p,injection,start,out,app_path):
        self.case,self.p,self.injection,self.start,self.out,self.app_path=case,p,injection,start,out,app_path
        self.roi=None;self.events=[];self.error=None;self.lock=threading.Lock();self.stop_event=threading.Event();self.current_qps=p['low_qps']
        self.thread=threading.Thread(target=self.run,name='independent-mixed-input-driver',daemon=True)
    def set_roi(self,roi):
        with self.lock:self.roi=roi
    def snapshot(self):
        with self.lock:return [dict(e) for e in self.events]
    def run(self):
        pending=list(self.case['events'])
        try:
            while pending and not self.stop_event.wait(.02):
                with self.lock:roi=self.roi
                if roi is None or time.monotonic()-self.start-roi<pending[0]['seconds']:continue
                event=pending.pop(0);before=time.monotonic()-self.start
                if event['kind']=='qps':
                    set_qps(command,self.app_path,event['qps'])
                    payload=command(['docker','exec',APP_NAME,'cat',self.app_path+'/RPS_NOW'])
                    assert int(payload)==event['qps'];self.current_qps=event['qps']
                elif event['kind']=='pressure':self.injection.start()
                elif event['kind']=='pressure_stop':self.injection.stop(planned=True)
                else:raise ValueError(event)
                row=dict(kind=event['kind'],role=event['role'],scheduled_roi_seconds=event['seconds'],start_seconds=before,
                         observed_seconds=time.monotonic()-self.start,roi_seconds=roi,requested_qps=event['qps'],qps=self.current_qps,
                         write_method='atomic_replace' if event['kind']=='qps' else None)
                with self.lock:self.events.append(row)
                save(self.out/'driver_events.json',self.snapshot())
        except BaseException as e:self.error=type(e).__name__+': '+str(e)
    def stop(self):
        self.stop_event.set();self.thread.join(timeout=25)
        if self.thread.is_alive():raise RuntimeError('Input driver failed to stop')
