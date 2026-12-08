"""Reuse controller tests and check real archived native FM output parsing."""
import json
import math
from common_io import BASE,read,sha,save
from productive_BE import parse_completed_FM
import qualify_offline

qualify_offline.main()
log=(BASE/'BE_parser_fixture.log').read_text()
metrics,seconds=parse_completed_FM(log)
assert math.isclose(seconds,74.864680573,abs_tol=1e-9)
changed=dict(metrics);changed['exit_code']=1
line=next(line for line in log.splitlines() if line.startswith('LIAS_FM_METRICS '))
bad=[log.replace('transaction number is 250000','transaction number is 249999'),
     log.replace('\n829\n','\n830\n'),log.replace(line,''),
     log.replace(line,'LIAS_FM_METRICS '+json.dumps(changed))]
for fixture in bad:
    rejected=False
    try:parse_completed_FM(fixture)
    except AssertionError:rejected=True
    assert rejected,'Invalid complete-work evidence accepted'
gate=read(BASE/'offline_qualification.json')
gate.update(FM_archived_output_parser_passed=True,FM_invalid_output_checks=len(bad),
            privileged_cpuset_check_pending=True,source_manifest_sha256=sha(BASE/'source_manifest.json'))
save(BASE/'offline_qualification.json',gate)
print('OFFLINE FM: original completed log parsed; four incomplete/invalid logs rejected; no workload started')
