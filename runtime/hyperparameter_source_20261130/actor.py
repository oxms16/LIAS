"""Complementary managed allocations plus an explicitly shared pressure PID class."""
import re
from common import APP_NAME,command,inspect,save
from runtime import Actor

class OwnedActor(Actor):
    def __init__(self,base,be,owner,cat,case,p,out):
        super().__init__(base,be,owner,cat);self.case,self.p,self.out=case,p,out;self.created=False;self.seen_live=False
        first=cat.split('L3CA COS definitions for Socket 1:')[0]
        self.original_cos3=re.search(r'L3CA COS3 => MASK (0x[0-9a-f]+)',first)[1]
        tail=cat.split('PID association information:')[1]
        assert re.search(r'COS3 => \(none\)',tail),'COS3 has another task owner'
    def prepare(self):
        args=['docker','create','--pull','never','--name',self.be,'--label','lias.core_control='+self.owner,'--label','lias.typed_source='+self.owner,
            '--network','none','--cpuset-cpus','3-9','--cpuset-mems','0','--memory','256m','--memory-swap','256m','--pids-limit','32',
            '--entrypoint','/bin/sh',self.p['source_spec']['idle_image'],'-c','while :; do sleep 30; done']
        save(self.out/'BE_launch.json',dict(command=args,role='idle_allocation_witness'))
        command(args);self.created=True;command(['docker','start',self.be])
        if self.case['external']=='cache':
            key='shared_pressure_mask' if self.case['layout']=='shared8' else 'private_cache_pressure_mask'
            command(['sudo','-n','pqos','--iface=os','-e','llc@0:3='+self.p['source_spec'][key]])
    def readback(self):
        d=inspect(self.be)
        return dict(resources=self.base.snapshot(APP_NAME),numa=inspect(APP_NAME)['HostConfig']['CpusetMems'],
            CAT=command(['sudo','-n','pqos','--iface=os','-s']),BE=dict(resources=d['HostConfig'],labels=d['Config']['Labels'],state=d['State']))
    def cleanup(self):
        if not self.created:return
        info=inspect(self.be);assert info['Config']['Labels'].get('lias.typed_source')==self.owner
        save(self.out/'BE_before_cleanup.json',info)
        if info['State']['Running']:command(['docker','stop','--time','3',self.be])
        command(['docker','rm',self.be]);self.created=False
    def restore(self,cpus):
        errors=super().restore(cpus)
        try:command(['sudo','-n','pqos','--iface=os','-e','llc@0:3='+self.original_cos3])
        except BaseException as e:errors.append('COS3_restore:'+str(e))
        return errors
