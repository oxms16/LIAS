"""Deterministic exit-race tests; unrelated processes/errors must remain failures."""
import json
import signal
import tempfile
from pathlib import Path
from perf_lifecycle import signal_owned_perf,stop_perf


def check():
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp);pidfile=root/'perf.pid';pidfile.write_text('12345\n');events=root/'events.txt'
        proc=root/'proc';target=proc/'12345'; calls=[]
        assert signal_owned_perf(pidfile,events,signal.SIGINT,proc,lambda *args:calls.append(args))['state']=='already_exited'
        target.mkdir(parents=True);(target/'status').write_text('State:\tS (sleeping)\n')
        (target/'comm').write_text('perf\n');(target/'cmdline').write_bytes(b'perf\0stat\0-o\0'+str(events).encode()+b'\0')
        def vanished(*args): raise ProcessLookupError('deterministic exit after ownership check')
        assert signal_owned_perf(pidfile,events,signal.SIGINT,proc,vanished)['state']=='exited_between_check_and_signal'
        def denied(*args): raise PermissionError('permission failures must remain errors')
        try: signal_owned_perf(pidfile,events,signal.SIGINT,proc,denied)
        except PermissionError: pass
        else: raise AssertionError('Suppressed permission error')
        (target/'comm').write_text('python\n')
        try: signal_owned_perf(pidfile,events,signal.SIGINT,proc,lambda *args:calls.append(args))
        except RuntimeError: pass
        else: raise AssertionError('Signalled an unrelated command')
        (target/'comm').write_text('perf\n');(target/'cmdline').write_bytes(b'perf\0stat\0-o\0/some/other/events.txt\0')
        try: signal_owned_perf(pidfile,events,signal.SIGINT,proc,lambda *args:calls.append(args))
        except RuntimeError: pass
        else: raise AssertionError('Signalled another collector')
        (target/'status').write_text('State:\tZ (zombie)\n')
        assert signal_owned_perf(pidfile,events,signal.SIGINT,proc,denied)['state']=='already_exited_zombie'
        assert not calls
        class Exited:
            def poll(self): return 0
        stop_perf(Exited(),root)
        assert json.loads((root/'perf_lifecycle.jsonl').read_text())['returncode']==0
    print('Lifecycle checks passed:absent,zombie,exit-between-check-and-signal,permission-refusal,identity-refusal,other-output-refusal,reaped-exit-log.')


if __name__=='__main__':check()
