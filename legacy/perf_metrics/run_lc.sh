#!/bin/bash

clear_cache_and_memory() {
    echo "Clearing cache and memory..."
    sudo sync
    echo 3 | sudo tee /proc/sys/vm/drop_caches
    sudo swapoff -a && sudo swapon -a
    echo "Cache and memory cleared."
}


# clear_cache_and_memory



cd /home/yfqiao/exper/tailbench-v0.9/masstree
sudo taskset -c "0-7" ./run_masstree.sh 3000 180000 15000 8

# Wait for run_masstree.sh command to finish and then kill pcm


cp /home/yfqiao/exper/tailbench-v0.9/masstree/lats.txt /home/yfqiao/exper/IPC_not_enough/data_lc/masstree_lats.txt

