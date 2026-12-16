"""Explicit ten-thread perf sessions with an incremental, unit-aware parser."""
import math
from pathlib import Path
import signal
import subprocess
import time


class Session:
    def __init__(self,out,kind,index,events,tids,start,interval_ms):
        self.out=out/('%s_%03d'%(kind,index));self.out.mkdir()
        self.kind,self.index,self.events=kind,index,list(events)
        self.start,self.interval_ms=start,interval_ms
        self.started=time.monotonic();self.seen=set();self.stopped=False
        self.log=(self.out/'launcher.log').open('w')
        self.process=subprocess.Popen(['perf','stat','-I',str(interval_ms),'-x',';',
            '-e',','.join(events),'-t',','.join(map(str,tids)),'--no-inherit',
            '-o',str(self.out/'events.csv')],stdout=self.log,stderr=self.log)
        self.launch_return=time.monotonic()

    def poll(self):
        path=self.out/'events.csv'
        if not path.exists():return []
        groups={}
        for line in path.read_text().splitlines():
            fields=line.split(';')
            if len(fields)<6 or fields[3] not in self.events:continue
            end=float(fields[0]);event=fields[3]
            assert event not in groups.setdefault(end,{})
            try:
                value=float(fields[1]);percent=float(fields[5])
                assert math.isfinite(value) and value>=0 and percent>=10
                if fields[2]=='msec':value*=1e6
                elif fields[2]=='usec':value*=1e3
            except (ValueError,AssertionError):value=None
            groups[end][event]=dict(count=value,valid=value is not None)
        rows=[];previous=0.
        latest=max(groups,default=0)
        for end,items in sorted(groups.items()):
            begin,duration=previous,end-previous;previous=end
            if end in self.seen:continue
            if set(items)!=set(self.events) and end==latest and not self.stopped:continue
            self.seen.add(end)
            scale=self.interval_ms/1000
            full=.8*scale<=duration<=1.5*scale
            valid=full and set(items)==set(self.events) and all(v['valid'] for v in items.values())
            offset=self.launch_return-self.start
            rows.append(dict(kind=self.kind,segment=self.index,begin_seconds=offset+begin,
                end_seconds=offset+end,interval_seconds=duration,full_interval=full,valid=valid,
                events=items,rates={e:v['count']/duration for e,v in items.items()} if valid else {}))
        return rows

    def stop(self):
        if not self.stopped:
            if self.process.poll() is None:self.process.send_signal(signal.SIGINT)
            try:self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill();self.process.wait(timeout=5)
                raise RuntimeError('Owned perf did not stop after SIGINT')
            self.stopped=True;self.log.close()
        return self.poll()
