import sys
import os
import subprocess
import datetime
import logging
import re
import numpy as np

def get_p95lat_maxlat(name):
    filename = f"/home/yfqiao/exper/data_tailbench_lats/lats/{name}.txt"
    with open(filename, "r") as file:
        text = file.read()
    p95_lat = re.search(r"95th percentile latency (\d+\.\d+)", text)
    max_lat = re.search(r"max latency (\d+\.\d+)", text)
    return p95_lat, max_lat

if len(sys.argv) != 3:
    print("Usage: sudo /usr/bin/python3 knee_all.py THREADS now_time")
    sys.exit(1)

THREADS = int(sys.argv[1])
now_time = sys.argv[2]

taskset_cpus = ','.join(map(str, range(THREADS)))

logging.basicConfig(filename=f"/home/yfqiao/exper/data_qps_lat/{now_time}/knee_result_{THREADS}.txt", level=logging.ERROR)

bench_name = ["masstree", "xapian", "img-dnn", "sphinx", "moses"]
# bench_name = ["sphinx", "moses"]

for name in bench_name:
    if name == "xapian":
        QPS = [i for i in range(100, 8000, 100)]
        for i in range(len(QPS)):
            WARMUPREQS = QPS[i] * 1
            REQUESTS = QPS[i] * 5
            now = datetime.datetime.now()
            # subprocess.call(f"cd /home/yfqiao/exper/tailbench-v0.9/{name} && sudo taskset -c {taskset_cpus} ./run_{name}.sh {QPS[i]} {REQUESTS} {WARMUPREQS} {THREADS}", shell=True)
            subprocess.call(f"cd /home/yfqiao/exper/tailbench-v0.9/{name} && sudo taskset -c {taskset_cpus} ./run_{name}.sh {QPS[i]} {REQUESTS} {WARMUPREQS} 4", shell=True)
            p95_lat, max_lat = get_p95lat_maxlat(name)
            logging.error(f"{name} {QPS[i]} {REQUESTS} {WARMUPREQS} {float(p95_lat.group(1))} {float(max_lat.group(1))}")
            use_time = (datetime.datetime.now() - now).seconds
            logging.error(f"use_time {use_time}")

    elif name == "masstree" or name == "specjbb":
        QPS = [10, 20, 30, 40, 50, 60, 70, 80, 90] + [i for i in range(100, 5000, 100)] + [j for j in range(5000, 8000, 500)]
        for i in range(len(QPS)):
            WARMUPREQS = QPS[i] * 1
            REQUESTS = QPS[i] * 5
            now = datetime.datetime.now()
            # subprocess.call(f"cd /home/yfqiao/exper/tailbench-v0.9/{name} && sudo taskset -c {taskset_cpus} ./run_{name}.sh {QPS[i]} {REQUESTS} {WARMUPREQS} {THREADS}", shell=True)
            subprocess.call(f"cd /home/yfqiao/exper/tailbench-v0.9/{name} && sudo taskset -c {taskset_cpus} ./run_{name}.sh {QPS[i]} {REQUESTS} {WARMUPREQS} 4", shell=True)
            p95_lat, max_lat = get_p95lat_maxlat(name)
            logging.error(f"{name} {QPS[i]} {REQUESTS} {WARMUPREQS} {float(p95_lat.group(1))} {float(max_lat.group(1))}")
            use_time = (datetime.datetime.now() - now).seconds
            logging.error(f"use_time {use_time}")

    elif name == "img-dnn":
        QPS = [10, 20, 30, 40, 50, 60, 70, 80, 90] + [i for i in range(100, 5000, 100)] + [j for j in range(5000, 12001, 200)]
        for i in range(len(QPS)):
            WARMUPREQS = QPS[i] * 1
            REQUESTS = QPS[i] * 5
            now = datetime.datetime.now()
            # subprocess.call(f"cd /home/yfqiao/exper/tailbench-v0.9/{name} && sudo taskset -c {taskset_cpus} ./run_{name}.sh {QPS[i]} {REQUESTS} {WARMUPREQS} {THREADS}", shell=True)
            subprocess.call(f"cd /home/yfqiao/exper/tailbench-v0.9/{name} && sudo taskset -c {taskset_cpus} ./run_{name}.sh {QPS[i]} {REQUESTS} {WARMUPREQS} 4", shell=True)
            p95_lat, max_lat = get_p95lat_maxlat(name)
            logging.error(f"{name} {QPS[i]} {REQUESTS} {WARMUPREQS} {float(p95_lat.group(1))} {float(max_lat.group(1))}")
            use_time = (datetime.datetime.now() - now).seconds
            logging.error(f"use_time {use_time}")

    elif name == "sphinx":
        QPS = np.arange(0.1, 15.0, 0.1)
        QPS = np.round(QPS, 1)
        for i in range(len(QPS)):
            WARMUPREQS = max(QPS[i]//2,1)
            REQUESTS = QPS[i] * 10
            now = datetime.datetime.now()
            # subprocess.call(f"cd /home/yfqiao/exper/tailbench-v0.9/{name} && sudo taskset -c {taskset_cpus} ./run_{name}.sh {QPS[i]} {REQUESTS} {WARMUPREQS} {THREADS}", shell=True)
            subprocess.call(f"cd /home/yfqiao/exper/tailbench-v0.9/{name} && sudo taskset -c {taskset_cpus} ./run_{name}.sh {QPS[i]} {REQUESTS} {WARMUPREQS} 4", shell=True)
            p95_lat, max_lat = get_p95lat_maxlat(name)
            logging.error(f"{name} {QPS[i]} {REQUESTS} {WARMUPREQS} {float(p95_lat.group(1))} {float(max_lat.group(1))}")
            use_time = (datetime.datetime.now() - now).seconds
            logging.error(f"use_time {use_time}")

    elif name == "moses":
        QPS = [i for i in range(10, 600, 10)]
        for i in range(len(QPS)):
            WARMUPREQS = QPS[i] * 1
            REQUESTS = QPS[i] * 5
            now = datetime.datetime.now()
            # subprocess.call(f"cd /home/yfqiao/exper/tailbench-v0.9/{name} && sudo taskset -c {taskset_cpus} ./run_{name}.sh {QPS[i]} {REQUESTS} {WARMUPREQS} {THREADS}", shell=True)
            subprocess.call(f"cd /home/yfqiao/exper/tailbench-v0.9/{name} && sudo taskset -c {taskset_cpus} ./run_{name}.sh {QPS[i]} {REQUESTS} {WARMUPREQS} 4", shell=True)
            p95_lat, max_lat = get_p95lat_maxlat(name)
            logging.error(f"{name} {QPS[i]} {REQUESTS} {WARMUPREQS} {float(p95_lat.group(1))} {float(max_lat.group(1))}")
            use_time = (datetime.datetime.now() - now).seconds
            logging.error(f"use_time {use_time}")
