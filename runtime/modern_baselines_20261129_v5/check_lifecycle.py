"""Regression coverage of Linux process-exit forms and strict rejection boundaries."""
import errno,json,subprocess,tempfile
from pathlib import Path
from process_lifecycle import ProcTelemetryError,CollectorExited,read_process_file,confirmed_normal_lc_exit

class Launcher:
    def __init__(self,code=0,running=False):self.code=code;self.running=running;self.calls=0
    def wait(self,timeout):
        self.calls+=1
        if self.running:raise subprocess.TimeoutExpired('owned-docker-exec',timeout)
        return self.code

def main():
    checks=[]
    for number in [errno.ENOENT,errno.ESRCH]:
        def missing(path):raise OSError(number,'process disappeared',path)
        try:read_process_file(42,'stat',missing)
        except ProcTelemetryError as e:
            assert e.pid==42 and e.cause.errno==number
            assert confirmed_normal_lc_exit(e,42,Launcher())['owned_launcher_exit_code']==0
            assert confirmed_normal_lc_exit(e,42,Launcher(running=True)) is None
            assert confirmed_normal_lc_exit(e,42,Launcher(code=137)) is None
            be=Launcher();assert confirmed_normal_lc_exit(e,43,be) is None and be.calls==0
        else:raise AssertionError('Missing process not wrapped')
        checks.append(errno.errorcode[number]+'_LC_end_and_active_BE_failure')
    for field in ['VmSize','VmRSS']:
        e=ProcTelemetryError(42,'/proc/42/status',ValueError('Missing /proc status '+field),'incomplete')
        assert confirmed_normal_lc_exit(e,42,Launcher())
        assert confirmed_normal_lc_exit(e,42,Launcher(running=True)) is None
        checks.append(field+'_disappears_before_Z')
    def denied(path):raise PermissionError(errno.EACCES,'denied',path)
    try:read_process_file(42,'stat',denied)
    except PermissionError:checks.append('permissions_not_hidden')
    else:raise AssertionError('Permission failure hidden')
    for e in [RuntimeError('PID reused'),ValueError('Malformed pqos'),ValueError('Missing /proc status VmRSS'),
              FileNotFoundError('/proc/cpuinfo'),CollectorExited(1)]:
        launcher=Launcher();assert confirmed_normal_lc_exit(e,42,launcher) is None and launcher.calls==0
    checks.append('PID_reuse_malformed_global_and_collector_failures_not_hidden')
    assert confirmed_normal_lc_exit(CollectorExited(0),42,Launcher())
    assert confirmed_normal_lc_exit(CollectorExited(0),42,Launcher(running=True)) is None
    checks.append('normal_collector_exit_also_requires_actual_LC_exit0')
    from telemetry import Telemetry
    from check_telemetry import Fixture,HEADER
    for vanished,other in [(42,84),(84,42)]:
        fixture=Fixture()
        with tempfile.TemporaryDirectory() as temp:
            collector=Telemetry(42,[0,1,2],[84],Path(temp),0,read_text=fixture.read,
                popen=fixture.popen,clock=lambda:fixture.now,runner=fixture.runner,ticks_per_second=100)
            collector.start();collector.stop_event.set();collector.thread.join()
            fixture.now=11.
            collector.handle.write(HEADER+'42 0 1.0 10k 1024 100 0\n84 6 0.8 4k 1024 50 0\n');collector.handle.flush()
            original=collector.read
            def gone(path):
                if path==f'/proc/{vanished}/stat':raise ProcessLookupError(errno.ESRCH,'gone')
                return original(path)
            collector.read=gone
            try:collector.snapshot(3,8,4,12,1.25)
            except ProcTelemetryError as exc:assert exc.pid==vanished and exc.path==f'/proc/{vanished}/stat'
            else:raise AssertionError('Actual acquisition swallowed a vanished process')
            collector.read=original;collector.stop()
    checks.append('actual_snapshot_preserves_distinct_LC_and_BE_identity')
    with tempfile.TemporaryDirectory() as temp:
        fixture=Fixture();collector=Telemetry(42,[0,1,2],[],Path(temp),0,read_text=fixture.read,
            popen=fixture.popen,clock=lambda:fixture.now,runner=fixture.runner,ticks_per_second=100)
        collector.start();collector.stop_event.set();collector.thread.join()
        original=collector.read
        def vanished_collector(path):
            if path=='/proc/900/cmdline':raise ProcessLookupError(errno.ESRCH,'collector exited')
            return original(path)
        collector.read=vanished_collector;collector.stop()
        assert collector.process is None and not any('kill' in cmd for cmd in fixture.commands)
    checks.append('already_exited_owned_collector_reaped_without_signalling')
    print(json.dumps(dict(passed=True,hardware_started=False,checks=checks),indent=2))
if __name__=='__main__':main()
