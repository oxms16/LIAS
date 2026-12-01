# 其余论文实验代码

日期：2026-11-23。当前状态是**代码已实现并本地检查，尚未做本代码包的硬件技术验收**。用户确认三应用B/I/C已结束；本包不会再次安排该90次。

**启动条件：** 当前缓存/内存补充36次按上次快照仍在运行；新硬件准备和正式批次等用户单独通知后再启动。用户本轮授权本地离线工作，本轮未连接服务器。未创建cron或启动新实验/监督进程。用户选定每60分钟巡检，仍支持手动选30分钟，当前源码包v5，旧v1至v4包保留。

**本轮本地验证：** `verify_offline.py`已通过39项检查；验证期间禁止未模拟的外部命令/进程。Login训练仅接受6801/6803，拒绝技术/评价种子、重复样本、空请求报告、跨档窗口与当时尚未发布的延迟报告。标定拒绝把EIE-only baseline与IIE profile、不同资源/参考轨迹混用。结果回传失败仍继续尝试原文件恢复，启动失败可依据本次所有者标记发现尚未记下PID的进程。证据见`offline_validation_20261123.json`和`local_check_report.json`，这些检查不代替硬件资格。

## 范围与入口

| 阶段 | 内容 | 正式设计数 |
|---|---|---:|
| B | 六LC×SC/FA/FM×三种子，固定资源/QPS的EIE与CPI检测 | 54 |
| C | 六LC×三种子，20%→60%→100%各60秒，无末尾降QPS | 18 |
| E | Xapian/Moses/Img-dnn×三BE×EIE+A/联合×三种子 | 54 |
| F | 三应用×off/EIE+A+RF/full×三种子，固定资源/QPS、无实际动作 | 27 |
| D | 三应用RF已有独立结果，不生成新采集批次 | 0 |

总设计153次。`profile`（独立IIE标定）与`baseline`（不要求IIE集合的独立达标基线）按缺口生成，各应用两个种子；不默认全部新采，不计入153次。技术资格是不同种子的组件覆盖；没有因性能或错分类自动换种子/重跑的逻辑。

- `design.py`：矩阵、顺序、实际请求量积分、只升载轨迹。
- `run.py`：计划、只读预检、独占锁、技术资格、正式批次、每例独立worker。
- `engine.py`：采集、报告可见性、按需RF、资源动作、半秒学习、原始记录和恢复。
- `backend.py`：六LC直接启动适配、CPU/CAT分配恢复、独立原生BE任务。
- `policy.py`：对冻结策略的适配；核心公式和控制器在`vendor`中逐字节复用，模型不重训。
- `audit.py`：原始perf、被读取的报告ID、移动μ/EIE/IIE/UCL、RF输入、资源计划、τ递推、原生BE完整工作量核验。
- `calibrate.py`：独立标定选档与P95；拒绝评价数据，要求两次不同种子均达既定标准。
- `import_existing_calibration.py`：核验先前移动参考回放与原始标定SHA，登记可复用条件，不因“缺registry文件”要求三应用重采。
- `analyze.py`：逐运行与同种子配对统计，图仅在显式`--figures`时生成。
- `sensitivity.py`：W、α、L、k、τ倍率的固定资源回放。
- `counter_sampling_replay.py`：旧5/8/10 PC及真实1/2秒采样记录按新公式重算；不凭抽帧伪造物理2秒采集，PC子集/间隔必须各自匹配独立标定，缺标定时不报告IIE报警成绩。
- `login_selection.py`：用户已选择按原流程补建Login IIE PC，包含独立训练采集计划、MI与RF排名交集、相关距离聚类、每簇最大重要性代表和仅Login的显式冻结入口。
- `supervise.py`：与明确启动的正式批次绑定的监督/恢复；用户选定默认每60分钟巡检，也支持手动选30分钟；等待进程退出事件，不再每秒轮询；仅预定义工程故障在完整恢复后最多重试2次，不修改算法或覆盖历史。
- `verify_offline.py`：本地测试、冻结文件与旧源码包身份、153次输入缺口和12个匹配profile设计；不连接服务器。

