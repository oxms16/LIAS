import os
import subprocess
import concurrent.futures
import datetime
import signal
import itertools

perf_process = None

def clear_cache():
    # 清除页面缓存、目录条目和inode
    os.system('sync; echo 3 | sudo tee /proc/sys/vm/drop_caches')
    # 清除交换空间
    os.system('sudo swapoff -a && sudo swapon -a')

def run_perf_stat(events_list, output_file):
    global perf_process
    events_str = ','.join(events_list)
    command = f"sudo perf stat -I 50 -e {events_str} -a -o {output_file} sleep 900"
    perf_process = subprocess.Popen(command, shell=True, preexec_fn=os.setsid)

def kill_perf():
    global perf_process
    if perf_process is not None:
        try:
            os.killpg(os.getpgid(perf_process.pid), signal.SIGTERM)
            perf_process = None
            print("Perf process killed successfully.")
        except Exception as e:
            print("Error occurred while killing perf process:", e)
    else:
        print("Perf process is not running.")

def run_be_app(be_container_name, output_file):
    for i in range(10):
        if(be_container_name == 'SC'):
            # 4-19 1m32s
            subprocess.call(f"docker exec {be_container_name} /bin/bash -c 'cd /PARSEC/parsec-3.0 && source env.sh && parsecmgmt -a run -p streamcluster -i native -n 20' >> {output_file} 2>&1", shell=True)
        elif(be_container_name == 'FA'):
            # 4-19 38s
            subprocess.call(f"docker exec {be_container_name} /bin/bash -c 'cd /PARSEC/parsec-3.0 && source env.sh && parsecmgmt -a run -p fluidanimate -i native -n 16' >> {output_file} 2>&1", shell=True)
        elif(be_container_name == 'FM'):
            # 4-19 35s
            subprocess.call(f"docker exec {be_container_name} /bin/bash -c 'cd /PARSEC/parsec-3.0 && source env.sh && parsecmgmt -a run -p freqmine -i native -n 20' >> {output_file} 2>&1", shell=True)
        else:
            print(f"ERROR: no this docker container: {be_container_name}")

def run_experiment(events_list, be_app, output_file_prefix):
    time_foldername = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    os.makedirs(f"/data/yfqiao/exper/perf_metrics/data_parsec_perf/{time_foldername}")

    # clear_cache()
    be_output_file = f"/data/yfqiao/exper/perf_metrics/data_parsec_perf/{time_foldername}/{be_app}_output.txt"
    perf_output_file = f"/data/yfqiao/exper/perf_metrics/data_parsec_perf/{time_foldername}/{output_file_prefix}.txt"
    with concurrent.futures.ThreadPoolExecutor() as executor:
        perf_future = executor.submit(run_perf_stat, events_list, perf_output_file)
        be_future = executor.submit(run_be_app, be_app, be_output_file)
        concurrent.futures.wait([be_future])
        kill_perf()

event_path = "/home/yfqiao/exper/perf_metrics/events"
event_files = os.listdir(event_path)
event_files.remove("sample")

events_dict = {}

for file_name in event_files:
    file_path = os.path.join(event_path, file_name)
    with open(file_path, 'r') as file:
        events = [line.strip() for line in file if line.strip()]
        category_name = os.path.splitext(file_name)[0]
        events_dict[category_name] = events

all_categories = events_dict.keys()

most_used_categories = [
    "hardware_events", "hardware_cache_events", "memory_events",
    "pipeline_events", "software_events", "kernel_pmu_events"
]
# specific: tracepoint_events

# other_categories = [category for category in all_categories if category not in most_used_categories]

be_apps = ["SC", "FA", "FM"]

for be_app in be_apps:
    subprocess.call(f"docker update --cpuset-cpus='0-19' {be_app} && docker start {be_app}", shell=True) 

    # 单个类别
    for category in most_used_categories:
        events_list = events_dict[category]
        output_file_prefix = f"{category}_events"
        run_experiment(events_list, be_app, output_file_prefix)

    for comb in itertools.combinations(most_used_categories, 2):
        events_list = events_dict[comb[0]] + events_dict[comb[1]]
        output_file_prefix = f"{comb[0]}_{comb[1]}_events"
        run_experiment(events_list, be_app, output_file_prefix)

    for comb in itertools.combinations(most_used_categories, 3):
        events_list = events_dict[comb[0]] + events_dict[comb[1]] + events_dict[comb[2]]
        output_file_prefix = f"{comb[0]}_{comb[1]}_{comb[2]}_events"
        run_experiment(events_list, be_app, output_file_prefix)

    for comb in itertools.combinations(most_used_categories, 4):
        events_list = events_dict[comb[0]] + events_dict[comb[1]] + events_dict[comb[2]] + events_dict[comb[3]] 
        output_file_prefix = f"{comb[0]}_{comb[1]}_{comb[2]}_{comb[3]}_events"
        run_experiment(events_list, be_app, output_file_prefix)

    for comb in itertools.combinations(most_used_categories, 5):
        events_list = events_dict[comb[0]] + events_dict[comb[1]] + events_dict[comb[2]] + events_dict[comb[3]] + events_dict[comb[4]]
        output_file_prefix = f"{comb[0]}_{comb[1]}_{comb[2]}_{comb[3]}_{comb[4]}_events"
        run_experiment(events_list, be_app, output_file_prefix)

    # 所有类别组合
    all_events_list = []
    for category in most_used_categories:
        all_events_list += events_dict[category]
    output_file_prefix = "all_most_used_categories_events"
    run_experiment(all_events_list, be_app, output_file_prefix)

    # subprocess.call(f"docker stop {be_app}", shell=True) 
