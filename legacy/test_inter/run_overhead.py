import logging
import re
import numpy as np
import time
import concurrent.futures
import signal
import itertools
import subprocess
import torch
import datetime
import torch.nn as nn
import time
import concurrent.futures
import threading
import pandas as pd
import torch
import torch.nn as nn
import torch.optim as optim
import numpy as np
from sklearn.preprocessing import StandardScaler
from torch.utils.data import DataLoader, TensorDataset
# from lstmmodel import LSTMModel
from collections import defaultdict
import sys
import os
import numpy as np
from scipy import stats
import random

# 记录平稳时期每一个候选counter的值列表
mean_value_dic = {}
entropy_now = None
entropy_list = []
p_entropy = None
alpha = 0.3
y_preds = []
count = 0 # reduce LC resource interval

latency_list = []
core_list = []
llc_list = []
be_app = 'cpu_temp'

class Lat(object):
    def __init__(self, fileName):
        f = open(fileName, 'rb')
        a = np.fromfile(f, dtype=np.uint64)
        # self.reqTimes = a.reshape((a.shape[0]/3, 3))
        self.reqTimes = a.reshape((a.shape[0] // 3, 3))
        f.close()

    def parseQueueTimes(self):
        return self.reqTimes[:, 0]

    def parseSvcTimes(self):
        return self.reqTimes[:, 1]

    def parseSojournTimes(self):
        return self.reqTimes[:, 2]


def getLatPct(latsFile,file_path):
    assert os.path.exists(latsFile)

    latsObj = Lat(latsFile)

    qTimes = [l/1e6 for l in latsObj.parseQueueTimes()]
    svcTimes = [l/1e6 for l in latsObj.parseSvcTimes()]
    sjrnTimes = [l/1e6 for l in latsObj.parseSojournTimes()]
    
    f = open(f'{file_path}','w')

    f.write('%12s | %12s | %12s\n\n' \
            % ('QueueTimes', 'ServiceTimes', 'SojournTimes'))

    for (q, svc, sjrn) in zip(qTimes, svcTimes, sjrnTimes):
        f.write("%12s | %12s | %12s\n" \
                % ('%.3f' % q, '%.3f' % svc, '%.3f' % sjrn))
    f.close()
    # p95 = stats.scoreatpercentile(sjrnTimes, 95)
    # maxLat = max(sjrnTimes)
    # print "95th percentile latency %.3f ms | max latency %.3f ms" \
    #         % (p95, maxLat)
    # print("95th percentile latency {:.3f} ms | max latency {:.3f} ms".format(p95, maxLat))

        

def clear_cache():
    # 清除页面缓存、目录条目和inode
    os.system('sync; echo 3 | sudo tee /proc/sys/vm/drop_caches')
    # 清除交换空间
    os.system('sudo swapoff -a && sudo swapon -a')

def clear_page_cache():
    os.system('sync; echo 1 | sudo tee /proc/sys/vm/drop_caches')


def run_pcm(pcm_interval, pcm_csv_path):
    # start_event.wait()
    # 运行 pcm
    pcm_command = f"sudo modprobe msr && sudo /data/lizz_lab/lizz/hjc/coloactedOF/pcm/pcm/build/bin/pcm {pcm_interval} -csv='{pcm_csv_path}'"
    # sudo /data/lizz_lab/lizz/hjc/coloactedOF/pcm/pcm/build/bin/pcm 1 -csv=test.csv -i=10
    print(pcm_command)
    result = subprocess.Popen(pcm_command, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    # res, error = result.communicate()
    # print(res)
    # print(error)
    # return pcm_process
    return result.pid


def kill_pcm_pid():
    try:
        # 使用 `ps -ef | grep pcm` 命令查找所有与 pcm 相关的进程
        result = subprocess.run("ps -ef | grep pcm | grep -v grep", shell=True, stdout=subprocess.PIPE, text=True)
        
        # 提取出所有相关进程的 PID
        pids = [line.split()[1] for line in result.stdout.splitlines()]
        
        if not pids:
            print("No PCM process found.")
            return
        
        # 打印找到的 PID 并逐一杀死这些进程
        for pid in pids:
            print(f"Killing PCM process with PID: {pid}")
            subprocess.run(f"sudo kill -9 {pid}", shell=True)
        
        print("All PCM processes killed successfully.")
    
    except Exception as e:
        print("Error occurred while killing PCM processes:", e)

    
# tracepoint_failed_events = ['block:block_sleeprq', 'bpf:bpf_map_create', 'bpf:bpf_map_delete_elem', 'bpf:bpf_map_lookup_elem', 'bpf:bpf_map_next_key', 'bpf:bpf_map_update_elem', 'bpf:bpf_obj_get_map', 'bpf:bpf_obj_get_prog', 'bpf:bpf_obj_pin_map', 'bpf:bpf_obj_pin_prog', 'bpf:bpf_prog_get_type', 'bpf:bpf_prog_load', 'bpf:bpf_prog_put_rcu', 'btrfs:btrfs_qgroup_free_delayed_ref', 'cma:cma_alloc', 'cma:cma_release', 'ext4:ext4_direct_IO_enter', 'ext4:ext4_direct_IO_exit', 'ext4:ext4_es_find_delayed_extent_range_enter', 'ext4:ext4_es_find_delayed_extent_range_exit', 'ext4:ext4_ext_in_cache', 'ext4:ext4_ext_put_in_cache', 'ext4:ext4_find_delalloc_range', 'ext4:ext4_get_reserved_cluster_alloc', 'fib:fib_table_lookup_nh', 'fib:fib_validate_source', 'fs:do_sys_open', 'fs:open_exec', 'hyperv:hyperv_mmu_flush_tlb_others', 'kvm:kvm_age_page', 'kvm:kvm_enter_smm', 'kvm:kvm_ple_window', 'kvmmmu:kvm_mmu_invalidate_zap_all_pages', 'migrate:mm_numa_migrate_ratelimit', 'mpx:bounds_exception_mpx', 'mpx:mpx_bounds_register_exception', 'mpx:mpx_new_bounds_table', 'mpx:mpx_unmap_search', 'mpx:mpx_unmap_zap', 'power:pm_qos_update_request_timeout', 'syscalls:sys_enter_lookup_dcookie', 'syscalls:sys_enter_sysctl', 'syscalls:sys_exit_lookup_dcookie', 'syscalls:sys_exit_sysctl', 'tcp:tcp_set_state', 'vmscan:mm_vmscan_inactive_list_is_low', 'x86_fpu:x86_fpu_activate_state', 'xen:xen_mmu_flush_tlb_others', 'xen:xen_mmu_set_pte_at']

def extract_events_dict(perf_output, events_num):
    event_dict = {}
    # 读取文件的最后 events_num 行
    with open(perf_output, 'r') as f:
        # 先读取所有行
        lines = f.readlines()
        # 取最后 events_num 行
        lines = lines[-events_num:]

    for line in lines:
        parts = line.strip().split()
        
        if parts[0] == '#':
            continue 

        count = parts[1].replace(',', '') 
        
        if count == '<not':
            count = 0
            event_name = parts[3]
            if event_name == 'Bytes':
                event_name = parts[4]
        else:
            event_name = parts[2]
            if event_name in ['MiB', 'msec', 'Bytes']:
                event_name = parts[3]

        if event_name not in event_dict:
            event_dict[event_name] = round(float(count))
    return event_dict

def calculate_entropy(perf_output, selected_events, sorted_last, events_num, is_update=False):
    print("-------------------------------------------------")
    global mean_value_dic
    global entropy_now
    global entropy_list
    global p_entropy
    global alpha
    global y_preds
    global count
    start_time = time.time()
    event_dict = extract_events_dict(perf_output, events_num)
    # print(event_dict)
    if is_update:
        print("Update real-time counters")
        # 记录跟踪的counters
        for event in event_dict.keys():
            mean_value_dic[event].append(event_dict[event])
        
    # 若为空
    if all(len(value) == 0 for value in mean_value_dic.values()):
        print("empty")
        entropy_now = 0
    # 若不为空
    else:
        print("Calculate entropy")
        print(f"Logged counter num:{len(mean_value_dic[random.choice(list(mean_value_dic.keys()))])}")
        # 计算entropy
        ma_values = []
        for event, _ in sorted_last:
            mean_value = np.mean(mean_value_dic[event])
            if mean_value == 0:
                continue
            ma_value = abs (( event_dict[event] - mean_value ) / mean_value)
            ma_values.append(ma_value)
        entropy = np.mean(ma_values)

        if p_entropy is None:
            entropy_now = entropy
        else:
            entropy_now = alpha * entropy + (1 - alpha) * p_entropy 
    # entropy_now = round(entropy_now, 2)
    p_entropy = entropy_now
    entropy_list.append(entropy_now)
    print(f"entropy_now:{round(entropy_now, 2)}")

    end_time = time.time()
    elapsed_time = end_time - start_time
    print(f"Use time: {elapsed_time:.4f} s")
    print("-------------------------------------------------")


def monitor_file(filepath, logpath, perf_op_path, f_name, pid, monitor_events_str, co_flag, selected_events, sorted_last, events_num):
    # 获取文件的初始修改时间
    last_mod_time = os.path.getmtime(filepath)
    
    no_change_count = 0  # 初始化无变化计数器
    Modif_count = 0
    exit_mechanism_enabled = False  # 开始时禁用退出机制

    with open(filepath, 'r') as f:
        # 读取文件的初始内容，并移动到文件末尾
        f.seek(0, os.SEEK_END)

        while True:
            # 获取当前的修改时间
            current_mod_time = os.path.getmtime(filepath)
            if current_mod_time != last_mod_time:
                
                # 首次检测到latency报告时，启动perf
                if Modif_count == 0 and co_flag == True:
                    subprocess.Popen(f"sudo perf stat -I 1000 -e {monitor_events_str} -p {pid} -o {perf_op_path}/{f_name} sleep 50", shell=True)
                    print("start perf")
                elif Modif_count != 0 and co_flag == True:
                    # 在后台线程运行 calculate_entropy
                    entropy_thread = threading.Thread(target=calculate_entropy, args=(f"{perf_op_path}/{f_name}", selected_events, sorted_last, events_num,True))
                    entropy_thread.start()

                Modif_count += 1
                print(f"Modification detected ({Modif_count}): {current_mod_time}")
                last_mod_time = current_mod_time
                no_change_count = 0  # 重置无变化计数器

                # 启用退出机制，因为文件已经发生变化
                exit_mechanism_enabled = True

                # 读取新增加的内容
                with open(filepath, 'r') as new_f:
                    lines = new_f.readlines()

                # 记录变化
                with open(logpath, 'a') as log_f:
                    log_f.write(f"=== {time.ctime()} ===\n")
                    log_f.writelines(lines[-10:])  # 记录最后10行
                    log_f.write("\n")
            else:
                if exit_mechanism_enabled:
                    no_change_count += 1  # 增加无变化计数器
                    if no_change_count >= 4:  # 如果连续4次无变化，退出函数
                        print("No changes detected for 2 seconds. Exiting.")
                        break

            # 每0.5秒检查一次文件变化
            time.sleep(0.5)

def reset_COS():
    command = "sudo pqos --iface=os -R"
    result = subprocess.Popen(command, shell= True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    res, error = result.communicate()
    res = res.decode('utf-8').split("\n")
    return res, error


global LC_APP_CONTAINER
LC_APP_CONTAINER = {
    'xapian':'86723d49afaced4f77a49990c54d3853a7cd5ef0cd157f91ced922fcbf3e5a00',
    'specjbb':'24b2ea047fa0773080a9ef2eb51210a97943d0fbbb0d12461c3225ff826b8bd8',
    'img-dnn':'594550f9d3fae0e3969da2062eabf024a74eecca5fd999f0f5eb5d2ccc31ffb3',
    'login':'20bcef790a368354bd43261f8e4d0c57779fb3abe4bc4e6e136cd84d808f80ea', 
    'moses':'d5fe400b08e6174b3b71fd656a9da25ded718397c17a3ccc425677786e13dad4',
    'masstree':'d157ff0fdec8f3966db5a98feef445deb181a0de00defd6b01eca8046e2ed2f7',
    'sphinx': 'a84375476e1176502d98e3e26b370d94ae41be964bc26a4438b739649f55307f'
}


def change_tailbench_qps(lc_container_name, new_qps):
    global LC_APP_CONTAINER
    cmd = f"echo {new_qps} | sudo tee /data/docker/volumes/{LC_APP_CONTAINER[lc_container_name]}/_data/tailbench-v0.9/{lc_container_name}/RPS_NOW > /dev/null"
    result = subprocess.Popen(cmd, shell= True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    res, error = result.communicate()
    return res, error  

def get_filtered_pid(lc_container_name):
    if lc_container_name in ['xapian', 'moses', 'img-dnn', 'login']:
        filter_mes = f'{lc_container_name}_integrated'
    elif lc_container_name == 'masstree':
        filter_mes = 'mttest'
    elif lc_container_name == 'sphinx':
        filter_mes = 'decoder'
    elif lc_container_name == 'specjbb':
        filter_mes = 'java'
    else:
        raise ValueError(f"Unknown container name: {lc_container_name}")

    try:
        result = subprocess.run(
            ["docker", "top", lc_container_name],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )

        if result.returncode != 0:
            raise RuntimeError(f"Error executing docker top: {result.stderr}")

        lines = result.stdout.strip().split("\n")

        for line in lines:
            if filter_mes in line:
                parts = line.split()
                if len(parts) > 1:
                    pid = parts[1]
                    return pid

        raise ValueError(f"No matching PID found for filter '{filter_mes}' in container '{lc_container_name}'")

    except Exception as e:
        print(f"Error: {e}")
        return None
    


# lc_app = 'xapian'
# sorted_last = [('cpu-clock', 40.27004331868652), ('task-clock', 40.306447650744694), ('context-switches', 82.5130898706381), ('itlb_misses.walk_completed_2m_4m', 222.12391186502686), ('dtlb_load_misses.walk_completed_1g', 431.979787014264), ('itlb_misses.stlb_hit_2m', 2573.8559193034353), ('page_walker_loads.itlb_l3', 3994.9521341521313), ('machine_clears.smc', 7166.351458552671), ('dtlb_load_misses.walk_completed_2m_4m', 8762.288992926195), ('page_walker_loads.dtlb_l3', 9733.779533308507)] 
# selected_events = ['cpu_clk_unhalted.ref_xclk', 'ref-cycles', 'cpu-migrations', 'dtlb_load_misses.walk_completed_2m_4m', 'page_walker_loads.dtlb_l2', 'task-clock', 'cpu_clk_unhalted.ref_tsc', 'bus-cycles', 'cpu_clk_unhalted.ref_xclk_any', 'cycle_activity.cycles_l1d_miss', 'itlb.itlb_flush', 'cycle_activity.stalls_mem_any', 'cycle_activity.cycles_l2_pending', 'icache.ifdata_stall', 'cycle_activity.stalls_l2_pending', 'offcore_requests_buffer.sq_full', 'cpu_clk_thread_unhalted.ref_xclk', 'iTLB-loads', 'page_walker_loads.dtlb_l3', 'dtlb_load_misses.walk_duration']
# selected_events  = selected_events[:10]

# lc_app = 'img-dnn'
# sorted_last = [('dtlb_store_misses.walk_completed_1g', 84.48928926201238), ('context-switches', 135.04684269623715), ('dtlb_load_misses.walk_completed_1g', 169.95281698165522), ('move_elimination.simd_not_eliminated', 587.6887356415809), ('l2_lines_in.i', 792.3954582291738), ('itlb.itlb_flush', 808.2514625205862), ('itlb_misses.walk_completed_2m_4m', 878.4928462049838), ('page_walker_loads.itlb_l2', 3066.26733681741), ('dtlb_load_misses.walk_completed_2m_4m', 3537.3774168003174), ('page_walker_loads.itlb_l3', 5539.664428139026)] 
# selected_events = ['iTLB-loads', 'icache.misses', 'itlb_misses.walk_completed_4k', 'itlb.itlb_flush', 'page_walker_loads.itlb_l3', 'itlb_misses.miss_causes_a_walk', 'L1-icache-load-misses', 'branch-misses', 'itlb_misses.stlb_hit_2m', 'cpu-migrations', 'itlb_misses.stlb_hit_4k', 'cpu_clk_unhalted.ref_xclk', 'idq.empty', 'bus-cycles', 'l2_rqsts.l2_pf_hit', 'itlb_misses.walk_completed', 'offcore_requests_buffer.sq_full', 'offcore_requests_outstanding.demand_code_rd', 'br_misp_exec.taken_indirect_near_call', 'itlb_misses.stlb_hit']
# selected_events  = selected_events[:10]

# lc_app = 'specjbb'
# sorted_last = [('cpu-migrations', 144.5654984196898), ('context-switches', 614.9026128854335), ('itlb_misses.stlb_hit_2m', 930.0755076874135), ('node-store-misses', 945.4061273101395), ('page_walker_loads.itlb_l3', 5376.0697720701755), ('page_walker_loads.itlb_l2', 10042.398881893487), ('tlb_flush.dtlb_thread', 12752.505973979738), ('iTLB-load-misses', 15890.064637271513), ('mem_load_uops_l3_hit_retired.xsnp_miss', 22394.411385035826), ('iTLB-loads', 33182.04070582543)]
# selected_events = ['icache.misses', 'page_walker_loads.dtlb_l1', 'itlb_misses.stlb_hit_4k', 'cycle_activity.stalls_total', 'topdown-total-slots', 'itlb_misses.stlb_hit', 'resource_stalls.sb', 'dtlb_store_misses.walk_completed', 'context-switches', 'idq_uops_not_delivered.cycles_le_3_uop_deliv.core', 'idq_uops_not_delivered.cycles_0_uops_deliv.core', 'l1d_pend_miss.fb_full', 'cpu-cycles', 'itlb_misses.walk_completed_4k', 'idq.empty', 'resource_stalls.rob', 'offcore_response.all_data_rd.llc_miss.remote_dram', 'itlb_misses.stlb_hit_2m', 'offcore_requests_outstanding.demand_rfo', 'machine_clears.cycles']
# selected_events  = selected_events[:10]

# lc_app = 'masstree'
# sorted_last = [('cpu-clock', 31.26604476993461), ('task-clock', 31.370700236579566), ('context-switches', 200.92609130390872), ('dtlb_store_misses.walk_completed_1g', 271.1832078544359), ('dtlb_store_misses.walk_completed_2m_4m', 306.38522003444547), ('machine_clears.memory_ordering', 392.0996936012858), ('br_misp_exec.taken_indirect_near_call', 1732.943088361531), ('iTLB-loads', 3367.92801994045), ('itlb_misses.stlb_hit_4k', 4586.697673677897), ('itlb_misses.stlb_hit', 5181.67295539449)]
# selected_events = ['cpu_clk_unhalted.ref_xclk', 'node-load-misses', 'iTLB-loads', 'ref-cycles', 'cpu-migrations', 'l1d_pend_miss.fb_full', 'task-clock', 'bus-cycles', 'offcore_response.all_data_rd.llc_miss.remote_dram', 'offcore_requests_outstanding.demand_data_rd', 'cpu_clk_unhalted.ref_tsc', 'offcore_requests_outstanding.demand_code_rd', 'cpu_clk_thread_unhalted.ref_xclk', 'offcore_response.all_reads.llc_miss.remote_dram', 'offcore_requests_outstanding.all_data_rd', 'icache.ifdata_stall', 'topdown-total-slots', 'cpu-clock', 'mem_load_uops_l3_miss_retired.remote_dram', 'cpu_clk_unhalted.ref_xclk_any']
# selected_events  = selected_events[:10]

lc_app = 'moses'
sorted_last = [('cpu-clock', 68.21028759163337), ('task-clock', 68.2419938324066), ('offcore_response.demand_rfo.llc_miss.remote_hitm', 172.21317135715515), ('l2_lines_in.i', 229.1964289764471), ('bus-cycles', 6603069.713002417), ('icache.ifdata_stall', 9015904.38853487), ('l2_trans.demand_data_rd', 20450885.188673668), ('dtlb_load_misses.walk_duration', 26015554.732175123), ('cpu_clk_unhalted.one_thread_active', 51330103.7427027), ('cpu_clk_unhalted.ref_xclk_any', 55026901.96877671)]
selected_events = ['node-load-misses', 'cpu-migrations', 'mem_load_uops_l3_miss_retired.remote_dram', 'l1d_pend_miss.pending', 'cpu_clk_unhalted.ref_xclk', 'offcore_response.all_reads.llc_miss.remote_hitm', 'cpu-cycles', 'uops_issued.stall_cycles', 'idq_uops_not_delivered.cycles_fe_was_ok', 'cpu_clk_unhalted.ref_xclk_any', 'mem_load_uops_l3_miss_retired.remote_hitm', 'cycle_activity.stalls_mem_any', 'cpu_clk_unhalted.thread', 'cpu_clk_unhalted.thread_any', 'bus-cycles', 'offcore_response.all_reads.llc_miss.remote_dram', 'ref-cycles', 'uops_executed.stall_cycles', 'dtlb_load_misses.walk_duration', 'offcore_requests_outstanding.demand_code_rd']
selected_events  = selected_events[:10]

# lc_app = 'login'
# sorted_last = [('task-clock', 312.0822202917401), ('cpu-clock', 313.0169413235577), ('mem_load_uops_l3_hit_retired.xsnp_hit', 151919.9993463519), ('offcore_response.all_data_rd.llc_hit.hitm_other_core', 222612.13988535394), ('mem_load_uops_l3_hit_retired.xsnp_hitm', 229537.51494476103), ('offcore_response.all_data_rd.llc_hit.hit_other_core_no_fwd', 237485.04280105024), ('mem_load_uops_l3_miss_retired.local_dram', 248551.03866640694), ('mem_load_uops_retired.l3_miss', 271999.530870079), ('offcore_response.demand_rfo.llc_hit.hitm_other_core', 399380.8373814324), ('offcore_response.all_rfo.llc_hit.hitm_other_core', 424872.47985281516)] 
# selected_events = ['node-load-misses', 'dTLB-store-misses', 'offcore_response.all_reads.llc_miss.remote_dram', 'icache.misses', 'l1d_pend_miss.pending', 'L1-icache-load-misses', 'icache.ifdata_stall', 'uops_retired.stall_cycles', 'ref-cycles', 'cpu_clk_unhalted.thread_p', 'offcore_requests_outstanding.demand_data_rd', 'page_walker_loads.dtlb_l3', 'bus-cycles', 'iTLB-loads', 'offcore_response.all_code_rd.llc_miss.any_response', 'offcore_requests_outstanding.cycles_with_demand_data_rd', 'task-clock', 'cycle_activity.cycles_l2_miss', 'cpu_clk_unhalted.ref_xclk', 'itlb_misses.stlb_hit']
# selected_events  = selected_events[:10]



monitor_events = [event[0] for event in sorted_last]
for event in selected_events:
    if event not in monitor_events:
        monitor_events.append(event)

mean_value_dic = {event: [] for event in monitor_events}



monitor_events_str = ','.join(monitor_events)
print(f"Length of monitored events: {len(monitor_events)}")
res, error = reset_COS()
print(res)


llc_allocation = '0xff000'
cpu_allocation = '0,1,2'

subprocess.call(f"docker update --cpuset-cpus={cpu_allocation} {lc_app}", shell=True)
subprocess.call(f"docker update --memory 16G --memory-swap 16G {lc_app}", shell=True)
subprocess.call(f"sudo pqos --iface=os -e 'llc:1={llc_allocation}' ", shell=True) 
subprocess.call(f"sudo pqos --iface=os -a 'llc:1={cpu_allocation}' ", shell=True)

subprocess.call(f"sudo pqos --iface=os -e 'llc:2=0x00fff' ", shell=True)
subprocess.call(f"sudo pqos --iface=os -a 'llc:2=3,4,5,6,7,8,9' ", shell=True)


qps = 500
requests = qps * 50
# cmd = f"docker exec -itd {lc_app} taskset -c {cpu_allocation} /home/OSML_Artifact/apps/tailbench-v0.9/{lc_app}/run.sh {qps} {requests} 20"
cmd = f"docker exec -itd {lc_app} /home/OSML_Artifact/apps/tailbench-v0.9/{lc_app}/run.sh {qps} {requests} 10"
subprocess.Popen(cmd, shell=True)
change_tailbench_qps(lc_app, qps)

folder_name = f"{lc_app}_{qps}_{cpu_allocation}_{llc_allocation}_iso_pid_1s"
os.makedirs(f"/data/yfqiao/exper/test_inter/data_overhead/{folder_name}", exist_ok=True)

co_flag = False

if co_flag == True:
    file_name = "co_lat"
else:
    file_name = "alone_lat"

per_sec_fname = f"{file_name}.log"
file_to_watch = f"/data/docker/volumes/{LC_APP_CONTAINER[lc_app]}/_data/tailbench-v0.9/{lc_app}/latency_of_last_second.txt"
output_log = f"/data/yfqiao/exper/test_inter/data_overhead/{folder_name}/{per_sec_fname}"
perf_op_path = f"/data/yfqiao/exper/test_inter/data_overhead/{folder_name}"
# print(output_log)
# time.sleep(30)

time.sleep(10)
pid = get_filtered_pid(lc_app)
print(f"pid of LC progress: {pid}")

f_name = "events.txt"

monitor_file(file_to_watch, output_log, perf_op_path, f_name, pid, monitor_events_str, co_flag, selected_events, sorted_last, len(monitor_events))

# 连续2s无变化，退出monitor_file，并记录详细lats
latsFile = f"/data/docker/volumes/{LC_APP_CONTAINER[lc_app]}/_data/tailbench-v0.9/{lc_app}/lats.bin"
lat_filename = f'{file_name}.txt'
output_file_path = f"/data/yfqiao/exper/test_inter/data_overhead/{folder_name}/{lat_filename}"
getLatPct(latsFile, output_file_path)

