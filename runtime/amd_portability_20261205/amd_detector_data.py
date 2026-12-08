"""Verified native AMD PC intervals and one-to-one offline latency joins."""
import csv
import hashlib
import json
import math
from pathlib import Path
import struct
import numpy as np

BASE = Path(__file__).resolve().parent
DATA = BASE/'characterization_20261206'
read = lambda p: json.loads(p.read_text())
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()


def load_seed(seed):
    qualification = read(DATA/'batch_qualification.json')
    assert qualification['passed'] and seed in (6481, 6482)
    events = read(DATA/'profile_event_pool.json')['events']
    cases = []
    for row in qualification['cases']:
        if row['seed'] != seed:
            continue
        for path, digest in row['hashes'].items():
            assert sha(DATA/path) == digest, path
        folder = DATA/'runs'/row['name']
        result = read(folder/'result.json')
        reports = read(folder/'reports.json')
        records = list(struct.iter_unpack('<QQQ', (folder/'lats.bin').read_bytes()))
        periods = []
        index = 0
        for i, report in enumerate(reports):
            count = report['requests']
            raw = records[index:index+count]
            assert len(raw) == count
            index += count
            if not i:
                continue
            begin = reports[i-1]['observed_seconds']
            end = report['observed_seconds']
            if .8 <= end-begin <= 1.5:
                periods.append(dict(begin=begin, end=end, p99_ms=report['p99_ns']/1e6,
                                    latencies=[r[2] for r in raw], index=i))
        assert 0 <= len(records)-index <= .1*len(records)
        frames = {}
        for fields in csv.reader((folder/'perf.csv').read_text().splitlines(), delimiter=';'):
            if len(fields) < 6 or fields[3] not in events:
                continue
            end = float(fields[0])
            assert fields[3] not in frames.setdefault(end, {})
            try:
                value = float(fields[1])
                assert math.isfinite(value) and value >= 0 and float(fields[5]) >= 10
                if fields[2] == 'msec':
                    value *= 1e6
                elif fields[2] == 'usec':
                    value *= 1e3
            except (ValueError, AssertionError):
                value = None
            frames[end][fields[3]] = value
        roi_frames, joined = [], []
        previous = 0.
        used = set()
        for end, items in sorted(frames.items()):
            begin, duration = previous, end-previous
            previous = end
            if not .8 <= duration <= 1.5 or set(items) != set(events) or any(v is None for v in items.values()):
                continue
            begin += result['perf_launch_return_seconds']
            end += result['perf_launch_return_seconds']
            frame = dict(begin=begin, end=end, rates=[items[e]/duration for e in events])
            # First observed ROI report is a conservative boundary. No latency
            # value, QPS compliance or report matching decides reference admission.
            if begin >= reports[0]['observed_seconds']:
                roi_frames.append(frame)
            if begin < reports[0]['observed_seconds']+1:
                continue
            options = [(max(0., min(end,p['end'])-max(begin,p['begin'])), i, p)
                       for i,p in enumerate(periods) if i not in used]
            if not options:
                continue
            overlap, i, period = max(options, key=lambda x:x[0])
            if overlap < .8*min(duration,period['end']-period['begin']):
                continue
            if abs((begin+end-period['begin']-period['end'])/2) > .25:
                continue
            used.add(i)
            joined.append(dict(**frame, p99_ms=period['p99_ms'],
                               latencies=period['latencies'], period_index=period['index']))
        assert len(roi_frames) >= 40, (row['name'],len(roi_frames))
        cases.append(dict(name=row['name'], seed=seed, qps=row['qps'], frames=roi_frames,
                          joined=joined, periods=periods, load_qualified=row['load_qualified'],
                          compliant_fraction=row['compliant_period_fraction'], hashes=row['hashes']))
    assert len(cases) == 6
    return events, cases


def matrices(cases):
    raw, latency, windows, labels, windows_by_case = [], [], [], [], []
    for case in cases:
        first = len(labels)
        used = set()
        alignments = []
        for i in range(len(case['frames'])-4):
            block = case['frames'][i:i+5]
            if any(abs(a['end']-b['begin']) > .1 for a,b in zip(block,block[1:])):
                continue
            begin, end = block[0]['begin'], block[-1]['end']
            options = []
            for j in range(len(case['periods'])-4):
                if j in used:
                    continue
                periods = case['periods'][j:j+5]
                if any(b['index']-a['index'] != 1 for a,b in zip(periods,periods[1:])):
                    continue
                start, stop = periods[0]['begin'], periods[-1]['end']
                overlap = max(0.,min(end,stop)-max(begin,start))
                offset = abs((begin+end-start-stop)/2)
                if overlap >= .8*max(end-begin,stop-start) and offset <= .5:
                    options.append((offset,-overlap,j,periods))
            if not options:
                continue
            offset, negative_overlap, j, periods = min(options,key=lambda item:item[:3])
            used.add(j)
            alignments.append(dict(centre_offset=offset,overlap_fraction=-negative_overlap/max(end-begin,periods[-1]['end']-periods[0]['begin'])))
            matrix = np.asarray([f['rates'] for f in block])
            statistics = np.stack([matrix.mean(axis=0), matrix.var(axis=0),
                                   *[np.percentile(matrix,p,axis=0) for p in (25,50,75)]],axis=1)
            windows.append(statistics)
            samples = sorted(t for period in periods for t in period['latencies'])
            p99 = samples[math.ceil(.99*len(samples))-1]
            raw.append(matrix.mean(axis=0))
            latency.append(p99/1e6)
            labels.append(int(p99 > 10_000_000))
        own = labels[first:]
        windows_by_case.append(dict(name=case['name'], qps=case['qps'],
                                    windows=len(own), violating=sum(own),
                                    strict_one_second_joins=len(case['joined']),
                                    max_window_centre_offset=max(a['centre_offset'] for a in alignments),
                                    min_window_overlap_fraction=min(a['overlap_fraction'] for a in alignments)))
    return np.asarray(raw), np.asarray(latency), np.asarray(windows), np.asarray(labels), windows_by_case
