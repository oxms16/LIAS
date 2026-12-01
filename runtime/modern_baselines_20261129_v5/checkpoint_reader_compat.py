"""Process-local compatibility for reading original TF checkpoints without TF.

Used only by local export tools. No author scheduler or checkpoint is modified.
"""
import collections
import inspect
import os
from pathlib import Path
import sys
import threading
import types
import numpy as np

ROOT=Path(__file__).resolve().parent


def reader_class():
    if not hasattr(np,'string_'):np.string_=np.bytes_
    if not hasattr(np,'unicode_'):np.unicode_=np.str_
    if not hasattr(inspect,'ArgSpec'):
        inspect.ArgSpec=collections.namedtuple('ArgSpec','args varargs keywords defaults')
    if not hasattr(os,'pread'):
        lock=threading.Lock()
        def pread(fd,size,offset):
            with lock:
                if os.name=='nt':
                    import msvcrt
                    msvcrt.setmode(fd,os.O_BINARY)
                current=os.lseek(fd,0,os.SEEK_CUR)
                try:
                    os.lseek(fd,offset,os.SEEK_SET)
                    return os.read(fd,size)
                finally:os.lseek(fd,current,os.SEEK_SET)
        os.pread=pread
    sys.path.insert(0,str(ROOT/'reader_dependencies'))
    package=types.ModuleType('tensorflow_checkpoint_reader')
    package.__path__=[str(ROOT/'compat/tensorflow-checkpoint-reader/tensorflow_checkpoint_reader')]
    sys.modules[package.__name__]=package
    from tensorflow_checkpoint_reader.py_checkpoint_reader import NewCheckpointReader
    return NewCheckpointReader
