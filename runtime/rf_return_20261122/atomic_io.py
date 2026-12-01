"""Publish a complete QPS value; an existing reader sees old or new, never empty."""
import inspect
from design import APP_NAME


def atomic_replace(path, qps):
    import os
    import stat
    import tempfile
    if type(qps) is not int or qps <= 0:
        raise ValueError('QPS must be a positive integer')
    path = os.fspath(path)
    info = os.stat(path, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode):
        raise ValueError('Expected a regular owned experiment QPS file')
    fd, temporary = tempfile.mkstemp(prefix='.lias_RPS_', dir=os.path.dirname(path))
    try:
        if hasattr(os, 'fchmod'):
            os.fchmod(fd, stat.S_IMODE(info.st_mode))
        if hasattr(os, 'fchown'):
            os.fchown(fd, info.st_uid, info.st_gid)
        payload = (str(qps)+'\n').encode('ascii')
        if os.write(fd, payload) != len(payload):
            raise RuntimeError('Incomplete temporary QPS write')
        os.fsync(fd); os.close(fd); fd = None
        os.replace(temporary, path)
    finally:
        if fd is not None:
            os.close(fd)
        if os.path.exists(temporary):
            os.unlink(temporary)


WRITER = 'import sys\n'+inspect.getsource(atomic_replace)+'\natomic_replace(sys.argv[1],int(sys.argv[2]))\n'


def set_qps(command, app_path, qps):
    if type(qps) is not int or qps <= 0:
        raise ValueError('QPS must be a positive integer')
    command(['docker', 'exec', APP_NAME, 'python3', '-c', WRITER, app_path+'/RPS_NOW', str(qps)])
