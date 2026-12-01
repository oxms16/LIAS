"""All four physical strategies:own QoS,cores,IIE,effective tau and fixed candidate."""
import argparse
import csv
import json
from pathlib import Path
from design import read, save, allocation


def analyze(root):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    p = read(root/'protocol.json')
    if not read(root/'read_only_audit.json')['passed']:
        raise RuntimeError('Independent audit required')
    out = root/'analysis'; out.mkdir(exist_ok=False)
    modes = ['S0', 'S2', 'S3', 'S4']
    colors = dict(zip(modes, ['#3269a8', '#25876c', '#d58529', '#8054a4']))
    cached, rows = {}, []
    for c in p['cases']:
        d = root/c['id']; r = read(d/'summary.json')
        fs = [json.loads(x) for x in (d/'frames.jsonl').read_text().splitlines()]
        reports = read(d/'reports.json')
        cached[c['high_qps'], c['seed'], c['strategy']] = r, fs, reports
        epochs = r['policy_parameters']['epochs']
        rows.append({**{k: c[k] for k in ['id', 'strategy', 'high_qps', 'seed']}, 'requests': r['requests'],
            'whole_ROI_request_P99_ms': r['pooled_p99_ms'],
            'high_period_P99_violation10_ratio': r['high_violation_ratio_10ms'],
            'high_period_P99_violation20_ratio': r['high_violation_ratio_20ms'],
            'ROI_core_seconds': allocation(r), 'actions': len(r['actions']),
            'final_cores': r['actions'][-1]['to_cores'] if r['actions'] else 3,
            'actual_steps': '/'.join(str(a['iie_cpu_step']) for a in r['actions']),
            'final_tau': r['policy_parameters']['tau'],
            'complete_fits': sum(e['fit_observed'] is not None for e in epochs),
            'incomplete_fits': sum(e['fit_observed'] is None for e in epochs) if c['strategy'] != 'S0' else 0,
            'tau_publications': sum(len(e['tau_updates']) for e in epochs)})
    with (out/'all_runs.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)
    images = []
    for q, seed in sorted({(c['high_qps'], c['seed']) for c in p['cases']}):
        fig, axes = plt.subplots(6, 1, figsize=(12, 16), sharex=True)
        for index, st in enumerate(modes):
            r, frames, reports = cached[q, seed, st]; roi = r['roi_seconds']
            axes[0].plot([x['observed_seconds']-roi for x in reports], [x['p99_ms'] for x in reports],
                         color=colors[st], label=st)
            edges = [0.]+[a['verified_seconds']-roi for a in r['actions']]+[r['LC_exit_seconds']-roi]
            cores = [3]+[a['to_cores'] for a in r['actions']]
            axes[1].step(edges, cores+[cores[-1]], where='post', color=colors[st], label=st)
            ax = axes[index+2]; fs = [f for f in frames if 'policy' in f]
            ax.plot([f['end_seconds']-roi for f in fs],
                    [f['policy']['value'] if f['policy']['ready'] else float('nan') for f in fs],
                    color=colors[st], label=f'{st} IIE (ready frames)')
            updates = [u for e in r['policy_parameters']['epochs'] for u in e['tau_updates']]
            tx = [0.]+[u['observed_seconds']-roi for u in updates]+[r['LC_exit_seconds']-roi]
            ty = [r['tau']]+[u['after'] for u in updates]
            ax.step(tx, ty+[ty[-1]], where='post', color='#bf434a', linestyle='--', label='Effective tau')
            for i, epoch in enumerate(r['policy_parameters']['epochs']):
                verified = epoch['verified_seconds']-roi
                ax.axvline(verified, linestyle=':', color=colors[st], alpha=.7)
                ax.axvspan(verified, verified+5., color='#efd795', alpha=.3)
                if st != 'S0':
                    finish = (epoch['fit_observed'] if epoch['fit_observed'] is not None else r['LC_exit_seconds'])-roi
                    ax.axvspan(verified+5., finish, color='grey', alpha=.17)
                    if epoch['candidate_tau'] is not None:
                        end = r['policy_parameters']['epochs'][i+1]['start_seconds']-roi if i+1 < len(r['actions']) else r['LC_exit_seconds']-roi
                        ax.hlines(epoch['candidate_tau'], epoch['fit_observed']-roi, end,
                                  color='grey', linestyle=':', label='Fixed candidate' if i == 0 else None)
            ax.set_ylabel(f'{st} IIE / tau')
        axes[0].set_yscale('log'); axes[0].set_ylabel('Period P99 (ms)')
        for bound in p['reference_qos_ms']:
            axes[0].axhline(bound, linestyle=':', color='grey', label=f'{bound} ms reference')
        axes[1].set_ylabel('Allocated LC cores'); axes[1].set_yticks([3, 4, 5, 6])
        axes[-1].set_xlabel('Seconds from each independent physical run ROI')
        for ax in axes:
            ax.axvline(60, linestyle='--', color='grey', alpha=.6); ax.grid(alpha=.15); ax.legend(fontsize=8)
        fig.suptitle(f'S0/S2/S3/S4 independent runs | 600 -> {q} QPS | seed {seed} | beta=0.5')
        fig.tight_layout(rect=(0, 0, 1, .97))
        name = f'tau_steps_q{q}_s{seed}.png'; fig.savefig(out/name, dpi=150); plt.close(fig); images.append(name)
    save(out/'analysis.json', {'all_runs': rows, 'figures': images,
         'scope': 'Each strategy has its own physical latency/CPU trace;all keep mu0. Tau is published after observation;grey candidate is fixed per action epoch. Unknown is not safe.'})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('root', type=Path)
    analyze(parser.parse_args().root.resolve())
