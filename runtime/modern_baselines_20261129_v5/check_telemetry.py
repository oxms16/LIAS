"""Linux-format fixtures and injected owned lifecycle; no hardware commands."""
import json
import tempfile
from pathlib import Path
from telemetry import (Telemetry,TelemetryUnavailable,PqosParser,proc_stat,
                       proc_status,cpu_frequencies,parse_cpu_list)

HEADER='PID CORE IPC MISSES LLC[KB] MBL[MB/s] MBR[MB/s]\n'


class Fixture:
    def __init__(self):self.now=10.;self.commands=[];self.process=None
    def read(self,path):
        if path=='/proc/cpuinfo':
            return '\n\n'.join(f'processor : {i}\ncpu MHz : {2000+i*100}' for i in range(10))
        pid=int(path.split('/')[2])
        if path.endswith('/stat'):
            fields=['0']*40;fields[0]='S';fields[11]=str(int(self.now*100));fields[12]='0';fields[19]=str(10000+pid)
            return f'{pid} (worker (with spaces)) '+' '.join(fields)
        if path.endswith('/status'):
            return 'VmSize: 1024 kB\nVmRSS: 512 kB\nCpus_allowed_list: '+('0-2' if pid==42 else '6-9')+'\n'
        if path.endswith('/cmdline'):
            return 'pqos\0--iface=os\0-i\0'+'1\0-p\0'+self.process.spec+'\0'
        raise FileNotFoundError(path)
    def popen(self,args,stdout,stderr):
        self.commands.append(args);Path(args[6]).write_text('900')
        fixture=self
        class Process:
            code=None
            spec=args[-1]
            def poll(self):return self.code
            def wait(self,timeout):self.code=0;return 0
        self.process=Process();return self.process
    def runner(self,args,**kwargs):self.commands.append(args)


def main():
    parser=PqosParser();assert parser.feed(HEADER) is None
    row=parser.feed('42 0 1.25 12.3k 4096 750.5 0')
    assert row==dict(pid=42,IPC=1.25,Misses=12.3,MBL=750.5)
    try:parser.feed('42 0 N/A 12.3k 4096 750.5 0')
    except ValueError:pass
    else:raise AssertionError('Missing IPC silently filled')
    fixture=Fixture()
    assert proc_stat(fixture.read('/proc/42/stat'))['ticks']==1000
    assert proc_status(fixture.read('/proc/42/status'))['VmRSS']==524288
    assert parse_cpu_list('0-2,6,8-9')==[0,1,2,6,8,9]
    assert cpu_frequencies(fixture.read('/proc/cpuinfo'))[3]==2300
    with tempfile.TemporaryDirectory() as temp:
        collector=Telemetry(42,[0,1,2],[],Path(temp),0,read_text=fixture.read,
            popen=fixture.popen,clock=lambda:fixture.now,runner=fixture.runner,ticks_per_second=100)
        collector.start();collector.stop_event.set();collector.thread.join()
        fixture.now=11.
        try:collector.snapshot(3,8,0,0,2.5)
        except TelemetryUnavailable:pass
        else:raise AssertionError('Unready measurement accepted')
        collector.handle.write(HEADER+'42 0 1.25 12.3k 4096 750.5 0\n');collector.handle.flush()
        first=collector.snapshot(3,8,0,0,2.5)
        assert first['active_jobs']==['LC'] and len(first['orchid_workloads'])==1
        assert first['features']['MBL_N']==0 and first['be_ipc'] is None
        assert first['features']['Frequency']==2100 and first['features']['CPU_Utilization']==100
        assert first['features']['Allocated_Cache']==20
        fixture.now=13.
        try:collector.snapshot(3,8,0,0,2.5)
        except TelemetryUnavailable:pass
        else:raise AssertionError('Stale counter row accepted')
        assert collector.update_neighbors([84])
        fixture.now=14.
        try:collector.snapshot(5,10,4,8,2.5)
        except TelemetryUnavailable:pass
        else:raise AssertionError('Restart silently reused old counters')
        collector.handle.write(HEADER+'42 0 1.0 10k 4096 700 0\n84 6 0.8 4k 1024 200 0\n');collector.handle.flush()
        sample=collector.snapshot(5,10,4,8,2.5)
        assert sample['features']['Frequency']==2200
        assert sample['features']['MBL_N']==200 and sample['be_ipc']==.8
        assert sample['orchid_workloads'][1]['Allocated_Core']==4
        assert sample['orchid_workloads'][1]['Frequency']==2750
        assert sample['sample_id']!=first['sample_id']
        collector.stop()
        assert collector.process is None
        assert all('-R' not in cmd and '-r' not in cmd for cmd in fixture.commands)
        assert len(collector.segments)==2 and all(s['stopped_seconds'] is not None for s in collector.segments)
    result=dict(status='local_fixture_checks_passed',hardware_tested=False,
        checks=['header_named_pqos_parsing','units_K_misses_MBs_bandwidth','proc_comm_spaces',
                'proc_memory_bytes','real_assigned_cpu_frequency','known_empty_BE',
                'unready_rejection','stale_rejection','neighbor_restart_invalidates_rows',
                'active_BE_measured_features','owned_stop_no_global_reset'])
    print(json.dumps(result,indent=2))

if __name__=='__main__':main()
