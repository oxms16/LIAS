"""Closed-loop LC monitor using the frozen portable LIAS engine."""

import argparse
import json
import os
import signal
import subprocess
import time
import traceback
from pathlib import Path

from admission import allocate
from calibrate import JOB, SOURCE, read, runner, save
from design import change

MODELS = JOB.parent / "retest126_counteronly_20261207_v3/external/runtime_source/models"


class Counter:
    def __init__(self, env, hardware, name, pid, features, seconds, origin):
        self.path = hardware.out / f"{name}.perf"
        self.log = self.path.with_suffix(".log").open("w")
        self.started = time.monotonic() - origin
        self.process = subprocess.Popen(
            ["perf", "stat", "-I", str(round(seconds * 1000)), "-x", ";",
             "-e", ",".join(features), "-p", str(pid), "-o", str(self.path)],
            stdout=self.log, stderr=subprocess.STDOUT, start_new_session=True)
        hardware.perfs[name] = (self.process, self.log)
        self.read = env["PerfFrames"](self.path, features, 10.)
        self.seconds = seconds

    def stop(self):
        if self.process.poll() is None:
            os.killpg(self.process.pid, signal.SIGINT)
            self.process.wait(timeout=10)

    def frames(self, now):
        for frame in self.read.poll():
            end = self.started + frame["perf_seconds"]
            duration = frame["interval_seconds"]
            yield dict(frame, begin_seconds=end-duration, end_seconds=end,
                       observed_seconds=max(now, end),
                       full_interval=.8*self.seconds <= duration <= 1.5*self.seconds)


def prepare(env, case):
    reference = read(SOURCE / "runs/three_lc_qps_up_down/plan.json")
    profile = read(JOB / "calibration_status.json")["calibration"]
    if any(not profile[item["calibration"]]["passed"] for item in case["lcs"]):
        raise RuntimeError("Starting load has not passed independent calibration")
    lcs = []
    for row in case["lcs"]:
        spec = next(s for s in reference["lcs"] if s["name"] == row["application"])
        lcs.append(dict(spec, cpus=row["initial_cpus"], mask=row["initial_mask"]))
    # Reserve an additional empty, explicitly owned COS for pressure.
    groups = [f"COS{i}" for i in range(1, len(lcs)+2)]
    pressure_reference = read(JOB.parent/"concurrent_detection_20261207_v3/runs/evaluation/two_lc_cpu/plan.json")
    plan = dict(reference, phase="online", duration_seconds=case["duration_seconds"],
                seed=case["seed"], lcs=lcs, workers=case["workers"], events=case["events"],
                reuse_resctrl_groups=groups, stress_image=pressure_reference["stress_image"],
                global_lock=str(JOB.parent / "xapian_experiment.lock"))
    configs = {}
    for item in case["lcs"]:
        app = item["application"]
        config = read(SOURCE / "configs" / f"{app}.json")
        model = MODELS / app / "rf_arrays.npz"
        config["model_path"] = str(model)
        config["resources"].update(initial_cores=2, initial_ways=4, max_cores=3, max_ways=5)
        config["learning"]["initial_tau"] = profile[item["calibration"]]["tau"]
        configs[app] = config
    return plan, configs


