"""Three-LC one-seed pilot without synthetic pressure or shared growth slots."""

import argparse
import json
import os
import statistics
import sys
import time
from pathlib import Path

from single_pilot import JOB, PREVIOUS, SEED

APPS = ("xapian", "moses", "img-dnn")
CPU_CEILINGS = {"xapian": {0,1,6}, "moses": {2,3,7}, "img-dnn": {4,5,8}}
LLC_CEILINGS = {"xapian": 0x1f, "moses": 0x7c0, "img-dnn": 0xf800}


def build_runner(fixed=False):
    sys.path.insert(0,str(PREVIOUS))
    from calibrate import runner
    env = runner()
    sys.path.insert(0,str(PREVIOUS))
    source = (PREVIOUS/"online_lc.py").read_text(encoding="utf-8")
    changes = (
        ('initial_cores=2, initial_ways=4)', 'initial_cores=2, initial_ways=4, max_cores=3, max_ways=5)'),
        ('worker = plan["workers"][0]', 'worker = None\n    initial = {name: (cpus(s["cpus"]), int(s["mask"], 16)) for name,s in specs.items()}\n    readiness_after = plan["readiness_deadline_seconds"]'),
        ('                elif native_work:\n',
         '                elif event["kind"] == "reset":\n'
         '                    pending.clear()\n'
         '                    ready.clear()\n'
         '                    for app, spec in specs.items():\n'
         '                        apply(spec, initial[app])\n'
         '                        engines[app] = LiasEngine(LiasConfig.from_dict(configs[app]))\n'
         '                        engine = engines[app]\n'
         '                        stream(app, engine.config.detection_features, engine.requested_interval_seconds)\n'
         '                    readiness_after = time.monotonic()-origin+55\n'
         '                elif native_work:\n'),
        ('(set(), 0) if native_work else share(worker))',
         '(set(range(10))-CPU_CEILINGS[name], ((1<<20)-1)^LLC_CEILINGS[name]))'),
        ('if now >= plan["readiness_deadline_seconds"] and ready != set(engines):',
         'if now >= readiness_after and ready != set(engines):'),
    )
    for before, after in changes:
        if source.count(before)!=1:
            raise RuntimeError(f"Unexpected prior controller source: {before}")
        source = source.replace(before,after)
    if fixed:
        observe = 'observation = engine.observe(row)'
        if source.count(observe) != 1:
            raise RuntimeError("Prior runner does not expose the expected observation call")
        source = source.replace(observe, 'observation = engine.observe(row, observer=True)')
    path = JOB/("three_fixed_runtime.py" if fixed else "three_pilot_runtime.py")
    path.write_text(source,encoding="utf-8")
    values = dict(__name__="three_pilot_runtime", __file__=str(path),
                  CPU_CEILINGS=CPU_CEILINGS, LLC_CEILINGS=LLC_CEILINGS)
    exec(compile(source,str(path),"exec"),values)
    env["monitor"] = lambda *items: values["audited_monitor"](env,*items)
    return env,values


def events_and_windows(template, mode):
    source = {(e.get("role"),e["target"]):e for e in template["events"]}
    events, windows = [], {}
    if mode=="sequential":
        for index, name in enumerate(APPS):
            start = 60+120*index
            events += [dict(source["individual_up",name],at=start),
                       dict(source["individual_down",name],at=start+30)]
            if index < len(APPS)-1:
                events.append(dict(at=start+45,kind="reset",target="all",role="baseline_reset"))
            windows[name+"_up"] = (start+3,start+30)
        return events,windows,365
    for role, anchor in (("joint_up",60),("joint_down",105)):
        events.extend(dict(source[role,name],at=anchor) for name in APPS)
    return events,{"joint_up":(63,105)},145


def summarize(out, thresholds, windows):
    reports = {app:{} for app in APPS}
    actions, events = [], []
    with (out/"online.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if row["kind"]=="report":
                stamp, rate, p99 = row["raw"].strip().splitlines()
                if rate.startswith("RPS:") and int(rate[4:])>0:
                    reports[row["app"]].setdefault(stamp,(row["observed"],int(p99)/1e6))
            elif row["kind"]=="event":
                events.append(row)
            elif row["kind"]=="action" and row["action"]:
                actions.append(row)
    phases = {}
    for phase,(start,end) in windows.items():
        values = {}
        for app in APPS:
            sampled = [p99 for at,p99 in reports[app].values() if start<=at<end]
            if len(sampled)<10:
                raise RuntimeError(f"Insufficient QoS coverage at {phase}, {app}")
            violations = sum(value>thresholds[app] for value in sampled)
            values[app] = dict(reports=len(sampled),violations=violations,
                               violation_pct=100*violations/len(sampled),
                               median_period_p99_ms=statistics.median(sampled))
        phases[phase] = values
    return dict(phases=phases,actions=actions,events=events)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixed", action="store_true",
                        help="observe the same two plans without allowing resource changes")
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--skip-single-wait", action="store_true",
                        help="run an independently scheduled three-LC pair")
    args = parser.parse_args()
    env, online = build_runner(fixed=args.fixed)
    from calibrate import QOS, read, save

    previous = next(r for r in read(PREVIOUS/"formal_matrix.json")["cases"]
                    if r["id"]==f"lc_xapian_moses_img-dnn_cpu_s{args.seed}")
    status = dict(state="waiting_for_single_pilot",active=None,cases={})
    prefix = "three_fixed" if args.fixed else "three"
    suffix = "" if args.seed == SEED else f"_s{args.seed}"
    path = JOB/f"{prefix}{suffix}_status.json"
    save(path,status)
    while not args.skip_single_wait:
        single = read(JOB/f"pilot{suffix}_status.json")
        if single["state"]=="restoration_unverified":
            status.update(state="blocked_by_restoration")
            save(path,status)
            raise RuntimeError("Single LC batch has unverified restoration")
        if single["state"]!="running":
            break
        time.sleep(15)
    status["state"] = "running"
    for mode in ("sequential","simultaneous"):
        events,windows,duration = events_and_windows(previous,mode)
        case = dict(previous, id=f"{prefix}_{mode}_s{args.seed}", workers=[], events=events,
                    duration_seconds=duration)
        name = case["id"]
        status["active"] = name
        save(path,status)
        out = JOB/"runs"/name
        plan,configs = online["prepare"](env,case)
        plan["resource_control"] = "fixed_2_cores_4_ways" if args.fixed else "online"
        if args.fixed:
            for config in configs.values():
                config["resources"].update(max_cores=2, max_ways=4)
        plan["reserved_per_lc"] = {app:dict(cpus=sorted(CPU_CEILINGS[app]),mask=f"{LLC_CEILINGS[app]:x}")
                                   for app in APPS}
        try:
            env["execute"](plan,configs,out)
            result = summarize(out,QOS,windows)
            if args.fixed and result["actions"]:
                raise RuntimeError("Fixed group unexpectedly recorded a resource change")
            save(out/"metrics.json",result)
            status["cases"][name] = dict(state="complete",**result)
        except (OSError, RuntimeError, ValueError) as exc:
            status["cases"][name] = dict(state="failed",error=str(exc))
            recovery = out/"restoration.json"
            if not recovery.exists() or not read(recovery)["ok"]:
                status.update(state="restoration_unverified",active=None)
                save(path,status)
                raise
        save(path,status)
    status.update(state="complete" if all(r["state"]=="complete" for r in status["cases"].values())
                  else "completed_with_failures",active=None)
    save(path,status)


if __name__ == "__main__":
    os.environ.update(OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="1")
    main()
