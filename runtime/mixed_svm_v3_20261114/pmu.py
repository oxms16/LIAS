"""Owned temporary PMU multiplexing setting; exact restoration, no watchdog changes."""
import subprocess
import sys
from pathlib import Path
from design import save

PATH=Path('/sys/bus/event_source/devices/cpu/perf_event_mux_interval_ms')


class PMUScope:
    def __init__(self,root,target):
        self.root,self.target=Path(root),str(target);self.before=PATH.read_text().strip();self.entered=False
        assert int(self.before)>0 and int(self.target)>0
    def write(self,value):
        subprocess.run(['sudo','-n',sys.executable,'-c',
            'from pathlib import Path;import sys;Path(sys.argv[1]).write_text(sys.argv[2]+"\\n")',str(PATH),str(value)],check=True)
        assert PATH.read_text().strip()==str(value)
    def enter(self):
        save(self.root/'pmu_before.json',dict(path=str(PATH),before=self.before,target=self.target,observation_interval_seconds=1))
        self.entered=True;self.write(self.target)
    def restore(self):
        if self.entered:self.write(self.before)
        after=PATH.read_text().strip();assert after==self.before
        save(self.root/'pmu_restoration.json',dict(before=self.before,after=after,restored=True))
