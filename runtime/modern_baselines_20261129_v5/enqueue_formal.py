"""Queue only the exact current qualification; does not bypass its gate."""
import json,shlex,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent
value=json.loads((ROOT/'latest.json').read_text())
args=[sys.executable,'-u',str(ROOT/'formal_phase.py'),'--qualification-job',value['job'],'--parent-pid',str(value['pid'])]
command=' '.join(map(shlex.quote,args))+' > formal_driver.log 2>&1; echo $? > formal_driver.exit'
subprocess.run(['tmux','new-session','-d','-s','tpds_modern_formal45_'+str(value['pid']),'-c',str(ROOT),command],check=True)
print(json.dumps(dict(qualification=value,formal_planned=45,requires_all_technical_checks=True)))
