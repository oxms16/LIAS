#!/bin/bash
set -u
cd /home/zhaoanbang/lias_revision/six_lc_df_20261124_v1
/home/yfqiao/miniconda3/bin/python /home/zhaoanbang/lias_revision/six_lc_df_20261124_v1/prepare_login_df.py --source /home/zhaoanbang/lias_revision/six_lc_df_20261124_v1/paper_remaining_20261123 --out /home/zhaoanbang/lias_revision/six_lc_df_20261124_v1/runs/Login300_qualification_20261124 > Login300_driver.log 2>&1
rc=$?
printf "%s\n" "$rc" > Login300_driver.exit
exit "$rc"
