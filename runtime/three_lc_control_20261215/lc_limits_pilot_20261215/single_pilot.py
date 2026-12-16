"""One-seed single-LC pilot with uniform caps and dedicated pressure CPUs."""

import json
import math
import os
import sys
import argparse
from pathlib import Path
from statistics import median

JOB = Path(__file__).resolve().parent
PREVIOUS = JOB.parent / "online_lc_be_20261214"
SEED = 7051
PRESSURES = ("cpu", "cache", "memory")


def build_runner():
    sys.path.insert(0, str(PREVIOUS))
    from calibrate import runner
    env = runner()
    source = (PREVIOUS/"online_lc.py").read_text(encoding="utf-8")
    replacements = (
        ('initial_cores=2, initial_ways=4)', 'initial_cores=2, initial_ways=4, max_cores=3, max_ways=5)'),
        ('worker = plan["workers"][0]', 'worker = plan["workers"][0]\n    worker_by_name = {s["name"]: s for s in plan["workers"]}'),
        ('detail = hardware.worker(worker, True)', 'worker = worker_by_name[event["target"]]\n                    detail = hardware.worker(worker, True)'),
        ('emit("pressure", pid=pid, frame=row)', 'emit("pressure", pressure=worker["kind"], pid=pid, frame=row)'),
        ('hardware.worker(worker, False)', 'hardware.worker(worker_by_name[event["target"]], False)'),
    )
    for expected, actual in replacements:
        count = source.count(expected)
        if count != (2 if expected.startswith('emit("pressure"') else 1):
            raise RuntimeError(f"Prior online controller does not match: {expected}")
        source = source.replace(expected, actual)
    adapted = JOB/"pilot_runtime.py"
    adapted.write_text(source, encoding="utf-8")
    # The source and its support modules are pinned in the previous job.
    sys.path.insert(0, str(PREVIOUS))
    values = dict(__name__="single_pilot_runtime", __file__=str(adapted))
    exec(compile(source, str(adapted), "exec"), values)
    from contextlib import contextmanager

    original = env["Hardware"]

    class DedicatedPressure(original):
        @contextmanager
        def pressure_pool(self):
            workers = self.p["workers"]
            self.p["workers"] = workers[:1]
            try:
                yield
            finally:
                self.p["workers"] = workers

        def preflight(self):
            with self.pressure_pool():
                super().preflight()

        def setup(self):
            with self.pressure_pool():
                super().setup()

        def verify(self):
            with self.pressure_pool():
                super().verify()

    env["Hardware"] = DedicatedPressure
    env["monitor"] = lambda *items: values["audited_monitor"](env, *items)
    return env, values


def summarize(out, app, target, windows):
    reports, samples, events, actions = [], [], [], []
    seen = set()
    with (out/"online.jsonl").open(encoding="utf-8") as raw:
        for line in raw:
            row = json.loads(line)
            kind = row["kind"]
            if kind == "report":
                stamp, rate, p99 = row["raw"].strip().splitlines()
                if stamp not in seen and rate.startswith("RPS:") and int(rate[4:]) > 0:
                    seen.add(stamp)
                    reports.append((row["observed"], int(p99)/1e6))
            elif kind == "pressure" and row["frame"]["valid"] and row["frame"]["full_interval"]:
                samples.append(row)
            elif kind == "event":
                events.append(row["event"])
            elif kind == "action" and row["action"]:
                actions.append(row["action"])
    result = {}
    for name, (begin, end) in windows.items():
        subset = [p99 for instant,p99 in reports if begin <= instant < end]
        if len(subset)<10:
            raise RuntimeError(f"Insufficient QoS observations: {name}, {app}")
        result[name] = dict(reports=len(subset), violations=sum(p99>target for p99 in subset),
                            median_period_p99_ms=median(subset))
        if name in PRESSURES:
            rows = [item for item in samples if item["pressure"]==name]
            values, matched = [], 0
            for row in rows:
                frame = row["frame"]
                end = frame["end_seconds"]
                previous = next((p99 for at,p99 in reversed(reports) if end-1.5<=at<=end), None)
                cycles = frame["events"]["cycles"]["count"]
                if previous is not None and cycles > 0:
                    matched += 1
                    if previous <= target:
                        values.append(frame["events"]["instructions"]["count"]/cycles)
            if len({sample["pid"] for sample in rows}) != 2 or matched < max(20, .75*len(rows)):
                raise RuntimeError(f"Insufficient pressure IPC observations: {name}, {app}")
            result[name].update(gated_ipc=math.fsum(values), matched_ipc_samples=matched)
    return dict(app=app, qos_ms=target, windows=result, resource_actions=actions,
                events=events)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--rps-only", action="store_true")
    args = parser.parse_args()
    env, controller = build_runner()
    from calibrate import QOS, read, save

    source = read(PREVIOUS/"formal_matrix.json")["cases"]
    status = dict(state="running", active=None, cases={})
    path = JOB/("pilot_status.json" if args.seed == SEED else f"pilot_s{args.seed}_status.json")
    for app, threshold in QOS.items():
        template = next(row for row in source if row["id"]==f"lc_{app}_cpu_s{args.seed}")
        stress = template["workers"][0]
        workers = [dict(stress, name=pressure, kind=pressure) for pressure in PRESSURES]
        events = [dict(at=at, target=pressure, kind=kind)
                  for pressure, start in zip(PRESSURES, (60,120,180))
                  for at,kind in ((start,"start"),(start+30,"stop"))]
        schedules = (
            ("rps_only", template["events"][:2] if app=="xapian" else [
                dict(at=60,kind="qps",target=app,value=template["events"][0]["value"]),
                dict(at=90,kind="qps",target=app,value=template["events"][1]["value"])],
             {"rps_high":(63,90)}, 125),
            ("pressure_only", events, dict(zip(PRESSURES, ((63,90),(123,150),(183,210)))), 240),
        )
        for kind, timeline, windows, duration in schedules:
            if args.rps_only and kind != "rps_only":
                continue
            name = f"{app}_{kind}_s{args.seed}"
            status["active"] = name
            save(path,status)
            case = dict(template, id=name, workers=workers, events=timeline, duration_seconds=duration)
            plan, configs = controller["prepare"](env,case)
            out = JOB/"runs"/name
            try:
                env["execute"](plan,configs,out)
                result = summarize(out,app,threshold,windows)
                save(out/"metrics.json",result)
                status["cases"][name] = {"state":"complete", **result}
            except (OSError, RuntimeError, ValueError) as exc:
                status["cases"][name] = dict(state="failed", error=str(exc))
                restoration = out/"restoration.json"
                if not restoration.exists() or not read(restoration)["ok"]:
                    status.update(state="restoration_unverified", active=None)
                    save(path,status)
                    raise
            save(path,status)
    status.update(state="complete" if all(v["state"]=="complete" for v in status["cases"].values())
                  else "completed_with_failures", active=None)
    save(path,status)


if __name__ == "__main__":
    os.environ.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    main()
