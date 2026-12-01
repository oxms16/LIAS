"""Post-run visual correction only; keep frozen acquisition/analyzer bytes."""
import argparse
import inspect
import json
from pathlib import Path
import analyze


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args();root=a.root.resolve()
    # The frozen analyzer uses stairs' default zero baseline, which closes the
    # last allocation to zero visually. Regenerate a separately named figure
    # with open endpoints; no signals, times, allocations or raw files change.
    source=inspect.getsource(analyze.plot)
    source=source.replace('stairs(cores,edges,label=', 'stairs(cores,edges,baseline=None,label=')
    source=source.replace('stairs(ways,edges,label=', 'stairs(ways,edges,baseline=None,label=')
    source=source.replace("d/'timeline.png'", "d/'timeline_reviewed.png'")
    namespace=dict(vars(analyze));exec(compile(source,'<reviewed-plot>','exec'),namespace)
    protocol=json.loads((root/'protocol.json').read_text())
    for c in protocol['cases']:namespace['plot'](root/c['id'],protocol)
