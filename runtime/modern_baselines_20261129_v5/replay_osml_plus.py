"""Replay explicitly supplied observations; no Docker/perf/pqos calls."""
import argparse
import json
from pathlib import Path
from osml_plus_adapter import OSMLPlus


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('trace',type=Path);p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    data=json.loads(args.trace.read_text(encoding='utf-8-sig'))
    policy=OSMLPlus(**data['settings'])
    rows=[]
    for obs in data['observations']:
        rows.append(policy.observe(**obs))
    args.output.write_text(json.dumps(dict(method='OSML+',hardware_verified=False,decisions=rows),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(dict(method='OSML+',decisions=len(rows),hardware_verified=False)))


if __name__=='__main__':main()
