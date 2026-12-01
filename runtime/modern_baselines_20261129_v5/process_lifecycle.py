"""Typed process-exit handling shared by acquisition and the experiment engine."""
import errno
import subprocess


class ProcTelemetryError(RuntimeError):
    def __init__(self,pid,path,cause,kind='missing'):
        self.pid=int(pid);self.path=str(path);self.cause=cause;self.kind=kind
        super().__init__(f'Process telemetry {kind}: PID{pid} {path}: {cause}')

    def record(self):
        return dict(type=type(self).__name__,pid=self.pid,path=self.path,kind=self.kind,
                    cause_type=type(self.cause).__name__,errno=getattr(self.cause,'errno',None),cause=str(self.cause))


class CollectorExited(RuntimeError):
    def __init__(self,returncode):
        self.returncode=returncode
        super().__init__('Owned pqos collector exited with code '+str(returncode))


def read_process_file(pid,name,read):
    path=f'/proc/{int(pid)}/{name}'
    try:return read(path)
    except OSError as exc:
        if exc.errno in (errno.ENOENT,errno.ESRCH):
            raise ProcTelemetryError(pid,path,exc) from exc
        raise


def confirmed_normal_lc_exit(error,lc_pid,process,grace_seconds=1.):
    """Only a typed error for the owned LC or normal collector exit is eligible.

    A removed BE, permissions, PID reuse, malformed/stale values, nonzero workload
    exits and a still-running workload are failures, never synthesized samples.
    """
    eligible=isinstance(error,ProcTelemetryError) and error.pid==int(lc_pid) and error.kind in ('missing','incomplete')
    eligible=eligible or isinstance(error,CollectorExited) and error.returncode==0
    if not eligible:return None
    try:code=process.wait(timeout=grace_seconds)
    except subprocess.TimeoutExpired:return None
    if code!=0:return None
    return dict(state='confirmed_normal_LC_exit',lc_pid=int(lc_pid),owned_launcher_exit_code=code,
                grace_seconds=grace_seconds,error=error.record() if isinstance(error,ProcTelemetryError)
                else dict(type='CollectorExited',returncode=error.returncode))
