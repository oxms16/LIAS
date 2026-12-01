import sys
import os
import subprocess
import datetime
import logging
import re
import numpy as np
curPath = os.path.abspath(os.path.dirname(__file__))
rootPath = os.path.split(curPath)[0]
sys.path.append(rootPath)

# bench_name =["specjbb","masstree","xapian","img-dnn","sphinx","moses"]
# bench_name =["masstree","xapian","img-dnn","sphinx","moses"]
bench_name =["sphinx","moses"]
# fail:specjbb
# bench_name =["masstree"]

def get_p95lat_maxlat(name):
    filename = "/home/yfqiao/exper/data_tailbench_lats/lats/{}.txt".format(name)
    with open(filename, "r") as file:
        text = file.read()
    p95_lat = re.search(r"95th percentile latency (\d+\.\d+)", text)
    Max_lat = re.search(r"max latency (\d+\.\d+)", text)
    return p95_lat,Max_lat


THREADS = 20
logging.basicConfig(filename="/home/yfqiao/exper/data_tailbench_lats/knee_result_{}_tmp.txt".format(THREADS), level=logging.ERROR)

for name in bench_name:
    if name == "xapian":
        QPS = [i for i in range(100,8000,100)]
        WARMUPREQS = 8000
        REQUESTS = 4000
        for i in range(len(QPS)):
            now = datetime.datetime.now()
            #remove lats.txt before run LC apps to ensure that the p95latency obtained is during this operation
            subprocess.call("cd /home/yfqiao/exper/tailbench-v0.9/{} && sudo ./run_{}.sh {} {} {} {}".format(name,name,QPS[i] , REQUESTS , WARMUPREQS, THREADS),shell=True)
            p95_lat,Max_lat = get_p95lat_maxlat(name)
            logging.error("{} {} {} {} {} {}".format(name,QPS[i] , REQUESTS , WARMUPREQS , float(p95_lat.group(1)) , float(Max_lat.group(1))))
            use_time = (datetime.datetime.now() - now).seconds
            logging.error("use_time {}".format(use_time))

    if name == "masstree" or name == "specjbb":
        QPS = [10, 20, 30, 40, 50, 60, 70, 80, 90] + [i for i in range(100, 5000, 100)] + [j for j in range(5000, 8000, 500)]
        REQUESTS = [1000,2000,4000,10000]
        WARMUPREQS = 15000
        for i in range(len(QPS)):
            for j in range(len(REQUESTS)):
                now = datetime.datetime.now()
                subprocess.call("cd /home/yfqiao/exper/tailbench-v0.9/{} && sudo ./run_{}.sh {} {} {} {}".format(name,name,QPS[i] , REQUESTS , WARMUPREQS, THREADS),shell=True)
                p95_lat,Max_lat = get_p95lat_maxlat(name)
                logging.error("{} {} {} {} {} {}".format(name,QPS[i] , REQUESTS , WARMUPREQS , float(p95_lat.group(1)) , float(Max_lat.group(1))))
                use_time = (datetime.datetime.now() - now).seconds
                logging.error("use_time {}".format(use_time))

    if  name == "img-dnn" :
        QPS = [10, 20, 30, 40, 50, 60, 70, 80, 90] + [i for i in range(100, 5000, 100)] + [j for j in range(5000, 12001, 200)]
        REQUESTS = [1000,2000,4000,10000]
        WARMUPREQS = 15000      
        for i in range(len(QPS)):
            for j in range(len(REQUESTS)):
                now = datetime.datetime.now()
                subprocess.call("cd /home/yfqiao/exper/tailbench-v0.9/{} && sudo ./run_{}.sh {} {} {} {}".format(name,name,QPS[i] , REQUESTS , WARMUPREQS, THREADS),shell=True)
                p95_lat,Max_lat = get_p95lat_maxlat(name)
                logging.error("{} {} {} {} {} {}".format(name,QPS[i] , REQUESTS , WARMUPREQS , float(p95_lat.group(1)) , float(Max_lat.group(1))))
                use_time = (datetime.datetime.now() - now).seconds
                logging.error("use_time {}".format(use_time))

    if name == "sphinx":
        QPS = np.arange(0.1, 15.0, 0.1)
        QPS = np.round(QPS, 1)
        REQUESTS = 10
        WARMUPREQS = 10
        #QPS=[0.1]
	    #REQUESTS=[1]
        for i in range(len(QPS)):
            # for j in range(len(REQUESTS)):
            now = datetime.datetime.now()
            subprocess.call("cd /home/yfqiao/exper/tailbench-v0.9/{} && sudo ./run_{}.sh {} {} {} {}".format(name,name,QPS[i] , REQUESTS , WARMUPREQS, THREADS),shell=True)
            p95_lat,Max_lat = get_p95lat_maxlat(name)
            logging.error("{} {} {} {} {} {}".format(name,QPS[i] , REQUESTS , WARMUPREQS , float(p95_lat.group(1)) , float(Max_lat.group(1))))
            use_time = (datetime.datetime.now() - now).seconds
            logging.error("use_time {}".format(use_time))

    if name == "moses":
        QPS = [i for i in range(10, 600, 10)]
        REQUESTS = [50,100]
        WARMUPREQS = 500
        for i in range(len(QPS)):
            for j in range(len(REQUESTS)):
                now = datetime.datetime.now()
                subprocess.call("cd /home/yfqiao/exper/tailbench-v0.9/{} && sudo ./run_{}.sh {} {} {} {}".format(name,name,QPS[i] , REQUESTS , WARMUPREQS, THREADS),shell=True)
                p95_lat,Max_lat = get_p95lat_maxlat(name)
                logging.error("{} {} {} {} {} {}".format(name,QPS[i] , REQUESTS , WARMUPREQS , float(p95_lat.group(1)) , float(Max_lat.group(1))))
                use_time = (datetime.datetime.now() - now).seconds
                logging.error("use_time {}".format(use_time))