def monitor(env, plan, configs, out, hardware, native_work=None):
    from lias import LiasConfig, LiasEngine
    from lias.classifier import RandomForest
    from lias.engine import Allocation

    cmd, cpus = env["cmd"], env["cpus"]
    origin = time.monotonic()
    specs = {row["name"]: row for row in plan["lcs"]}
    engines = {name: LiasEngine(LiasConfig.from_dict(cfg)) for name, cfg in configs.items()}
    forests = {name: RandomForest(e.config.model_path, e.config.rf_features,
                                 e.config.model_sha256) for name, e in engines.items()}
    pending, streams, pressure, reports = {}, {}, {}, {}
    counts = dict.fromkeys(specs, 0)
    ready = set()
    last_report = -2
    worker = None
    initial = {name: (cpus(s["cpus"]), int(s["mask"], 16)) for name,s in specs.items()}
    readiness_after = plan["readiness_deadline_seconds"]
    native_running, native_results = {}, {}
    schedule = iter(plan["events"])
    event = next(schedule, None)

    def stream(name, features, seconds):
        if name in streams:
            streams[name].stop()
        counts[name] += 1
        streams[name] = Counter(env, hardware, f"{name}_{counts[name]}", hardware.lc_pids[name],
                                features, seconds, origin)

    def share(s):
        return cpus(s["cpus"]), int(s["mask"], 16)

    def update_group(spec, target):
        target_cpus, mask = target
        group = hardware.group_for(spec)
        lines = (group / "schemata").read_text().splitlines()
        schema = next(line.strip()[3:] for line in lines if line.strip().startswith("L3:"))
        domains = dict(entry.split("=") for entry in schema.split(";"))
        domains[str(plan["cache_domain"])] = f"{mask:x}"
        (group / "schemata").write_text("L3:" + ";".join(f"{k}={v}" for k, v in domains.items()) + "\n")
        new_cpus = ",".join(str(cpu) for cpu in sorted(target_cpus))
        (group / "cpus_list").write_text(new_cpus)
        spec.update(cpus=new_cpus, mask=f"{mask:x}")

    def apply(spec, target):
        if native_work:
            next_cpus, next_mask = target
            remaining = (set(range(10))-next_cpus, ((1 << 20)-1)^next_mask)
            update_group(worker, remaining)
            for peer in plan["workers"]:
                peer.update(cpus=worker["cpus"], mask=worker["mask"])
                cmd(["docker", "update", "--cpuset-cpus="+peer["cpus"], hardware.workers[peer["name"]]])
        update_group(spec, target)
        cmd(["docker", "update", "--cpuset-cpus="+spec["cpus"], spec["container"]])
        hardware.verify()

    for name, engine in engines.items():
        stream(name, engine.config.detection_features, engine.requested_interval_seconds)
    with (out / "online.jsonl").open("w", encoding="utf-8") as log:
        def emit(kind, **values):
            row = env["finite_json"](dict(kind=kind, **values))
            log.write(json.dumps(row, allow_nan=False) + "\n")
            log.flush()

        while (now := time.monotonic() - origin) < plan["duration_seconds"]:
            while event and event["at"] <= now:
                if event["kind"] == "qps":
                    hardware.qps(specs[event["target"]], event["value"])
                elif event["kind"] == "reset":
                    pending.clear()
                    ready.clear()
                    for app, spec in specs.items():
                        apply(spec, initial[app])
                        engines[app] = LiasEngine(LiasConfig.from_dict(configs[app]))
                        engine = engines[app]
                        stream(app, engine.config.detection_features, engine.requested_interval_seconds)
                    readiness_after = time.monotonic()-origin+55
                elif native_work:
                    name = event["target"]
                    spec = next(s for s in plan["workers"] if s["name"] == name)
                    hardware.worker(spec, True)
                    native_running[name] = time.monotonic()-origin
                elif event["kind"] == "start":
                    detail = hardware.worker(worker, True)
                    marker = {"cpu": "stress-ng-cpu", "cache": "stress-ng-cache",
                              "memory": "stress-ng-vm"}[worker["kind"]]
                    deadline = time.monotonic()+2
                    pids = []
                    while time.monotonic() < deadline:
                        processes = cmd(["docker", "top", detail["container"], "-eo", "pid,ppid,comm"])
                        matching = [r.split() for r in processes.splitlines()[1:] if r.split()[2] == marker]
                        parents = {parent for _, parent, _ in matching}
                        pids = [int(pid) for pid, _, _ in matching if pid not in parents]
                        if len(pids) == 2:
                            break
                        time.sleep(.05)
                    if len(pids) != 2:
                        raise RuntimeError(f"Expected two pressure worker leaves, found {pids}")
                    for pid in pids:
                        pressure[pid] = Counter(env, hardware, f"pressure_{pid}", pid,
                                                ("cycles", "instructions"), 1., origin)
                else:
                    for pid, counter in pressure.items():
                        for row in counter.frames(time.monotonic() - origin):
                            emit("pressure", pid=pid, frame=row)
                        counter.stop()
                    pressure.clear()
                    hardware.worker(worker, False)
                emit("event", event=event, acknowledged=time.monotonic()-origin)
                event = next(schedule, None)
                now = time.monotonic() - origin
            for name, counter in list(streams.items()):
                engine = engines[name]
                if counter.process.poll() is not None:
                    raise RuntimeError(f"Counter collector exited: {name}")
                for row in counter.frames(now):
                    if name in pending:
                        if pending[name]["resolved"] or not pending[name]["ticket"]["needs_rf"]:
                            continue
                        if row["valid"] and row["full_interval"]:
                            classification, probabilities = forests[name].predict(
                                {key: value["count"] for key, value in row["events"].items()},
                                begin_seconds=row["begin_seconds"], end_seconds=row["end_seconds"],
                                observed_seconds=row["observed_seconds"])
                            pending[name]["resolved"] = engine.resolve(classification)
                            emit("rf", app=name, frame=row, probabilities=probabilities)
                        break
                    observation = engine.observe(row, observer=True)
                    emit("detect", app=name, frame=row, observation=observation)
                    if observation.get("signals", {}).get("ucl_ready"):
                        ready.add(name)
                    ticket = observation["ticket"]
                    if ticket:
                        entry = dict(ticket=ticket, resolved=None)
                        pending[name] = entry
                        if ticket["needs_rf"]:
                            stream(name, engine.config.rf_features, 1.)
                        else:
                            entry["resolved"] = engine.resolve()
                        break
                    if counter.seconds != engine.requested_interval_seconds:
                        stream(name, engine.config.detection_features, engine.requested_interval_seconds)
                        break
            ordered = sorted(pending, key=lambda name: (pending[name]["ticket"]["trigger_observed_seconds"], name))
            for name in ordered:
                request = pending[name]
                engine = engines[name]
                action = request["resolved"]
                if action is None:
                    if now - request["ticket"]["trigger_observed_seconds"] <= 5:
                        break
                    engine.cancel()
                    emit("denied", app=name, reason="no_valid_fresh_rf")
                else:
                    desired = (action["to_cores"], action["to_ways"])
                    target, reason = allocate(share(specs[name]), desired,
                                              [share(s) for n,s in specs.items() if n != name],
                                              (set(range(10))-CPU_CEILINGS[name], ((1<<20)-1)^LLC_CEILINGS[name]))
                    if reason:
                        engine.cancel()
                        emit("denied", app=name, reason=reason, request=action)
                    else:
                        if action["changes_resources"]:
                            apply(specs[name], target)
                        done = engine.complete(Allocation(*desired), time.monotonic()-origin)
                        emit("action", app=name, action=done)
                del pending[name]
                stream(name, engine.config.detection_features, engine.requested_interval_seconds)
            if now >= readiness_after and ready != set(engines):
                raise RuntimeError(f"LC detector readiness failed for {set(engines)-ready}")
            if now-last_report >= 1:
                hardware.verify()
                if native_work:
                    for name in tuple(native_running):
                        state = env["inspect"](hardware.workers[name])["State"]
                        if not state["Running"]:
                            native_results[name] = native_work(hardware, name, state, origin)
                            emit("native_complete", app=name, receipt=native_results[name])
                            del native_running[name]
                for name, spec in specs.items():
                    raw = cmd(["docker", "exec", spec["container"], "cat",
                               spec["root"]+"/latency_of_last_second.txt"])
                    if raw != reports.get(name):
                        reports[name] = raw
                        emit("report", app=name, observed=time.monotonic()-origin, raw=raw)
                last_report = now
                if native_work and not event and not native_running and now >= 122:
                    break
            for pid, counter in pressure.items():
                for row in counter.frames(time.monotonic()-origin):
                    emit("pressure", pid=pid, frame=row)
            time.sleep(.05)
    if event or pressure:
        raise RuntimeError("Incomplete pressure schedule")
    if native_work:
        if set(native_results) != {s["name"] for s in plan["workers"]}:
            raise RuntimeError("A native BE task did not finish within the deadline")
        save(out / "native_tasks.json", native_results)
    save(out / "observer_snapshots.json", {name: e.snapshot() for name,e in engines.items()})


def audited_monitor(env, plan, configs, out, hardware, native_work=None):
    try:
        monitor(env, plan, configs, out, hardware, native_work=native_work)
    except BaseException:
        (out/"monitor_traceback.log").write_text(traceback.format_exc(), encoding="utf-8")
        raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("case")
    parser.add_argument("--technical", action="store_true")
    args = parser.parse_args()
    case = next(row for row in read(JOB/"formal_matrix.json")["cases"] if row["id"] == args.case)
    if case["group"] != "LC":
        raise ValueError("Use the BE runner for staged native tasks")
    env = runner()
    if args.technical:
        apps = [item["application"] for item in case["lcs"]]
        case.update(id="technical_" + case["id"], seed=7191, duration_seconds=145,
                    events=[change(60, a, True, "joint_up") for a in apps]
                    + [dict(at=85, kind="start", target="pressure"),
                       dict(at=115, kind="stop", target="pressure")]
                    + [change(125, a, False, "joint_down") for a in apps])
    plan, configs = prepare(env, case)
    env["monitor"] = lambda *items: audited_monitor(env, *items)
    env["execute"](plan, configs, JOB/"online_runs"/case["id"])


if __name__ == "__main__":
    main()
