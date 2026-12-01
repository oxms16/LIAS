"""Independent NumPy representation/EWMA/UCL audit and complete2x2 edge export."""
import argparse
import math
from pathlib import Path

import numpy as np

from screen import HERE, load_data, read, replay, save, sha, table


def main(out):
    cases, hashes, _ = load_data(read(HERE/'plan.json'))
    selected = read(HERE/'final_plan.json')['candidate_features']
    rows, edges, checked = [], [], 0
    for case in cases:
        if case['prefix_only']:
            continue
        original = case['protocol']['eie_features']
        methods = {'original10': (original, False), 'original10_per_instruction': (original, True),
                   'stalls2_native_ablation': (selected, False), 'stalls2_per_instruction': (selected, True)}
        for name, (features, normalized) in methods.items():
            observed = replay(case, features, 'instructions' if normalized else None)
            valid = [r for r in observed if r['valid']]
            rates = np.array([[r['rates'][k] for k in features] for r in valid])
            if normalized:
                instructions = np.array([r['rates']['instructions'] for r in valid])
                assert (instructions > 0).all()
                rates = rates*(instructions[:20].mean()/instructions)[:, None]
            baseline = rates[:20].mean(axis=0)
            raw = np.abs((rates[20:]-baseline)/np.maximum(baseline, 1)).mean(axis=1)
            independent, z = {}, None
            for j, value in enumerate(raw):
                z = value if z is None else .3*value+.7*z
                window = raw[max(0, j-19):j+1]
                ucl = window.mean()+3*(window.std()+1e-6)*math.sqrt(.3/1.7)
                independent[id(valid[j+20])] = (float(value), float(z), float(ucl), j >= 19)
            streak, prior, last_end = 0, False, None
            for index, r in enumerate(observed):
                d = r['detector']
                if d['state'] != 'observed':
                    streak, prior = 0, False
                    last_end = r['end'] if r['valid'] else None
                    continue
                direct = independent[id(r)]
                for value, key in zip(direct[:3], ['raw', 'value', 'ucl']):
                    assert np.isclose(value, d[key], rtol=1e-11, atol=1e-11), (case['case'], name, key)
                assert direct[3] == d['ready']
                if last_end is not None and r['begin']-last_end > .05:
                    streak, prior = 0, False
                above = direct[3] and direct[1] > direct[2]
                streak = streak+1 if above else 0
                alarm = streak >= 3
                new = alarm and not prior
                assert (above, streak, alarm, new) == (d['above'], d['streak'], d['alarm'], d['new_alarm'])
                prior, last_end = alarm, r['end']
                checked += 1
                rows.append({'cohort': case['cohort'], 'case': case['case'], 'candidate': name,
                    'begin_seconds': r['begin'], 'end_seconds': r['end'], 'observed_seconds': r['observed'],
                    'event_seconds': case['event'], 'raw': d['raw'], 'value': d['value'], 'ucl': d['ucl'],
                    'ready': d['ready'], 'above': above, 'streak': streak, 'alarm': alarm, 'new_alarm': new})
                if new:
                    edges.append({'cohort': case['cohort'], 'case': case['case'], 'candidate': name,
                        'delay_vs_event_seconds': r['observed']-case['event'],
                        'full_postevent_confirmation': index >= 2 and observed[index-2]['begin'] >= case['event'],
                        'scope': 'Actual online-rule edge;strict full-postevent confirmation is a separate evaluation field'})
    out.mkdir(parents=True, exist_ok=False)
    table(out/'full2x2_observed_traces.csv', rows)
    table(out/'all_actual_confirmation_edges.csv', edges)
    save(out/'audit.json', {'passed': True, 'independently_checked_observations': checked,
        'source_files_sha256': hashes, 'script_sha256': sha(Path(__file__)),
        'screen_script_sha256': sha(HERE/'screen.py'), 'complete_edges': len(edges),
        'scope': 'Independent array mean/representation/EWMA/population-std UCL and frame-state reconstruction. All actual edges retained,including boundary-crossing or pre-event edges. No new acquisition.'})
    print(__import__('json').dumps({'passed': True, 'checked': checked, 'edges': len(edges)}))


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--out', type=Path, required=True)
    main(p.parse_args().out)
