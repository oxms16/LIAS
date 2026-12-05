"""Vendor the audited policy and build provenance-bearing application inputs."""
import ast
import hashlib
import json
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OLD = ROOT / 'experiments/moving_ref_rf_bic_20261123'


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    vendor = HERE / 'vendor'
    vendor.mkdir(exist_ok=True)
    names = ['controller.py', 'moving_signals.py', 'signals_live.py', 'sampling.py', 'rf_inference.py']
    origins = {name: OLD / name for name in names}
    origins.update(screen=ROOT / 'experiments/eie_screen_20261106/screen.py',
                   perf_frames=ROOT / 'experiments/source_response_20261103_v2/perf_frames.py',
                   perf_lifecycle=ROOT / 'experiments/source_response_20261103_v2/perf_lifecycle.py')
    manifest = {}
    for name, source in origins.items():
        name = name if name.endswith('.py') else name + '.py'
        target = vendor / name
        shutil.copyfile(source, target)
        manifest['vendor/' + name] = {'origin': source.relative_to(ROOT).as_posix(), 'sha256': digest(source)}
    for app in ['xapian', 'moses', 'img-dnn']:
        target = HERE / 'models' / app
        target.mkdir(parents=True, exist_ok=True)
        for name in ['RF_candidate.joblib', 'rf_arrays.npz', 'model_identity.json']:
            source = OLD / 'models' / app / name
            shutil.copyfile(source, target / name)
            manifest[(target / name).relative_to(HERE).as_posix()] = {'origin': source.relative_to(ROOT).as_posix(), 'sha256': digest(source)}
    wrapper = ROOT / 'experiments/sc_generalization_20261116/be_metrics.c'
    shutil.copyfile(wrapper, HERE / 'be_metrics.c')
    manifest['be_metrics.c'] = {'origin': wrapper.relative_to(ROOT).as_posix(), 'sha256': digest(wrapper)}
    save(HERE / 'vendor_identity.json', manifest)

    notebook = ROOT / 'revision\u51c6\u5907/server_readonly_20261031/Fig11_plot_final_paper.ipynb'
    top = None
    for cell in read(notebook)['cells']:
        if cell['cell_type'] != 'code':
            continue
        try:
            parsed = ast.parse(''.join(cell['source']))
        except SyntaxError:
            continue
        for node in parsed.body:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id == 'top10':
                top = ast.literal_eval(node.value)
    assert top is not None
    notebook_b = ROOT / 'revision\u51c6\u5907/server_readonly_20261031/Fig10_quantify_BE_paper.ipynb'
    assignments = []
    for cell in read(notebook_b)['cells']:
        if cell['cell_type'] != 'code':
            continue
        try:
            parsed = ast.parse(''.join(cell['source']))
        except SyntaxError:
            continue
        for node in parsed.body:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id == 'selected_events':
                try:
                    value = ast.literal_eval(node.value)
                except (ValueError, TypeError):
                    continue
                if isinstance(value, list) and len(value) >= 10 and isinstance(value[0], (tuple, list)):
                    assignments.append([pair[0] for pair in value[:10]])
    assert len(assignments) == 6
    # The source cell contains these six assignments in plotting order.
    b_order = ['xapian', 'img-dnn', 'masstree', 'specjbb', 'moses', 'login']
    settings = read(OLD / 'paper_BCDF_plan_v2.json')['applications']
    existing = read(OLD / 'app_specs.json')
    apps = {}
    for entry in settings:
        app = entry['application']
        model = read(OLD / 'models' / app / 'model_identity.json') if app in existing else None
        iie = model['iie_features'] if model else top.get(app)
        if app == 'masstree':
            iie = iie[:5]  # Original Fig.11 explicitly used the first five.
        apps[app] = {
            'container': app, 'max_qps': entry['max_qps'], 'original_eie_qps': entry['original_B_qps'],
            'qos_ms': entry['qos_ms'], 'cores': entry['cores'], 'ways': entry['ways'],
            'threads': entry['threads'], 'root': '/home/OSML_Artifact/apps/tailbench-v0.9/' + app,
            'eie_features': model['eie_features'] if model else assignments[b_order.index(app)],
            'iie_features': iie, 'iie_feature_status': 'EXISTING_SOURCE' if iie else 'MISSING_EXISTING_SELECTION',
            'feature_source': {'IIE': str(notebook.relative_to(ROOT)), 'EIE': str(notebook_b.relative_to(ROOT)),
                               'deployed_model_identity': model['model_sha256'] if model else None},
            'initial_tau': existing[app]['tau'] if app in existing else None,
            'system_low_qps': existing[app]['low_qps'] if app in existing else None,
            'system_high_qps': existing[app]['high_qps'] if app in existing else None,
            'executable': {'masstree': 'mttest_integrated', 'specjbb': 'java'}.get(app, app + '_integrated'),
        }
    existing_apps_path = HERE / 'applications.json'
    if existing_apps_path.exists():
        previous = read(existing_apps_path)
        if previous.get('login', {}).get('iie_feature_status') == 'FROZEN_BY_ORIGINAL_PIPELINE':
            for key in ('iie_features', 'iie_feature_status', 'iie_selection_sha256', 'iie_selection_path'):
                apps['login'][key] = previous['login'][key]
    save(HERE / 'applications.json', apps)
    save(HERE / 'feature_sources.json', {'Fig10': digest(notebook_b), 'Fig11': digest(notebook),
                                      'EIE_assignment_order': b_order,
                                      'Login_IIE': 'Not found in original Fig11 or searched notebooks; never substitute EIE features.'})
    print(json.dumps({'applications': len(apps), 'missing_IIE': [a for a, s in apps.items() if not s['iie_features']],
                      'vendored_files': len(manifest), 'strategy_retrained': False}))


if __name__ == '__main__':
    main()
