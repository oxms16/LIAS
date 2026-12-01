"""Read-only descriptive summary of the completed Xapian 36/36 application batch."""
import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median

from analyze_evaluation import metric,read


folder=Path(sys.argv[1])
assert read(folder/'batch_summary.json')==dict(planned=36,completed=36,all_passed=True)
assert read(folder/'independent_raw_audit_v2.json')['passed']
rows=[]
for case in read(folder/'protocol.json')['cases']:
    rows.append(metric(read(folder/case['id']/'summary.json')))
assert len(rows)==36
groups=defaultdict(dict)
for row in rows:
    key=(row['input'],row['traffic'],row['seed'])
    groups[key][row['mode']]=row
out=[]
for baseline in ('B','I'):
    for input_name in ('none','cpu','cache','memory'):
        pairs=[(g[baseline],g['C']) for key,g in groups.items() if key[0]==input_name]
        assert len(pairs)==3
        changes=[100*(c['p99_ms']/base['p99_ms']-1) for base,c in pairs]
        out.append(dict(input=input_name,baseline=baseline,pairs=3,C_lower_P99=sum(x<0 for x in changes),
                        median_p99_change_percent=median(changes),changes_percent=changes,
                        baseline_p99_ms=[base['p99_ms'] for base,c in pairs],C_p99_ms=[c['p99_ms'] for base,c in pairs]))
print(json.dumps(dict(application='xapian',runs=36,summary=out),ensure_ascii=False,indent=2))
