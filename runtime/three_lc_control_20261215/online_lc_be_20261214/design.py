"""Freeze workload timelines and resource-budget inputs for the online runs."""

from copy import deepcopy
from pathlib import Path

from calibrate import INITIAL, JOB, QOS, read, save

SEEDS = (7051, 7053, 7055)
RATES = {"xapian": (600, 1800), "moses": (100, 400), "img-dnn": (600, 1800)}
PRESSURE = {"name": "pressure", "cpus": "8-9", "mask": "f0000", "mems": "0"}


def change(at, name, high, role):
    return dict(at=at, target=name, kind="qps", value=RATES[name][high], role=role)


def lc_plan(apps, seed, pressure):
    timeline = []
    for index, name in enumerate(RATES):
        if name in apps:
            at = 60 + 90 * index
            timeline += [change(at, name, True, "individual_up"),
                         change(at + 30, name, False, "individual_down")]
    for role, at, high in (("joint_up", 330, True), ("joint_down", 425, False)):
        timeline.extend(change(at, name, high, role) for name in apps)
    timeline.extend(dict(at=at, kind=kind, target="pressure", role=f"external_{kind}")
                    for at, kind in ((365, "start"), (405, "stop")))
    return dict(id=f"lc_{'_'.join(apps)}_{pressure}_s{seed}", group="LC", seed=seed,
                duration_seconds=470, warmup_seconds=25,
                socket=dict(cores=10, ways=20),
                lcs=[dict(application=name, initial_cpus=INITIAL[name][0],
                          initial_mask=INITIAL[name][1], offered_qps=RATES[name][0],
                          qos_ms=QOS[name], calibration=f"lc_{name}") for name in apps],
                workers=[dict(PRESSURE, kind=pressure)], events=sorted(timeline, key=lambda e:e["at"]),
                windows={"post_individual_rise_seconds": 25, "joint_up": [333, 365],
                         "joint_up_plus_external": [368, 405]})


def be_plan(seed):
    return dict(
        id=f"be_fm_then_sc_s{seed}", group="BE", seed=seed,
        duration_seconds=540, warmup_seconds=25, socket=dict(cores=10, ways=20),
        lcs=[dict(application="xapian", initial_cpus="0-1", initial_mask="3f",
                  offered_qps=600, qos_ms=20, calibration="be_xapian")],
        workers=[dict(name="FM", work_units=250000, unit="transactions/s"),
                 dict(name="SC", work_units=1000000, unit="points/s")],
        be_uses_remaining_socket_resources=True,
        events=[dict(at=60, kind="start", target="FM"), dict(at=80, kind="start", target="SC"),
                change(100, "xapian", True, "be_rps_up")],
        windows={"single_be": [63, 80], "double_be": [83, 100],
                 "double_be_plus_rps": [103, 120]},
    )


def matrix():
    combinations = [(name,) for name in RATES] + [("xapian", "moses"), tuple(RATES)]
    cases = [lc_plan(apps, seed, pressure) for seed in SEEDS for apps in combinations
             for pressure in ("cpu", "cache", "memory")]
    cases += [be_plan(seed) for seed in SEEDS]
    return cases


if __name__ == "__main__":
    cases = matrix()
    assert len(cases) == len({p["id"] for p in cases}) == 48
    save(JOB / "formal_matrix.json", dict(seeds=SEEDS, cases=cases))
    print(f"{len(cases)} frozen workload plans")
