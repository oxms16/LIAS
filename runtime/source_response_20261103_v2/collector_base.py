"""Fixed-resource, request-count-budgeted Xapian calibration with full run preservation."""
import argparse
import csv
import fcntl
import hashlib
import json
import math
import random
import re
import signal
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

APP = "/home/OSML_Artifact/apps/tailbench-v0.9/xapian"
FILES = ["RPS_NOW", "latency_of_last_second.txt", "lats.bin"]


def command(args, timeout=20):
    return subprocess.run(args, check=True, text=True, capture_output=True, timeout=timeout).stdout


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def app_pids(container):
    lines = command(["docker", "top", container, "-eo", "pid,comm"]).splitlines()[1:]
    return [int(line.split()[0]) for line in lines if "xapian_integrat" in line]


def snapshot(container):
    info = json.loads(command(["docker", "inspect", container]))[0]
    return {"container_id": info["Id"], "image": info["Image"],
            "cpuset": info["HostConfig"]["CpusetCpus"], "memory_limit": info["HostConfig"]["Memory"],
            "cpu_quota": info["HostConfig"]["CpuQuota"], "cpu_period": info["HostConfig"]["CpuPeriod"],
            "online_cpus": Path("/sys/devices/system/cpu/online").read_text().strip()}


def assert_cat(text, protocol):
    for cpu in range(3):
        if not re.search(rf"Core {cpu},[^\n]*=> COS{protocol['expected_cos']}\b", text):
            raise RuntimeError(f"CPU{cpu} is not in expected cache class")
    first_socket = text.split("L3CA COS definitions for Socket 1:")[0]
    if not re.search(rf"L3CA COS{protocol['expected_cos']} => MASK {protocol['expected_llc_mask']}\b", first_socket):
        raise RuntimeError("Unexpected LLC mask")


def verified_perf_signal(pid_file, events_file, signal_name):
    pid = int(pid_file.read_text().strip())
    proc = Path(f"/proc/{pid}")
    if not proc.exists():
        return
    if proc.joinpath("comm").read_text().strip() != "perf" or str(events_file) not in proc.joinpath("cmdline").read_text():
        raise RuntimeError("Refuse to signal a process that does not identify this collector")
    command(["sudo", "-n", "kill", signal_name, str(pid)])


def stop_perf(process, out):
    if process is None or process.poll() is not None:
        return
    for sig in ["-INT", "-TERM", "-KILL"]:
        verified_perf_signal(out / "perf.pid", out / "events.txt", sig)
        try:
            process.wait(timeout=5)
            return
        except subprocess.TimeoutExpired:
            continue
    raise RuntimeError("Collector did not terminate")


def parse_report(payload):
    fields = payload.strip().splitlines()
    if len(fields) != 3 or not fields[1].startswith("RPS:"):
        raise ValueError("Incomplete or unknown periodic report")
    return {"harness_timestamp": fields[0], "completed_since_last_report": int(fields[1][4:]),
            "p99_ns": int(fields[2]), "p99_ms": int(fields[2]) / 1e6}


def case_metrics(out, case, protocol, reports, backup_hash, app_finished, error):
    binary = out / "captured/lats.bin"
    if not binary.exists():
        return {"binary_available": False}
    raw = np.fromfile(binary, dtype=np.uint64)
    expected = case["qps"] * protocol["nominal_measurement_seconds"]
    valid = raw.size > 0 and raw.size % 3 == 0 and sha(binary) != backup_hash
    result = {"binary_available": True, "binary_changed": sha(binary) != backup_hash,
              "three_column_binary": bool(raw.size % 3 == 0), "expected_requests": expected}
    if not valid:
        return result
    values = raw.reshape((-1, 3)) / 1e6
    result["requests"] = len(values)
    result["expected_request_count_matches"] = len(values) == expected
    for i, name in enumerate(["queue", "service", "sojourn"]):
        for percentile in [50, 95, 99]:
            result[f"{name}_p{percentile}_ms"] = float(np.percentile(values[:, i], percentile))
    result["report_count"] = len(reports)
    retained = reports[protocol["drop_first_periodic_reports"]:]
    result["evaluated_report_count"] = len(retained)
    result["minimum_reports_required"] = max(2, math.floor(protocol["nominal_measurement_seconds"] * 0.5))
    result["enough_periodic_reports"] = len(retained) >= result["minimum_reports_required"]
    if retained:
        result["median_periodic_p99_ms"] = float(np.median([r["p99_ms"] for r in retained]))
        result["max_periodic_p99_ms"] = max(r["p99_ms"] for r in retained)
        for target in protocol["reference_qos_targets_ms"]:
            bad = sum(r["p99_ms"] > target for r in retained)
            result[f"violating_reports_{target}ms"] = bad
            result[f"violation_ratio_{target}ms"] = bad / len(retained)
    result["latency_binary_sha256"] = sha(binary)
    return result


