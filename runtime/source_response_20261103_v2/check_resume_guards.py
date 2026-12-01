"""Invalid cases and legacy/unapproved tau must fail before any experiment starts."""
import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from run_response import HERE,cases_for,identities


def check():
    p=json.loads((HERE/'protocol.json').read_text())
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp);case=copy.deepcopy(cases_for(p,'evaluation')[0]);case['high_qps']=9999
        (root/'bad_cases.json').write_text(json.dumps([case]))
        (root/'tau.json').write_text(json.dumps({'tau':1.2660074623438902,'source_identities':identities()}))
        cmd=[sys.executable,str(HERE/'run_response.py'),'--phase','evaluation','--out',str(root/'must_not_exist'),
             '--cases-file',str(root/'bad_cases.json'),'--tau',str(root/'tau.json'),'--execute']
        result=subprocess.run(cmd,capture_output=True,text=True)
        assert result.returncode!=0 and 'Continuation cases differ' in result.stderr
        assert not (root/'must_not_exist').exists()
        (root/'tau.json').write_text(json.dumps({'tau':1.2660074623438902,'source_identities':{}}))
        result=subprocess.run(cmd,capture_output=True,text=True)
        assert result.returncode!=0 and 'Source changed since independent calibration' in result.stderr
        assert not (root/'must_not_exist').exists()
    print('Resume guards passed:changed case and unapproved source identity stop before output/resource mutation.')


if __name__=='__main__':check()
