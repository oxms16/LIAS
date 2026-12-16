"""Collect independent low-load calibration at both new initial allocations."""

import hashlib
import json
import os
import sys
from pathlib import Path
from statistics import quantiles

JOB = Path(__file__).resolve().parent
SOURCE = JOB.parent / "three_lc_detection_20261207_v2"
QOS = {"xapian": 20, "moses": 30, "img-dnn": 20}
INITIAL = {"xapian": ("0-1", "f"), "moses": ("2-3", "3c0"),
           "img-dnn": ("4-5", "f000")}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, data):
    temp = path.with_suffix(".writing")
    temp.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temp.replace(path)


def lines(path):
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle]


def runner():
    source = (SOURCE / "run.py").read_text(encoding="utf-8")
    original = "if len(own) != 3 or bits.bit_count() != 6:"
    if source.count(original) != 1:
        raise RuntimeError("Calibration runner identity has changed")
    source = source.replace(original, "if len(own) != 2 or bits.bit_count() not in (4, 6):")
    source = source.replace("fcntl.LOCK_EX|fcntl.LOCK_NB", "fcntl.LOCK_EX")
    patched = JOB / "calibration_runtime.py"
    patched.write_text(source, encoding="utf-8")
    sys.path.insert(0, str(SOURCE))
    values = dict(__name__="calibration_runtime", __file__=str(patched))
    exec(compile(source, str(patched), "exec"), values)
    return values


def evidence(folder, app):
    signals = lines(folder / "signals.jsonl")
    values = [r["signals"]["iie"] for r in signals
              if 40 <= r["begin_seconds"] and r["end_seconds"] <= 90
              and r["signals"].get("ucl_ready") and r["signals"].get("iie") is not None]
    seen = {}
    for r in lines(folder / "reports.jsonl"):
        if 42 <= r["observed_seconds"] < 90:
            stamp, rate, p99 = r["raw_report"].strip().splitlines()
            if rate.startswith("RPS:") and int(rate[4:]) > 0:
                seen.setdefault(stamp, int(p99) / 1e6)
    violation = sum(p99 > QOS[app] for p99 in seen.values())
    if min(len(values), len(seen)) < 20:
        raise RuntimeError(f"Insufficient calibration coverage for {app}")
    return dict(tau=quantiles(values, n=20, method="inclusive")[-1],
                iie_samples=len(values), reports=len(seen), violations=violation,
                qos_ms=QOS[app], passed=violation / len(seen) <= 0.05,
                frames_sha256=hashlib.sha256((folder / "frames.jsonl").read_bytes()).hexdigest())


def main():
    controller = runner()
    reference = read(SOURCE / "runs/three_lc_qps_up_down/plan.json")
    plans = {app: (cpus, mask) for app, (cpus, mask) in INITIAL.items()}
    profiles = [(f"lc_{app}", app, cpus, mask) for app, (cpus, mask) in plans.items()]
    profiles.append(("be_xapian", "xapian", "0-1", "3f"))
    state = dict(state="running", active=None, calibration={})
    status = JOB / "calibration_status.json"
    for name, app, cpus, mask in profiles:
        state["active"] = name
        save(status, state)
        folder = JOB / "profiles" / name
        plan_path = JOB / f"{name}_calibration.json"
        lc = next(lc for lc in reference["lcs"] if lc["name"] == app)
        plan = dict(reference, phase="calibration", duration_seconds=95, seed=7151,
                    lcs=[dict(lc, cpus=cpus, mask=mask)], workers=[], events=[],
                    global_lock=str(JOB.parent / "xapian_experiment.lock"))
        save(plan_path, plan)
        try:
            if not folder.exists():
                design, configs = controller["load_plan"](plan_path)
                controller["execute"](design, configs, folder)
            if not read(folder / "status.json")["ok"]:
                raise RuntimeError(f"Calibration hardware run failed: {name}")
            state["calibration"][name] = evidence(folder, app)
        except BaseException as exc:
            state.update(state="failed", error=repr(exc))
            save(status, state)
            raise
        save(status, state)
    passed = all(result["passed"] for result in state["calibration"].values())
    state.update(state="complete" if passed else "baseline_failed", active=None)
    save(status, state)


if __name__ == "__main__":
    os.environ.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    main()