def run_case(root, case, protocol, backup, baseline, cat_baseline):
    container = protocol["container"]
    out = root / case["id"]
    out.mkdir(exist_ok=False)
    (out / "captured").mkdir()
    save(out / "case.json", case)
    if app_pids(container) or snapshot(container) != baseline:
        raise RuntimeError("Container is busy or its resource configuration changed")
    cat_now = command(["sudo", "-n", "pqos", "--iface=os", "-s"])
    if cat_now != cat_baseline:
        raise RuntimeError("CAT changed since the predeclared batch started")
    start = time.monotonic()
    started_utc = datetime.now(timezone.utc).isoformat()
    app = perf = None
    pid = None
    error, cleanup_errors, reports = None, [], []
    perf_started = app_exited = None
    rps = str(case["qps"])
    env = {"TBENCH_QPS": rps, "TBENCH_MAXREQS": str(case["qps"] * protocol["nominal_measurement_seconds"]),
           "TBENCH_WARMUPREQS": str(case["qps"] * protocol["nominal_warmup_seconds"]),
           "TBENCH_MINSLEEPNS": "100000", "TBENCH_RANDSEED": str(case["seed"]),
           "TBENCH_TERMS_FILE": protocol["input_root"] + "/terms.in"}
    launch = ["docker", "exec", "--workdir", APP]
    for key, value in env.items():
        launch += ["--env", f"{key}={value}"]
    launch += [container, APP + "/xapian_integrated", "-n", str(protocol["threads"]),
               "-d", protocol["input_root"] + "/wiki", "-r", "1000000000"]
    save(out / "launch.json", {"command": launch, "environment": env})
    last_payload = (backup / "latency_of_last_second.txt").read_text()
    try:
        command(["docker", "exec", container, "sh", "-c", 'printf "%s\\n" "$1" > "$2"', "sh", rps, APP + "/RPS_NOW"])
        with (out / "application.log").open("w") as app_log, (out / "perf_launcher.log").open("w") as perf_log, (out / "reports.jsonl").open("w") as report_log:
            app = subprocess.Popen(launch, stdout=app_log, stderr=subprocess.STDOUT)
            while time.monotonic() - start < 10:
                matches = app_pids(container)
                if len(matches) == 1:
                    pid = matches[0]
                    break
                if app.poll() is not None:
                    raise RuntimeError("Application exited during startup")
                time.sleep(0.2)
            if pid is None:
                raise RuntimeError("No unique Xapian PID found")
            save(out / "running.json", {"application_pid": pid, "started_utc": started_utc})
            perf_started = time.monotonic()
            perf = subprocess.Popen(["sudo", "-n", "sh", "-c", 'printf "%s\\n" "$$" > "$1"; shift; exec "$@"',
                                     "sh", str(out / "perf.pid"), "perf", "stat", "-I", "1000", "-e", ",".join(protocol["events"]),
                                     "-p", str(pid), "-o", str(out / "events.txt")], stdout=perf_log, stderr=subprocess.STDOUT)
            while app.poll() is None:
                if time.monotonic() - start > protocol["application_deadline_seconds"]:
                    raise TimeoutError("Application exceeded predeclared deadline")
                if perf.poll() is not None and pid in app_pids(container):
                    raise RuntimeError("Collector stopped while application remained active")
                payload = command(["docker", "exec", container, "cat", APP + "/latency_of_last_second.txt"])
                if payload != last_payload:
                    entry = {"observed_seconds_since_launch": time.monotonic() - start, "payload": payload}
                    try:
                        entry.update(parse_report(payload))
                        reports.append(entry)
                    except ValueError as exc:
                        entry["parse_error"] = str(exc)
                    report_log.write(json.dumps(entry) + "\n")
                    report_log.flush()
                    last_payload = payload
                time.sleep(protocol["poll_seconds"])
            app_exited = time.monotonic()
            stop_perf(perf, out)
            if app.returncode != 0:
                raise RuntimeError(f"Application exit status {app.returncode}")
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    finally:
        # Each cleanup phase is independent, so collector errors cannot skip restoration.
        try:
            if pid is not None and pid in app_pids(container):
                command(["sudo", "-n", "kill", "-TERM", str(pid)])
                try:
                    app.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    if pid in app_pids(container):
                        command(["sudo", "-n", "kill", "-KILL", str(pid)])
                    app.wait(timeout=5)
        except Exception as exc:
            cleanup_errors.append(f"application stop: {exc}")
        try:
            stop_perf(perf, out)
        except Exception as exc:
            cleanup_errors.append(f"collector stop: {exc}")
        for name in FILES:
            try:
                command(["docker", "cp", f"{container}:{APP}/{name}", str(out / "captured" / name)])
            except Exception as exc:
                cleanup_errors.append(f"capture {name}: {exc}")
        for name in FILES:
            try:
                command(["docker", "cp", str(backup / name), f"{container}:{APP}/{name}"])
            except Exception as exc:
                cleanup_errors.append(f"restore {name}: {exc}")
    checks = {}
    for name in FILES:
        actual = command(["docker", "exec", container, "sha256sum", APP + "/" + name]).split()[0]
        checks[f"restored_{name}"] = actual == sha(backup / name)
    checks["container_configuration_unchanged"] = snapshot(container) == baseline
    checks["cat_configuration_unchanged"] = command(["sudo", "-n", "pqos", "--iface=os", "-s"]) == cat_baseline
    checks["no_application_remains"] = not app_pids(container)
    checks["cleanup_succeeded"] = not cleanup_errors
    restore_ok = all(checks.values())
    metrics = case_metrics(out, case, protocol, reports, sha(backup / "lats.bin"), app_exited, error)
    counter_lines, boundary_lines = [], []
    active_span = app_exited - perf_started if app_exited and perf_started else 0
    events_file = out / "events.txt"
    if events_file.exists():
        for line in events_file.read_text().splitlines():
            parts = line.split()
            if not parts or parts[0].startswith("#"):
                continue
            try:
                seconds = float(parts[0])
            except ValueError:
                continue
            (counter_lines if seconds <= active_span - 0.5 else boundary_lines).append(line)
    text = "\n".join(counter_lines)
    checks["valid_active_counter_observations"] = len(counter_lines) >= 8 and "<not" not in text and all(event in text for event in protocol["events"])
    checks["perf_exit_accepted"] = perf is not None and perf.returncode in {0, 130, -signal.SIGINT}
    checks["expected_request_count_matches"] = metrics.get("expected_request_count_matches", False)
    checks["enough_periodic_reports"] = metrics.get("enough_periodic_reports", False)
    result = {"case": case, "status": "passed" if error is None and all(checks.values()) else "technical_failure",
              "error": error, "cleanup_errors": cleanup_errors, "restoration_ok": restore_ok,
              "checks": checks, "started_utc": started_utc, "elapsed_seconds": time.monotonic() - start,
              "application_active_seconds_from_perf_start": active_span, "metrics": metrics,
              "counter_lines_active": len(counter_lines), "counter_lines_boundary": len(boundary_lines)}
    save(out / "summary.json", result)
    print(json.dumps({"case": case["id"], "status": result["status"], "qps": case["qps"], "block": case["block"],
                      "p99_ms": metrics.get("sojourn_p99_ms"), "violation10": metrics.get("violation_ratio_10ms"),
                      "restoration_ok": restore_ok}), flush=True)
    if not restore_ok:
        raise RuntimeError("Batch stopped because restoration checks failed")
    return result


