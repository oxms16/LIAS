"""Recompute B/C descriptive statistics from all 60 completed formal runs."""
import argparse
import csv
import gzip
import hashlib
import json
import math
from collections import defaultdict, deque
from pathlib import Path
from statistics import mean, median, stdev

import numpy as np

HERE = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output-dir', type=Path,
                    default=HERE.parents[1]/'reproduced/BC_revision_20261124')
OUT = parser.parse_args().output_dir.resolve()
OUT.mkdir(parents=True, exist_ok=True)
with gzip.open(HERE / 'BC_evidence.json.gz', 'rt', encoding='utf-8') as source:
    data = json.load(source)
manifest = json.loads((HERE.parents[1] / 'output/final_experiment_handoff_20261124/manifest.json').read_text(encoding='utf-8-sig'))
expected_prior = {r['name']:r['sha256'] for r in manifest['files']}
prior_locations = {r['case']:r['local_folder'] for r in manifest['mapping'] if r['kind']=='formal'}
expected_gap = {r['case']:r['summary_sha256'] for r in data['gap_verification']['records'] if r['kind']=='formal'}
hash_checks = 0
for entry in data['runs']:
    if entry['case_id'] in prior_locations:
        for name,digest in entry['sha256'].items():
            expected = expected_prior.get(prior_locations[entry['case_id']]+'/'+name)
            if expected is not None:
                assert digest == expected, (entry['case_id'],name,'source changed')
                hash_checks += 1
    else:
        assert entry['sha256']['summary.json'] == expected_gap[entry['case_id']]
        hash_checks += 1


def corr(x, y):
    if len(x) < 3 or np.std(x) == 0 or np.std(y) == 0:
        return None
    return float(np.corrcoef(x, y)[0, 1])


def close(a, b):
    assert math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9), (a, b)


