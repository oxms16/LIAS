#!/bin/bash

TOTAL=1

for (( run=1; run<=TOTAL; run++ ))
do
    echo "Run $run"
    
    now_time=$(date +"%Y%m%d_%H%M%S")
    mkdir -p /home/yfqiao/exper/data_qps_lat/${now_time}

    # for THREADS in {1..10}
    for THREADS in 1 2 4 8
    # for THREADS in 1
    do
        echo "Running with THREADS=$THREADS"
        sudo /usr/bin/python3 knee_all.py $THREADS $now_time
    done

    sleep 10
done
