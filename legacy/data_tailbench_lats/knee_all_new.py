import sys
import os
import subprocess
import datetime
import logging
import re
import numpy as np
from collections import defaultdict

curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)

# bench_name =["specjbb","masstree","xapian","img-dnn","sphinx","moses"]
# bench_name =["masstree","xapian","img-dnn","sphinx"]
bench_name =["masstree","xapian","img-dnn","sphinx","moses"]
# fail:specjbb
# bench_name =["masstree"]
THREADS = 8

# 配置日志记录
log_file_path = f"/home/yfqiao/exper/data_tailbench_lats/knee_result_{THREADS}_0517_without_taskset.txt"
logging.basicConfig(filename=log_file_path, level=logging.ERROR)

# 获取p95延迟和最大延迟的函数
def get_p95lat_maxlat(name):
    filename = f"/home/yfqiao/exper/data_tailbench_lats/lats/{name}.txt"
    with open(filename, "r") as file:
        text = file.read()
    p95_lat = re.search(r"95th percentile latency (\d+\.\d+)", text)
    max_lat = re.search(r"max latency (\d+\.\d+)", text)
    return float(p95_lat.group(1)), float(max_lat.group(1))

# 运行基准测试并记录结果的函数
def run_benchmark(name, qps):
    for q in qps:
        REQUESTS = q * 5
        WARMUPREQS = q
        now = datetime.datetime.now()
        command = f"cd /home/yfqiao/exper/tailbench-v0.9/{name} && sudo ./run_{name}.sh {q} {REQUESTS} {WARMUPREQS} {THREADS}"
        subprocess.call(command, shell=True)
        
        p95_lat, max_lat = get_p95lat_maxlat(name)
        logging.error(f"{name} {q} {REQUESTS} {WARMUPREQS} {p95_lat} {max_lat}")
        
        use_time = (datetime.datetime.now() - now).seconds
        logging.error(f"use_time {use_time}")

# 各基准测试的QPS配置
qps_config = {
    "xapian": list(range(100, 8000, 100)),
    "masstree": [10, 20, 30, 40, 50, 60, 70, 80, 90] + list(range(100, 5000, 100)) + list(range(5000, 8000, 500)),
    "specjbb": [10, 20, 30, 40, 50, 60, 70, 80, 90] + list(range(100, 5000, 100)) + list(range(5000, 8000, 500)),
    "img-dnn": [10, 20, 30, 40, 50, 60, 70, 80, 90] + list(range(100, 5000, 100)) + list(range(5000, 12001, 200)),
    "sphinx": [0.1 * i for i in range(1, 101)],
    "moses": [10, 20, 30, 40, 50, 60, 70, 80, 90] + list(range(100, 2501, 100)),
}

# 运行所有基准测试
for name in bench_name:
    if name in qps_config:
        run_benchmark(name, qps_config[name])
