"""Original native FM work, enforced private cpuset and completed-work metrics."""
import os
from pathlib import Path
import re
import signal
import subprocess
import time
from common_io import BASE,read,sha,save

CGROUP=Path('/sys/fs/cgroup')
ITEMSETS=[829,28599,363898,2699198,13410070,47495313,124190838,245065199,
          369974305,430373350,386138019,265795578,138598934,53551164,14790217,
          2753445,311877,17498,269]


def parse_completed_FM(log):
    assert re.findall(r'^transaction number is (\d+)\s*$',log,re.M)==['250000']
    assert [int(line) for line in log.splitlines() if re.fullmatch(r'\d+',line)]==ITEMSETS
    matches=re.findall(r'^LIAS_FM_METRICS (\{.*\})$',log,re.M);assert len(matches)==1
    metrics=__import__('json').loads(matches[0]);assert metrics['exit_code']==0
    seconds=(metrics['end_monotonic_ns']-metrics['begin_monotonic_ns'])/1e9
    assert seconds>0 and abs(seconds-metrics['wall_seconds'])<1e-8
    return metrics,seconds


class ProductiveBE:
    def __init__(self,group,out,user,plan):
        self.group,self.out,self.user,self.plan=group,out,user,plan
        self.cg=CGROUP/('lias_amd_fm_%s'%os.getpid())
        self.created=False;self.process=None;self.handle=None;self.cpus={46,47};self.started=None
        self.assets=(BASE/'assets_freqmine').resolve()
        self.exe=self.assets/'inst/amd64-linux.gcc/bin/freqmine';self.data=self.assets/'run/webdocs_250k.dat'
    def prepare(self):
        assert sha(self.exe)=='de6f8ccd9837052a4268c0e961a3509a6c570007b17c7184186a4ac073a70824'
        assert sha(self.data)=='18f305d794e19b9e1052b1058beced50a673c61f85bf1b6b02ede8f7bc884bce'
        assert 'cpuset' in (CGROUP/'cgroup.subtree_control').read_text().split(),'No globally enabled cpuset; do not enable it automatically'
        self.cg.mkdir();self.created=True
        (self.cg/'cpuset.mems').write_text((CGROUP/'cpuset.mems.effective').read_text())
        self.set_cpus(self.cpus)
        (self.cg/'memory.max').write_text(str(self.plan['BE_memory_bytes']))
        (self.cg/'memory.swap.max').write_text('0')
    def members(self):return [int(value) for value in (self.cg/'cgroup.threads').read_text().split()]
    def set_cpus(self,cpus):
        assert cpus and set(cpus)<={44,45,46,47}
        (self.cg/'cpuset.cpus').write_text(','.join(map(str,sorted(cpus))))
        self.cpus=set(cpus)
        effective=set()
        for token in (self.cg/'cpuset.cpus.effective').read_text().strip().split(','):
            low,high=map(int,token.split('-')) if '-' in token else (int(token),int(token))
            effective.update(range(low,high+1))
        assert effective==self.cpus
        # Kernel may express the readback as a range; compare effective masks
        # using each running task, not a string formatting assumption.
        for tid in self.members():
            try:assert os.sched_getaffinity(tid)<=self.cpus
            except (ProcessLookupError,FileNotFoundError):pass
    def place_and_drop(self):
        (self.cg/'cgroup.procs').write_text(str(os.getpid()))
        (self.group/'tasks').write_text(str(os.getpid()))
        os.setgroups([]);os.setgid(self.user.pw_gid);os.setuid(self.user.pw_uid)
    def stop_owned(self):
        for pid in (self.cg/'cgroup.procs').read_text().split():
            try:
                assert Path('/proc',pid).stat().st_uid==self.user.pw_uid
                os.kill(int(pid),signal.SIGTERM)
            except ProcessLookupError:pass
        deadline=time.monotonic()+5
        while (self.cg/'cgroup.procs').read_text().strip() and time.monotonic()<deadline:time.sleep(.025)
        for pid in (self.cg/'cgroup.procs').read_text().split():
            try:os.kill(int(pid),signal.SIGKILL)
            except ProcessLookupError:pass
    def startup_check(self):
        """Retain a censored probe separately; no complete-work claim."""
        log=self.out/'BE_startup.log';observations=[];child=None
        try:
            with log.open('w') as stream:
                child=subprocess.Popen(['taskset','-c','46,47','stdbuf','-oL',str(self.exe),str(self.data),'11000'],
                    cwd=self.out,env={**os.environ,'OMP_NUM_THREADS':'2','OMP_DYNAMIC':'FALSE','OMP_PROC_BIND':'FALSE'},
                    stdout=stream,stderr=stream,preexec_fn=self.place_and_drop)
                begin=time.monotonic()
                while time.monotonic()-begin<10:
                    assert child.poll() is None,'FM failed before bounded startup cutoff'
                    tids=list(Path('/proc',str(child.pid),'task').iterdir())
                    affinity=[sorted(os.sched_getaffinity(int(t.name))) for t in tids]
                    assert all(set(mask)<=self.cpus and mask for mask in affinity)
                    assert {int(t.name) for t in tids}<=set(self.members())
                    observations.append(dict(seconds=time.monotonic()-begin,threads=len(tids),affinities=affinity))
                    time.sleep(.1)
                assert max(row['threads'] for row in observations)==2
                assert 'transaction number is 250000' in log.read_text()
        finally:
            self.stop_owned()
            if child:child.wait(timeout=5)
        assert not self.members()
        save(self.out/'BE_startup_check.json',dict(passed=True,deliberate_censor=True,throughput=None,
            original_binary_unchanged=True,cpuset_path=str(self.cg),observations=observations))
    def start(self,cpus):
        assert self.process is None
        self.set_cpus(cpus);self.handle=(self.out/'BE.log').open('w')
        command=['taskset','-c',','.join(map(str,sorted(cpus))),str(BASE/'fm_metrics_wrapper'),str(self.exe),str(self.data),'11000']
        save(self.out/'BE_command.json',dict(command=command,OMP_NUM_THREADS=2,OMP_DYNAMIC='FALSE',OMP_PROC_BIND='FALSE',
            binary_sha256=sha(self.exe),input_sha256=sha(self.data),input_transactions=250000,
            metrics_wrapper_sha256=sha(BASE/'fm_metrics_wrapper'),cpuset_path=str(self.cg),cpus=sorted(cpus)))
        self.started=time.monotonic()
        self.process=subprocess.Popen(command,cwd=self.out,
            env={**os.environ,'OMP_NUM_THREADS':'2','OMP_DYNAMIC':'FALSE','OMP_PROC_BIND':'FALSE'},
            stdout=self.handle,stderr=self.handle,preexec_fn=self.place_and_drop)
    def observe(self):
        tids=self.members();members=set(map(int,(self.group/'tasks').read_text().split()))
        assert set(tids)<=members
        records=[]
        for tid in tids:
            try:
                actual=os.sched_getaffinity(tid);assert actual and actual<=self.cpus
                exe=os.readlink('/proc/%s/exe'%tid)
                records.append(dict(tid=tid,allowed_cpus=sorted(actual),executable=exe))
            except (FileNotFoundError,ProcessLookupError):pass
        return dict(monotonic_seconds=time.monotonic(),cpuset_cpus=sorted(self.cpus),tasks=records,
                    running=self.process is not None and self.process.poll() is None)
    def finish(self,origin,LC_exit,ROI):
        assert self.process is not None and self.process.poll()==0
        if self.handle:self.handle.flush()
        log=(self.out/'BE.log').read_text()
        metrics,seconds=parse_completed_FM(log)
        begin=metrics['begin_monotonic_ns']/1e9-origin;end=metrics['end_monotonic_ns']/1e9-origin
        overlap=max(0.,min(end,LC_exit)-max(begin,ROI))
        memory=(self.cg/'memory.events').read_text()
        assert re.search(r'^oom_kill 0$',memory,re.M)
        report=dict(passed=True,completed_work_units=250000,unit='transactions/s',wall_seconds=seconds,
                    throughput=250000/seconds,native_metrics=metrics,begin_seconds=begin,end_seconds=end,
                    LC_ROI_overlap_seconds=overlap,BE_overlap_fraction=overlap/seconds,
                    itemset_counts_verified=True,OMP_NUM_THREADS=2,memory_events=memory)
        save(self.out/'BE_work.json',report);return report
    def cleanup(self):
        if self.created:
            self.stop_owned()
            if self.process:self.process.wait(timeout=5)
            if self.handle:self.handle.close()
            self.cg.rmdir();self.created=False
