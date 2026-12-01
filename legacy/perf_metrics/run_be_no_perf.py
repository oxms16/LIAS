import time
import subprocess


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



be_apps = ["SC", "FA", "FM"]

for be_app in be_apps:
    subprocess.call(f"docker update --cpuset-cpus='0-19' {be_app} && docker start {be_app}", shell=True) 
    be_output_file = f"/home/yfqiao/exper/perf_metrics/data/{be_app}_output.txt"
    run_be_app(be_app, be_output_file)
    
    time.sleep(2)