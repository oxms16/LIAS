#!/bin/bash
set -u
cd /home/zhaoanbang/lias_revision/six_lc_df_20261124_v1
/home/yfqiao/miniconda3/bin/python /home/zhaoanbang/lias_revision/six_lc_df_20261124_v1/run_df.py --source /home/zhaoanbang/lias_revision/six_lc_df_20261124_v1/paper_remaining_20261123 --out /home/zhaoanbang/lias_revision/six_lc_df_20261124_v1/runs/DF63_20261124_v2 --preparation /home/zhaoanbang/lias_revision/six_lc_df_20261124_v1/runs/Login300_qualification_20261124 --prep-pid 163945 > DF63_v2_driver.log 2>&1
rc=$?
printf "%s\n" "$rc" > DF63_v2_driver.exit
exit "$rc"