## 策略与计量

EIE/IIE仍按移动参考、逐项绝对值平均、直接除μ、零均值跳过；EIE的平滑W20/样本标准差/三次确认与RF联合规则不变。A独立实现。三应用系统初始τ沿用冻结数值；六LC检测若初始参考QPS/资源等条件改变，必须另有匹配标定，不能直接套系统τ。

动作后仅联合控制的真实资源动作进入0.5秒×10有效IIE样本学习，之后恢复1秒；EIE/A与参考仍按完整1秒处理。F不真正执行动作，因而没有虚构的动作后学习开销。参考报告记录ID、观测时间、发布时间和实际读取时间，避免按最终时间戳追认当时尚不可见的报告。

B单独评价EIE，不需要RF或实际资源动作。B使用原生BE循环提供30秒外压，到点停止 owned 容器；这是定时检测负载，不据此计算完整任务吞吐量。E使用一个完整任务正常退出，分别核验FM250,000交易、SC1,000,000点与聚类输出权重、FA500帧及完整有限值输出；单位分别transactions/s、points/s、frames/s。E要求BE实际运行覆盖QPS升高，否则保留为时序资格失败，不把提前结束的BE当作有效共置。

B对BE保留共享LLC可见性（BE为20路、LC为各自固定路数），用于外压检测；E为固定10核/20路预算的互补动态划分。两者职责不同，实际mask逐例记录，不把B当作资源效率比较。

F每例独立进程。记录runner与reaped CLI/perf子进程CPU、runner峰值RSS、算法及推理CPU；off也记录公共采集框架成本，配对比较差值，不把off强行置0。RSS采样在本地延迟数组分析前结束，避免分析内存污染。请求P99覆盖harness的全部测量请求（含建立参考的阶段，harness预热不在lats中）；不将其称作最后60秒的请求P99。周期指标可按明确时间窗口另算。

周期QoS统计采用实际有请求完成的报告，同时单列无完成请求的报告数量，不把空报告的0延迟当达标；完整请求P99仍使用全部测量请求，不据周期筛选删除请求。

## 当前输入与资格缺口

1. Login在现有原Fig.11及已搜索脚本中没有IIE PC集合；用户已明确按原流程补建。采集/筛选代码已提供，尚未采集并生成最终十项，因此`applications.json`暂为null，C/profile在进入硬件前明确报缺失，不拿EIE PC替代。
2. Masstree沿原Fig.11实际五项IIE PC，Specjbb沿原十项；三应用沿冻结特征。六LC已有启动脚本和可执行文件线索，不等于新适配的PMU、计数时钟和恢复资格已通过。
3. FA已从服务器读取到另一检查的16线程500帧native正常完成与输出验证记录，范围是socket1功能验证；不是本包在socket0共置的资格。新BE任务使用原镜像/二进制/输入，不覆盖原FA/SC/FM容器。
4. B的原请求档若不满足本应用QoS，以独立profile中不高于原档的最高合格档作为固定基线，实际档位写入resolved plan；没有合格档就停止该配置，不在正式BE结果上调参。
5. 六LC物理PC支持、baseline/τ匹配、原生资产、编译wrapper和本包技术资格是实际运行前的输入。`plan`显示阻塞项，不能将代码生成成功当作实验已就绪。

## 使用

本地完整项目中的无硬件检查（需要历史冻结快照与旧源码包，独立上传包不含这些历史资产）：

```powershell
python verify_offline.py
python run.py plan --registry existing_calibration_registry.json --out resolved_plan.json
```

服务器使用已有包含NumPy的实验Python，通过`LIAS_PYTHON`指定；不依赖系统Python已安装NumPy。新目录内显式准备已有原生资产与wrapper，不从网络拉镜像：

