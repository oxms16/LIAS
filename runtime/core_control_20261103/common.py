"""Frozen references and shared utilities for the bounded controller batch."""
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PREP = ROOT/'core_abci_20261103'
OLD = ROOT/'source_response_20261103_v2'
sys.path.insert(0, str(PREP))
from be_readiness import command, inspect, save, sha, IMAGE, ASSETS
from mechanisms import Signals, partition, cpu_set
sys.path.insert(0, str(OLD))
from perf_frames import PerfFrames
from perf_lifecycle import stop_perf

MODEL = Path('/data/yfqiao/exper/test_inter/RF/rf_models_fi_10/rf_model_xapian_1800_0,1,2_0xfc000_iso_pid.pkl')
RF_FEATURES = ['cpu_clk_unhalted.ref_xclk','ref-cycles','cpu-migrations',
 'dtlb_load_misses.walk_completed_2m_4m','page_walker_loads.dtlb_l2','task-clock',
 'cpu_clk_unhalted.ref_tsc','bus-cycles','cpu_clk_unhalted.ref_xclk_any','cycle_activity.cycles_l1d_miss']
SOURCES = ['protocol.json','common.py','controller.py','check_controller.py','runtime.py',
 'run_cases.py','freeze_tau.py','analyze.py','verify_ready.py','run_all.sh','status.sh']


def protocol():
    return json.loads((HERE/'protocol.json').read_text())


def identities():
    result = {name:sha(HERE/name) for name in SOURCES}
    for path in [PREP/'mechanisms.py',PREP/'be_readiness.py',OLD/'collector_base.py',OLD/'perf_frames.py',OLD/'perf_lifecycle.py']:
        result[str(path.relative_to(ROOT))] = sha(path)
    result['external_rf_model'] = sha(MODEL)
    return result


def load_base():
    path=OLD/'collector_base.py'
    if sha(path)!='5c3445df70a3fce5accd848625f2d66546cde94b24c52491086b402867be8576':
        raise RuntimeError('Frozen collector changed')
    spec=importlib.util.spec_from_file_location('frozen_core_base',path)
    base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
    return base


def asset_check():
    for n,(_,h) in ASSETS.items():
        if not (PREP/'assets'/n).exists() or sha(PREP/'assets'/n)!=h:
            raise RuntimeError('Verified BE asset unavailable/changed: '+n)
    if command(['docker','image','inspect','--format','{{.Id}}',IMAGE]).strip()!=IMAGE:
        raise RuntimeError('Verified local BE image changed')
