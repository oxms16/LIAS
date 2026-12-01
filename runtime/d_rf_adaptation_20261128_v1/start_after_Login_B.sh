#!/bin/bash
set -u
cd /home/zhaoanbang/lias_revision/d_rf_adaptation_20261128_v1
/home/yfqiao/miniconda3/bin/python /home/zhaoanbang/lias_revision/d_rf_adaptation_20261128_v1/run_after_prerequisite.py --prerequisite /home/zhaoanbang/lias_revision/login_B_20261128_v1/runs/Login_B9_20261128 --prerequisite-pid 3391374 > queue_driver.log 2>&1
rc=$?
printf "%s\n" "$rc" > queue_driver.exit
exit "$rc"