```bash
python3 run.py prepare-assets
python3 run.py preflight --stages E F --out preflight.json
```

独立标定的profile先技术验证再按两个正式标定种子采集。将其成功profile目录传给`calibrate.py`，得到registry；已有匹配标定可直接注册，不必重采。只有包含一个报告窗口、每次≥20有效样本/报告且每个重复≥95%周期达本应用QoS的最高已测档才产生τ。同一应用的baseline和profile须分别汇总；baseline不产生τ，不将两阶段的样本池混合。`pending_profile_matrix.json`提供六应用共12个待采设计，Login两例在新PC冻结后须重新生成，当前文件不是已经就绪的执行清单。

```bash
python3 calibrate.py PROFILE_REPEAT_1 PROFILE_REPEAT_2 --out registry.json
python3 run.py plan --registry registry.json --out resolved_plan.json
```

本地已核验旧独立原始记录并生成`existing_calibration_registry.json`，可复用三应用的原合格档/τ。B可据此选独立达标基线；C的20%起点分别为1200/260/1400，区别于旧标定参考起点600/200/1200，当前严格匹配检查会要求C另有合适profile，不把两种参考条件自动视为相同。registry可合并新的应用结果，但每应用身份和参考起点必须保留。

显式运行某阶段技术验收，实际参数与源码/模型/资产均记录。以下只是命令说明，本轮没有执行：

```bash
bash start.sh --stages E F --phase technical --out runs/technical_NEW
bash start.sh --stages E F --phase evaluation --qualification runs/technical_NEW/technical_qualification.json --out runs/evaluation_NEW
```

B/C还需传入`--registry registry.json`。正式入口要求技术资格覆盖对应组件、输入（资源、τ、请求轨迹等）、源码、模型和资产；联合控制技术批还要观察到各应用真实RF/动作/10个半秒样本链路。停止或失败时保持独占锁，等 owned worker清理后恢复PMU；保留失败记录，不静默重试。输出目录不可覆盖，续跑需明确列出尚未执行单元，当前脚本不会自动跳过失败运行。

分析：

```bash
python3 analyze.py runs/evaluation_NEW --out results.json
python3 sensitivity.py FIXED_RESOURCE_RUN --windows 10 20 30 --out window_replay.json
python3 counter_sampling_replay.py OLD_FIXED_RESOURCE_RUN --counts 5 8 10 --qos-ms 10 --physical-interval-ms 1000 --calibration-spec independent_windows.json --out pc_count_replay.json
```

`independent_windows.json`是列表，每项有`folder/qps/seed/begin_seconds/end_seconds`，来自独立标定运行并与被比较的物理间隔相同；单独1秒/2秒结果各自计算。2秒实验的20样本参考/UCL覆盖更长墙钟区间，属于明确的采样变体，不能改标为冻结的1秒在线协议。

## Login补建流程

原稿方法给出了“MI、窗口QoS监督重要性交集→相关距离聚类→每簇最大重要性代表”的流程，未给窗口长度、排名截断和聚类linkage的具体数值。本实现把这些写入可审阅的`selection_config.json`，默认5帧窗口/步长1、均值/方差/P25/P50/P75、MI/RF各前30、10簇、average linkage、RF100树/seed42；这些是实现参数，不冒称恢复了历史原值。

为复用既有资产，初始候选池显式采用其余五LC已有IIE PC的42项去重并集；在Login自己的请求分档数据上重新筛选，不沿用别人的排序或最终PC，不声称该候选池覆盖全平台最优集合。候选列表仍需真实PMU资格。实现要求每个训练向量的全部PC均有同步有效采集；若完整候选池未达运行比例/覆盖门槛，保留失败并重新讨论采集池或协议，不把分批不同运行拼成虚构同步向量。

