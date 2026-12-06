"""Read-only source locations and audit records for the authorized first step."""
import hashlib,json
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
BASE=ROOT/'revision\u51c6\u5907/\u5b9e\u9a8c\u8bb0\u5f55/20261116_\u53c2\u6570\u654f\u611f\u6027\u4e0e\u51c6\u5907\u6210\u672c'
SOURCE=ROOT/'revision\u51c6\u5907/\u5b9e\u9a8c\u8bb0\u5f55/20261110_R2-1\u52a8\u6001\u6df7\u5408\u89c2\u6d4b/formal45_20261111_v1/evaluation'
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def save(p,v):p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def configurations():
    base=dict(W=20,alpha=.3,L=3.,k=3,tau_multiplier=1.,fixed=False)
    rows=[dict(id='default',factor='default',**base)]
    for key,values in [('W',[10,30]),('alpha',[.1,.5]),('L',[2.,4.]),('k',[2,4]),('tau_multiplier',[.8,1.2])]:
        for v in values:rows.append(dict(base,id=f'{key}_{v}',factor=key,**{key:v}))
    rows.append(dict(base,id='fixed_T',factor='fixed_T',fixed=True))
    return rows