def write_csv(name, rows):
    if not rows:
        return
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with (OUT / name).open('w', encoding='utf-8-sig', newline='') as out:
        w = csv.DictWriter(out, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


run_rows, event_rows, phase_rows, aligned_rows, signal_rows = [], [], [], [], []
verification = {'formal_runs': 0, 'terms_checked': 0, 'EIE_values_checked': 0,
                'UCL_values_checked': 0, 'IIE_values_checked': 0, 'empty_reports_excluded': 0,
                'request_count_differences': [], 'archived_hash_checks':hash_checks}
for entry in data['runs']:
    files = entry['files']
    summary, audit, protocol = files['summary.json'], files['audit.json'], files['effective_protocol.json']
    case, frames, reports, events = files['case.json'], files['frames.jsonl'], files['reports.json'], files['driver_events.json']
    stage, app = case['stage'], case['application']
    assert summary['status'] == 'passed' and audit['passed'] and files['restoration.json']['passed']
    assert summary['RF_calls'] == 0 and not summary['actions']
    assert summary['checks']['request_count']
    if summary['requests'] != case['expected_requests']:
        verification['request_count_differences'].append(dict(case=case['id'], actual=summary['requests'],
                                                            expected=case['expected_requests'],
                                                            difference=summary['requests']-case['expected_requests']))
    assert protocol['aggregation'] == 'absolute_per_term_mean_direct_mu_skip_zero'
    assert protocol['confirmation'] == 3
    assert protocol['UCL'] == 'smoothed_W20_current_ddof1_L3_alpha0.3_no_epsilon'
    verification['formal_runs'] += 1
    valid = []
    smoothed, window = None, deque(maxlen=20)
    iie_new_frames = set()
    previous_iie_alarm = False
    for f in frames:
        pol = f.get('iie_policy', {})
        current_iie_alarm = bool(pol.get('ready') and pol.get('alarm'))
        if current_iie_alarm and not previous_iie_alarm:
            iie_new_frames.add(f['stream_frame_id'])
        previous_iie_alarm = current_iie_alarm
        s = f.get('signals', {})
        if not s or s.get('eie') is None:
            continue
        for term_key, feature_key in [('eie_terms', 'eie_features'), ('iie_terms', 'iie_features')]:
            if term_key == 'iie_terms' and stage == 'B':
                assert not s.get(term_key)
                continue
            means = s['reference']
            terms = s[term_key]
            expected = {p: (f['rates'][p] - means[p]) / means[p]
                        for p in protocol['application'][feature_key] if means[p] > 0}
            assert set(terms) == set(expected)
            for p, v in expected.items():
                close(v, terms[p])
                verification['terms_checked'] += 1
        raw = mean(abs(v) for v in s['eie_terms'].values())
        close(raw, s['raw_eie'])
        smoothed = raw if smoothed is None else .3 * raw + .7 * smoothed
        close(smoothed, s['eie'])
        window.append(smoothed)
        verification['EIE_values_checked'] += 1
        if s.get('ucl_ready'):
            assert len(window) == 20
            close(mean(window) + 3 * math.sqrt(.3 / 1.7) * stdev(window), s['ucl'])
            verification['UCL_values_checked'] += 1
            valid.append(f)
        if s.get('iie') is not None:
            close(mean(abs(v) for v in s['iie_terms'].values()), s['iie'])
            verification['IIE_values_checked'] += 1
        signal_rows.append(dict(case=case['id'], stage=stage, application=app, BE=case['BE'], seed=case['seed'],
                                roi_seconds=f['end_seconds']-summary['ROI_seconds'],
                                EIE=s['eie'], UCL=s['ucl'], IIE=s['iie'],
                                tau=f.get('iie_policy', {}).get('threshold'),
                                EIE_alarm=s['eie_alarm'], EIE_new_alarm=s['eie_new_alarm'],
                                IIE_alarm=f.get('iie_policy', {}).get('alarm'),
                                IIE_streak=f.get('iie_policy', {}).get('streak')))
    # Same valid full counter intervals and nonempty reports for EIE, IIE and CPI.
    pairs = []
    for f in valid:
        available = [r for r in reports if f['begin_seconds'] < r['observed_seconds'] <= f['end_seconds']]
        nonempty = [r for r in available if r['completed_since_last_report'] > 0 and math.isfinite(r['p99_ms'])]
        verification['empty_reports_excluded'] += len(available) - len(nonempty)
        if not nonempty or f['rates'].get('instructions', 0) <= 0:
            continue
        r = nonempty[-1]
        x = dict(case=case['id'], stage=stage, application=app, BE=case['BE'], seed=case['seed'],
                 time=f['end_seconds']-summary['ROI_seconds'], report_id=r['id'],
                 EIE=f['signals']['eie'], IIE=f['signals']['iie'],
                 CPI=f['rates']['cpu-cycles']/f['rates']['instructions'], latency_ms=r['p99_ms'])
        aligned_rows.append(x)
        pairs.append(x)
    rr = dict(case=case['id'], stage=stage, application=app, BE=case['BE'], seed=case['seed'],
              cores=protocol['application']['cores'], ways=protocol['application']['ways'],
              qps_trace=json.dumps(case['qps_trace']), qos_ms=protocol['application']['qos_ms'],
              tau=protocol['tau0'], iie_PCs=len(protocol['application']['iie_features'] or []),
              requests=summary['requests'], all_request_P99_ms=summary['pooled_p99_ms'],
              active_valid_fraction=summary['monitor_valid_fraction'], correlation_frames=len(pairs))
    for label in ['EIE', 'CPI', 'IIE']:
        available = [x for x in pairs if x[label] is not None]
        rr[label+'_Pearson'] = corr([x[label] for x in available], [x['latency_ms'] for x in available])
        rr[label+'_abs_Pearson'] = abs(rr[label+'_Pearson']) if rr[label+'_Pearson'] is not None else None
    target_events = [e for e in events if e['kind'] == ('BE_start' if stage == 'B' else 'qps')]
    alarm_key = 'eie_alarm' if stage == 'B' else 'alarm'
    for ei, e in enumerate(target_events):
        begin = e['observed_seconds']
        chosen = [f for f in valid if f['begin_seconds'] >= begin and f['end_seconds'] <= begin + 15]
        prior = [f for f in valid if f['end_seconds'] <= begin]
        def alarm(f):
            return bool(f['signals'].get(alarm_key)) if stage == 'B' else bool(f.get('iie_policy', {}).get(alarm_key))
        def new(f):
            return bool(f['signals'].get('eie_new_alarm')) if stage == 'B' else f['stream_frame_id'] in iie_new_frames
        onsets, active = [f for f in chosen if new(f)], [f for f in chosen if alarm(f)]
        er = dict(case=case['id'], stage=stage, application=app, BE=case['BE'], seed=case['seed'],
                  event_index=ei+1, event=e['kind'], qps=e.get('qps'),
                  target_load_percent=round(100*e['qps']/protocol['application']['max_qps'],5) if e.get('qps') else None,
                  actual_event_roi_seconds=begin-summary['ROI_seconds'],
                  eligible_seconds=sum(f['interval_seconds'] for f in chosen),
                  prior_alarm=bool(prior and alarm(prior[-1])), new_confirmation=bool(onsets),
                  confirmed_in_window=bool(active),
                  new_delay_seconds=onsets[0]['observed_seconds']-begin if onsets else None)
        er['eligible'] = er['eligible_seconds'] >= 12
        event_rows.append(er)
    first_event = target_events[0]['observed_seconds']
    pre = [f for f in valid if f['end_seconds'] < first_event]
    rr['baseline_new_EIE_alarms'] = sum(f['signals']['eie_new_alarm'] for f in pre)
    rr['baseline_seconds'] = sum(f['interval_seconds'] for f in pre)
    rr['baseline_EIE_alarm_fraction'] = mean([f['signals']['eie_alarm'] for f in pre]) if pre else None
    if stage == 'C':
        rr['baseline_new_IIE_alarms'] = sum(f['stream_frame_id'] in iie_new_frames for f in pre)
        rr['baseline_IIE_alarm_fraction'] = mean([bool(f.get('iie_policy', {}).get('alarm')) for f in pre]) if pre else None
        for level in case['evaluation_levels']:
            start, end = summary['ROI_seconds']+level['begin'], summary['ROI_seconds']+level['end']
            ff = [f for f in valid if f['begin_seconds'] >= start and f['end_seconds'] <= end]
            rp = [r for r in reports if start < r['observed_seconds'] <= end and r['completed_since_last_report'] > 0]
            phase_rows.append(dict(case=case['id'], application=app, seed=case['seed'], percent=level['percent'],
                                   qps=level['qps'], frames=len(ff),
                                   median_IIE=median([f['signals']['iie'] for f in ff]) if ff else None,
                                   median_CPI=median([f['rates']['cpu-cycles']/f['rates']['instructions'] for f in ff if f['rates'].get('instructions',0)>0]) if ff else None,
                                   IIE_alarm_fraction=mean([bool(f.get('iie_policy', {}).get('alarm')) for f in ff]) if ff else None,
                                   median_periodic_P99_ms=median([r['p99_ms'] for r in rp]) if rp else None,
                                   periodic_QoS_violation_fraction=mean([r['p99_ms']>protocol['application']['qos_ms'] for r in rp]) if rp else None))
    run_rows.append(rr)

assert len(run_rows) == 60
assert len({(r['stage'],r['application'],r['BE'],r['seed']) for r in run_rows}) == 60
groups = defaultdict(list)
for r in run_rows:
    groups[(r['stage'], r['application'], r['BE'])].append(r)
group_rows=[]
for (stage, app, be), rows in groups.items():
    assert len(rows) == 3
    gr=dict(stage=stage, application=app, BE=be, runs=3,
            qps_trace=rows[0]['qps_trace'], cores=rows[0]['cores'], ways=rows[0]['ways'])
    for key in ['EIE_abs_Pearson','CPI_abs_Pearson','IIE_abs_Pearson','all_request_P99_ms']:
        vals=[r[key] for r in rows if r[key] is not None]
        gr['mean_'+key]=mean(vals) if vals else None
        gr['median_'+key]=median(vals) if vals else None
    ee=[e for e in event_rows if e['stage']==stage and e['application']==app and e['BE']==be]
    gr.update(eligible_events=sum(e['eligible'] for e in ee), new_events=sum(e['new_confirmation'] for e in ee),
              active_events=sum(e['confirmed_in_window'] for e in ee), prior_active_events=sum(e['prior_alarm'] for e in ee))
    group_rows.append(gr)

app_rows=[]
for stage in ['B','C']:
    for app in sorted({r['application'] for r in run_rows if r['stage']==stage}):
        rr=[r for r in run_rows if r['stage']==stage and r['application']==app]
        er=[e for e in event_rows if e['stage']==stage and e['application']==app]
        a=dict(stage=stage, application=app, runs=len(rr), eligible_events=sum(e['eligible'] for e in er),
               new_events=sum(e['new_confirmation'] for e in er), prior_active_events=sum(e['prior_alarm'] for e in er),
               active_events=sum(e['confirmed_in_window'] for e in er),
               median_detected_delay=median([e['new_delay_seconds'] for e in er if e['new_confirmation']]) if any(e['new_confirmation'] for e in er) else None)
        for key in ['EIE_abs_Pearson','CPI_abs_Pearson','IIE_abs_Pearson']:
            vals=[r[key] for r in rr if r[key] is not None]
            a['mean_'+key]=mean(vals) if vals else None
        app_rows.append(a)

write_csv('BC_run_statistics.csv',run_rows)
write_csv('BC_event_statistics.csv',event_rows)
write_csv('C_phase_statistics.csv',phase_rows)
write_csv('BC_group_statistics.csv',group_rows)
write_csv('BC_application_statistics.csv',app_rows)
write_csv('BC_aligned_signal_latency.csv',aligned_rows)
write_csv('BC_signal_series.csv',signal_rows)
summary={'runs':run_rows,'groups':group_rows,'applications':app_rows,'events':event_rows,'C_phases':phase_rows,
         'verification':verification,'counts':{'B':45,'C':15,'B_events':45,'C_up_events':sum(e['stage']=='C' for e in event_rows)},
         'correlation_definition':'per-run Pearson; EIE/CPI share UCL-ready valid full frames and last nonempty periodic-P99 report observed within each frame; absolute per-run coefficients averaged equally',
         'event_definition':'new alarm rising edge within 15s after observed event confirmation; EIE uses recorded new_alarm; C uses false-to-true IIE alarm transition because its streak saturates at 3. Only full frames wholly inside window; prior alarms and eligible seconds reported separately.',
         'source_evidence_sha256':hashlib.sha256((HERE/'BC_evidence.json.gz').read_bytes()).hexdigest(),
         'scope':'Five completed LC applications; Login paused. No raw perf or request-level latency re-audit claimed here; recorded rates, references, terms, smoothing and UCL independently recalculated.'}
(OUT/'BC_statistics.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
print(json.dumps({'verification':verification,'applications':app_rows},indent=2))