def run(protocol_path, out, preflight):
    protocol = json.loads(protocol_path.read_text())
    if preflight:
        protocol.update({"version": protocol["version"] + "-preflight", "qps_points": [60], "repeats": 1,
                         "nominal_warmup_seconds": 2, "nominal_measurement_seconds": 8})
    out.mkdir(parents=True, exist_ok=False)
    lock_file = out.parent / "xapian_calibration.lock"
    with lock_file.open("w") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        baseline = snapshot(protocol["container"])
        if baseline["cpuset"] != protocol["expected_cpuset"] or app_pids(protocol["container"]):
            raise RuntimeError("Unexpected CPU allocation or busy application")
        cat_baseline = command(["sudo", "-n", "pqos", "--iface=os", "-s"])
        assert_cat(cat_baseline, protocol)
        (out / "cat_before.txt").write_text(cat_baseline)
        backup = out / "original_app_files"
        backup.mkdir()
        for name in FILES:
            command(["docker", "cp", f"{protocol['container']}:{APP}/{name}", str(backup / name)])
        generator, cases = random.Random(protocol["order_seed"]), []
        for block in range(protocol["repeats"]):
            order = list(protocol["qps_points"])
            generator.shuffle(order)
            cases.extend({"id": f"b{block}_p{position}_qps{qps}", "block": block, "position": position,
                          "qps": qps, "seed": protocol["request_seed_base"] + block} for position, qps in enumerate(order))
        protocol["cases"] = cases
        save(out / "protocol.json", protocol)
        save(out / "manifest.json", {"source_protocol_sha256": sha(protocol_path), "script_sha256": sha(__file__),
                                    "baseline": baseline, "original_file_sha256": {name: sha(backup / name) for name in FILES}})
        results = []
        for case in cases:
            results.append(run_case(out, case, protocol, backup, baseline, cat_baseline))
            save(out / "batch_progress.json", {"completed": len(results), "planned": len(cases), "cases": [r["case"]["id"] for r in results]})
        save(out / "batch_summary.json", {"completed": len(results), "planned": len(cases),
                                          "passed": sum(r["status"] == "passed" for r in results),
                                          "technical_failures": sum(r["status"] != "passed" for r in results),
                                          "all_restorations_ok": all(r["restoration_ok"] for r in results),
                                          "finished_utc": datetime.now(timezone.utc).isoformat()})
        print(json.dumps({"batch": "complete", "out": str(out), "runs": len(results)}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--protocol", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--preflight", action="store_true")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    if not args.execute:
        parser.error("--execute is required")
    run(args.protocol, args.out, args.preflight)
