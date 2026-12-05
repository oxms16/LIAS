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

        

# def clear_cache():

#     os.system('sync; echo 3 | sudo tee /proc/sys/vm/drop_caches')

#     os.system('sudo swapoff -a && sudo swapon -a')

# def clear_page_cache():
#     os.system('sync; echo 1 | sudo tee /proc/sys/vm/drop_caches')


def run_pcm(pcm_interval, pcm_csv_path):
    # start_event.wait()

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

        result = subprocess.run("ps -ef | grep pcm | grep -v grep", shell=True, stdout=subprocess.PIPE, text=True)
        

        pids = [line.split()[1] for line in result.stdout.splitlines()]
        
        if not pids:
            print("No PCM process found.")
            return
        

        for pid in pids:
            print(f"Killing PCM process with PID: {pid}")
            subprocess.run(f"sudo kill -9 {pid}", shell=True)
        
        print("All PCM processes killed successfully.")
    
    except Exception as e:
        print("Error occurred while killing PCM processes:", e)


def monitor_file(filepath, logpath, pcm_interval, pcm_csv_path, pcm_enable):

    last_mod_time = os.path.getmtime(filepath)
    
    no_change_count = 0
    Modif_count = 0
    exit_mechanism_enabled = False

    with open(filepath, 'r') as f:

        f.seek(0, os.SEEK_END)

        while True:

            current_mod_time = os.path.getmtime(filepath)
            if current_mod_time != last_mod_time:

                if Modif_count == 0 and pcm_enable == True:
                    run_pcm(pcm_interval, pcm_csv_path)

                Modif_count += 1
                print(f"Modification detected ({Modif_count}): {current_mod_time}")
                last_mod_time = current_mod_time
                no_change_count = 0


                exit_mechanism_enabled = True


                with open(filepath, 'r') as new_f:
                    lines = new_f.readlines()


                with open(logpath, 'a') as log_f:
                    log_f.write(f"=== {time.ctime()} ===\n")
                    log_f.writelines(lines[-10:])
                    log_f.write("\n")
            else:
                if exit_mechanism_enabled:
                    no_change_count += 1
                    if no_change_count >= 4:
                        print("No changes detected for 2 seconds. Exiting.")
                        break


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


lc_app = "img-dnn"


llc_allocation = '0xff000'
cpu_allocation = '0,1,2,3'

subprocess.call(f"docker update --cpuset-cpus={cpu_allocation} {lc_app}", shell=True)
subprocess.call(f"sudo pqos --iface=os -e 'llc:1={llc_allocation}' ", shell=True)
subprocess.call(f"sudo pqos --iface=os -a 'llc:1={cpu_allocation}' ", shell=True)


qps = 3000
requests = qps * 120
# cmd = f"docker exec -itd {lc_app} taskset -c {cpu_allocation} /home/OSML_Artifact/apps/tailbench-v0.9/{lc_app}/run.sh {qps} {requests} 20"
cmd = f"docker exec -itd {lc_app} /home/OSML_Artifact/apps/tailbench-v0.9/{lc_app}/run.sh {qps} {requests} 10"
# start_time = datetime.datetime.now()
LC_process = subprocess.Popen(cmd, shell=True)

folder_name = f"{lc_app}_{llc_allocation}_{cpu_allocation}_{qps}"
os.makedirs(f"/data/yfqiao/exper/inter_pcm/data/{folder_name}", exist_ok=True)

pcm_enable = True
pcm_interval = 0.02
file_name = f"inter_{pcm_interval}"
# file_name = f"no_inter"

per_sec_filename = f"{file_name}.log"
file_to_watch = f"/data/docker/volumes/{LC_APP_CONTAINER[lc_app]}/_data/tailbench-v0.9/{lc_app}/latency_of_last_second.txt"
output_log = f"/data/yfqiao/exper/inter_pcm/data/{folder_name}/{per_sec_filename}"
print(output_log)

pcm_csv_path = f"/data/yfqiao/exper/inter_pcm/data/{folder_name}/{file_name}.csv"
monitor_file(file_to_watch, output_log, pcm_interval, pcm_csv_path, pcm_enable)

kill_pcm_pid()


latsFile = f"/data/docker/volumes/{LC_APP_CONTAINER[lc_app]}/_data/tailbench-v0.9/{lc_app}/lats.bin"
lat_filename = f'{file_name}.txt'
file_path = f"/data/yfqiao/exper/inter_pcm/data/{folder_name}/{lat_filename}"
getLatPct(latsFile, file_path)

res, error = reset_COS()
print(res)
