# AMD16核四方案正式效果运行入口

## Material Passport

- Type: effect evaluation preparation explicitly authorized by user
- Status: prepared; formal results not yet obtained
- Scope: fixed experimental RF and tau; no additional classification-accuracy prerequisite

用户明确要求停止继续证明分类准确率，直接看AMD效果。本批不等context225或RF精度门槛。相对RF使用配对50两个开发种子的2571阶段样本一次拟合并冻结；100树、random_state42、按类平衡，原10PC计数率相对本进程最初20个有效正常ROI帧的abs偏差，零参考项映射0。未宣称独立分类资格通过。原始RFv1/v2保持原样，当前不是静默使用v2。EIE/IIE移动参考、公式与检测规则沿用，RF单独固定参考；tau0=0.10641201137027867。

四方案：S静态，B为EIE-only外部分支（保留与Lias相同的独立辅助A入口），I为IIE-only，C为Lias。CPU请求统一每次2核，8→10→12；缓存原2或4way动作、每域上限12；CPU/缓存合并沿原Joint表，类别0不强制回退。原生采集main1秒、按需另采1秒RF；动作后IIE半秒10有效样本，EIE/A仍按完整一秒合帧更新，tau按原P95/0.5更新后回1秒。

原NUMA0的16物理核/四L3域。每域LC/BE各8ways起步，每域均有两类任务核。Xapian16线程，初始3600QPS，测量ROI65秒后到8100；FM在ROI45秒开始，四份双线程不断续供，输入250000记录/support11000。正式名义测量600秒，固定请求数4,567,500，实际过载时墙钟可能超过600秒，原始请求延迟均保留。每点1500秒截止，只因执行/计数/恢复错误停止，不因P99差、无动作或分类误差停止。

同入口先四个120秒技术接入S/B/I/C种子6809，再自动正式12次，种子6801/6802/6803配对、顺序SBIC/BICS/ICSB。技术只验证执行质量，不用其成绩替代正式结果。不会在启动后改模型、阈值、负载或顺序。每次动作读回逐域掩码与全部应用线程有效CPU亲和性。

每秒保存LC/BE分配核数和实际用核、LC ways，以及完整延迟、周期报告、PC、RF输入/参考/预测、动作和tau学习记录。BE保存每个完成任务完整原生墙钟/CPU与结束时未完成任务数。整体同时报告“完成交易/持续供给秒数”和每个完整作业250000/墙钟；前者受有限窗口完成边界影响，后者不能单独代表并行汇总吞吐。阶段完成率也有跨阶段作业边界，不能冒称逐阶段精确处理速率，未完成任务不当成功任务。所有条件同样续供与截断。

```bash
sudo bash /home/anbang/lias_amd16_effect_20261215/start.sh
tail -n 20 /home/anbang/lias_amd16_effect_20261215/prerun.log
cat /home/anbang/lias_amd16_effect_20261215/runs/progress.json
cat /home/anbang/lias_amd16_effect_20261215/runs/exit.json
```

预计约2.5–4小时，过载可更久。入口拒绝重复启动及其他AMD16批次同时运行。只操作本批私有组与进程，默认schemata不改，结束自动清理。本批未修改论文，不把探索候选分类成绩写成独立识别率证明。
