"""Per-TID/per-CPU software task-clock; counts only the named workload tasks."""
import ctypes,os,struct,platform
class Attr(ctypes.Structure):
    _fields_=[('type',ctypes.c_uint32),('size',ctypes.c_uint32),('config',ctypes.c_uint64),
              ('period',ctypes.c_uint64),('sample_type',ctypes.c_uint64),('read_format',ctypes.c_uint64),
              ('flags',ctypes.c_uint64),('wakeup',ctypes.c_uint32),('bp_type',ctypes.c_uint32),('config1',ctypes.c_uint64)]
class TaskCPU:
    def __init__(self,tids,cpus):
        assert platform.machine()=='x86_64','This syscall binding is only qualified on the AMD x86_64 host'
        self.fds={};lib=ctypes.CDLL(None,use_errno=True);lib.syscall.restype=ctypes.c_long
        try:
            for tid in tids:
                for cpu in cpus:
                    attr=Attr();attr.type=1;attr.size=ctypes.sizeof(attr);attr.config=1
                    fd=lib.syscall(298,ctypes.byref(attr),int(tid),int(cpu),-1,0)
                    if fd<0:raise OSError(ctypes.get_errno(),'per-task/per-CPU clock unsupported or unavailable')
                    self.fds[tid,cpu]=fd
        except BaseException:self.close();raise
    def read(self):
        result={}
        for (tid,cpu),fd in self.fds.items():result[str(cpu)]=result.get(str(cpu),0)+struct.unpack('Q',os.read(fd,8))[0]/1e9
        return result
    def close(self):
        for fd in self.fds.values():os.close(fd)
        self.fds={}
