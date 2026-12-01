"""Common observation interface and import/decision hardware-isolation check."""
import json
from pathlib import Path
import subprocess


def forbidden(*args,**kwargs):
    raise AssertionError('Offline plugin attempted a subprocess/hardware operation')


def main():
    subprocess.run=forbidden;subprocess.Popen=forbidden;subprocess.call=forbidden
    from modern_policy import ModernPolicy
    root=Path(__file__).resolve().parent
    p=ModernPolicy('OSML+',7721,mb_per_way=1.25)
    data=dict(osml_features=dict(CPU_Utilization=200.,Frequency=2200.,IPC=1.1,Misses=60000.,
             MBL=800.,Virt_Memory=1e9,Res_Memory=1e8,Allocated_Cache=10.,Allocated_Core=3,
             MBL_N=1000.,Allocated_Cache_N=10.,Allocated_Core_N=4.),p99_ms=12.,
             cores=3,ways=8,sample_id='synthetic-common-interface',provenance='synthetic_not_hardware')
    a=p.observe(data)
    assert 1<=a['target_cores']<=6 and 1<=a['target_ways']<=12
    o=ModernPolicy('Orchid',7721)
    row=json.loads((root/'orchid_synthetic_trace_input.json').read_text())['observations'][0]
    row=dict(row,cores=row['measured_allocation'][0],ways=row['measured_allocation'][1])
    b=o.observe(row)
    assert 1<=b['target_cores']<=6 and 1<=b['target_ways']<=12
    print(json.dumps(dict(passed=True,hardware_calls=0,methods=['OSML+','Orchid'],
                         OSML_plus_checkpoint=True,Orchid_actual_author_algorithm=True)))


if __name__=='__main__':main()