```bash
python3 login_selection.py plan --events login_candidate_events.txt --out login_selection_matrix.json
python3 run.py run --resolved-input login_selection_matrix.json --phase technical --out runs/login_selection_technical_NEW
python3 run.py run --resolved-input login_selection_matrix.json --phase evaluation --qualification runs/login_selection_technical_NEW/technical_qualification.json --out runs/login_selection_NEW
python3 login_selection.py select --events login_candidate_events.txt --config selection_config.json --runs SELECTION_SEED_6801 SELECTION_SEED_6803 --out login_selection.json --freeze
```

选择只使用两个独立训练种子6801/6803，不使用后续检测种子6501/6503/6505；拒绝单一QoS标签、无效计数、窗口跨档、交集不足10项等情况，不自动改QoS、扩大截断或补零。输出完整排名、交集、聚类、原始来源SHA和十项结果。冻结后再对Login独立标定τ；不会重训任何在线四分类RF，也不会改其余应用或旧批次身份。

候选池/窗口模型选择及tau标定属于准备工作，单独计量，不计入153次正式评价。每次新PC发布都会改变输入身份，需重打源码包并为相关新批次做匹配技术资格。

旧B/I/C数据、策略冻结快照与论文正文未改。原外部PARTIES/CLITE/OLPart结果保留其实际版本身份；本包没有擅自新增外基线运行矩阵。

## 时长、监督与有限工程恢复（用户最新授权）

153次正式单元按名义测量加15秒预热共8.1375小时；当前技术组件完整覆盖51次、名义2.7125小时。Login训练、缺口profile、排队排空、BE排空、资产准备、审计和故障不在这两个加总中。工程排期建议预留14–20小时，这是预算估计，不是已观察到的完成时间。

用户明确希望定期检查，遇到工程问题及时修理并重新启动。这项授权将此前笼统的“不自动重试”限定为：**通过技术资格的正式批次，可以按下表有限恢复**；未知错误、实测结果和方法选择仍不自动改动。技术验收阶段的代码问题由当前任务诊断处理，不把未经资格的技术尝试当正式成绩重试。

| 情况 | 行为 |
|---|---|
| SSH断开、终端关闭，但服务器runner仍在运行 | 不重复启动；服务器监督与tmux继续运行，恢复连接后读取状态 |
| owned perf进程异常退出、Docker只读RPC/周期报告读取的临时超时 | 必须确认原worker已退出、文件/CPU/CAT已恢复、PMU已恢复、源码/输入不变；新目录保留原种子与设置，最多重试2次 |
| LC/BE性能差、RF错分类 | 作为真实结果保留，不重试 |
| 整例/BE截止超时、事件覆盖/PMU门槛不足、原生输出失败 | 保留现场并停批；不靠反复运行寻找可接受结果 |
| 输入/源码改变、资源恢复失败、不明异常、超过重试上限 | 停批并写needs_attention；需诊断及必要的新技术资格 |
| 需要改代码 | 监督脚本不会自行编辑代码；当前任务可定位工程问题，修复后以新源码身份重新验收，再续未完成单元；不擅改公式、PC、τ、QoS或压力强度 |

监督日志为`watch_status.json`、`watch_events.jsonl`、`completed_cases.json`、`failed_attempts.json`及独立segment日志；已完成且审核通过的单元不重跑。分析入口识别监督目录，将工程失败尝试清单与最终运行结果一起保留。

用户通知可以开始且必要资格通过后，在服务器tmux会话中运行：

```bash
python3 supervise.py --stages B C E F --registry registry.json --qualification technical_qualification.json --out runs/supervised_NEW --poll-seconds 3600 --max-retries 2
```

这是一条待启动命令，不是已经运行的定时任务。已通知可以开始的那次任务中继续检查关键事件，完成、失败和需要用户处理时再汇报。

用户最新频率要求以本段为准：选定常规巡检每60分钟一次，20小时约20次；手动改为`--poll-seconds 1800`则每30分钟一次，20小时约40次。异常退出可唤醒进程等待并进入既定恢复流程，不需要每分钟检查，也不影响实验自身1秒/0.5秒采样。当前仍待用户启动通知。
