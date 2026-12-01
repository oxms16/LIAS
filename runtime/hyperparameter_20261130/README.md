# 超参数实验代码（2026-11-30）

本目录只增加实验代码，不修改论文、旧运行器、旧数据或模型。目标是检验默认参数在检测、QoS和资源成本上的折中，不预设优胜者。所有对照、失败、缺失运行和未完成学习的动作均保留。

## 公式与版本

- EIE/IIE：此前20个有效且周期P99≤10ms样本构成移动参考；当前点先计算、后判断是否纳入。直接除以正参考均值，零参考项跳过，全空信号为未知。
- 两指标都逐项取绝对值再平均；IIE不平滑，EIE做EWMA。
- UCL：最近W个平滑EIE，含当前点，样本标准差（W−1），保留sqrt(alpha/(2−alpha))系数，无epsilon。
- EIE、IIE确认次数分开扫描，默认均3；辅助A和RF不随之改变。
- 动作后默认0.5秒×10样本，线性P95与beta=0.5；收满后的下一有效区间恢复判断；无新控制请求时继续向同一候选阈值更新。EIE/A学习期间保持1秒，RF独立1秒。
- beta扫描只改beta；quantile扫描同时改变初始标定及动作后候选分位数，不能把结果解释为仅改变动作后分位数。

## 参数与运行数

| 家族 | 对照 | 正式运行数（不含标定、技术检查） |
|---|---|---:|
| replay | W=10/20/30，alpha=.1/.3/.5，L=2/3/4，EIE与IIE各k=2/3/4，tau倍率=.8/1/1.2 | 离线13配置×每条轨迹 |
| sampling | 常规采集500/1000/2000ms，实际采集 | 27 |
| pc | IIE 5/8/10/15项，实际改变检测事件并集 | 36 |
| learning | 默认500ms×10；1000ms×10；500ms×5；500ms×20 | 24 |
| threshold | 默认；beta=.25/.75；分位数=.90/.99 | 30 |

先做回放与learning，不默认把所有家族连成一个大批次。采样/PC组采用固定资源，学习/阈值组采用当前C联合闭环。两次升载发生于60/120秒，180秒降载，210秒名义结束；CPU混合场景90秒开始、165秒结束。正常场景恒定600QPS。正式配对种子7301/7302/7303；技术检查7351；独立标定7201/7202。

PC组的15项需要提供JSON有序列表，前十项必须与冻结模型IIE集合完全一致，新增项须有选择依据。缺少时计划明确标为blocked，整个PC组禁止执行。默认5/8子集为预声明的现有列表前缀，不冒称已验证的最优子集；EIE、A仍可能需要这些计数器，开销按实际采集并集解释。

## 准备与本地检查

在本目录执行（Python标准库即可；实际Linux运行器另需原环境的NumPy等依赖）：

```text
python -m unittest discover -s . -p test_experiments.py -v
python prepare.py --out plans --runtime ../hyperparameter_runtime_20261130
```

prepare只复制派生运行器和模型、生成计划与源哈希，不启动Docker/perf。输出目录不得已存在。派生运行器是experiments的直接子目录，依赖原实验共享模块仍在原相对位置，不能单独搬到任意目录运行。跨机器部署时重新prepare生成本机路径与哈希，不直接复用含本机绝对路径的索引。

## 既有数据回放

```text
python index_archives.py --calibration CALIBRATION_DIRECTORY --evaluation EVALUATION_DIRECTORY --out archive_index.json
python replay.py --plan plans/replay.json --index archive_index.json --out replay_results
```

索引适配已有固定资源目录：protocol.json、逐case的summary.json、reports.json、frames.jsonl和driver_events.json。索引只纳入真实1秒轨迹，明确记录排除的2秒轨迹，不插值。每个升载事件单独评分；评价窗口15秒，至少80%有效且就绪覆盖才可评分。不能评分事件仍留在events_total与events详细表，不静默当漏检或删除。

正常窗口从ROI+40秒至首次升载/施压前10秒；正常对照至应用退出。压力持续期未匹配报警单列，不作为正常误报。标定与评价目录不允许重合；源文件哈希随结果归档。

已有标定轨迹可能包含历史RF采集暂停：只允许在无实际资源动作的标定数据中保留这种轨迹，并在结果中记录RF调用数；暂停帧不纳入信号更新、连续确认被打断。评价轨迹不允许RF暂停。这是旧原始记录的离线开发复用，不等于当前协议的新独立硬件标定。

## Linux硬件交接（尚未执行）

硬件命令只能在原合格主机、共享模块和应用资产存在时运行。运行前确认没有其他实验占用同一主机。保留原互斥锁、PMU范围、镜像/模型身份、资源及文件恢复检查。首次跑技术组，不宣称本地测试已通过实际采集资格。

以learning家族为例，在tmux中按顺序运行，路径按服务器实际位置填写：

```bash
bash start_stage.sh plans/learning.json ../hyperparameter_runtime_20261130 calibration runs/learning_cal
bash start_stage.sh plans/learning.json ../hyperparameter_runtime_20261130 technical runs/learning_tech runs/learning_cal
bash start_stage.sh plans/learning.json ../hyperparameter_runtime_20261130 evaluation runs/learning_eval runs/learning_cal runs/learning_tech
python3 summarize.py --runs runs/learning_eval --out runs/learning_analysis
```

每一步结束先检查batch_summary.json和final_state_audit.json再进行下一步。evaluation必须通过相同计划及相同派生源码的技术资格。运行器逐case显示进度，tee保存日志；技术失败终止，不为性能结果自动重试。

每个不同采集间隔/IIE集合需要独立标定：600/1200/1800/2400/3000QPS×2个种子，每次180秒名义测量，选所有重复均满足标准的最高已测档，合并有效IIE取分位数。预设QoS为周期P99≤10ms、每次最多1%周期超限，至少20个有效IIE和20个周期报告。无合格档则停止，不退回旧tau。固定初始3核/8路；标定期间不执行资源动作。beta及学习长度相同采集签名复用同一独立标定批，不需要每组重跑。跨家族复用前应确认采集签名和公式相同。

learning预计10次标定＋4次技术检查＋24次正式运行，名义测量约128分钟，另有预热、启动、排队和收尾时间；建议预留约2.5–3小时。其他家族不自动启动。状态查看：`cat runs/learning_eval/progress.json`；日志：`tail -n 30 runs/learning_eval.console.log`。

## 输出及解释

- 回放：replay_results.json与per_case_metrics.csv，保留所有配置/轨迹/事件。
- 硬件：protocol、源快照、原始perf/帧、决策、实际资源动作及读回、周期报告、原始延迟、恢复检查、progress与batch_summary。
- 汇总：runs、paired_differences、learning_epochs的CSV/JSON。配对差值为候选减默认，保留每个场景和种子。学习恢复采用首次观察到active-ready的时刻，未完成/被后续动作截断的epoch单列；恢复时间不是下一次资源动作时间。
- P99来自全请求；高阶段QoS为ROI后60–180秒周期P99超10ms的比例，不能冒充逐请求超限比例。核秒和way-seconds为实际分配随时间积分。
- 本批使用空闲资源见证，没有真实BE吞吐指标，不声明BE收益。需要真实BE成本时另接已验证真实BE运行器。
- 参数比较属于开发数据，不作为独立最终测试；确定配置后应另用新种子验证。尚未准备完整参数交叉搜索，不声称全局最优。

## 与论文的对应

当前本地论文的UCL仍有原始Psi窗口描述，与本协议的已选实现不同。仅在用户审核后提供相应论文修改代码，本目录不改论文。
