# Modern baseline preparation

当前：OSML+、Orchid的本地决策适配与离线检查通过；目标服务器监测/闭环未验证。本轮没有服务器连接、写入、依赖安装、Docker/perf/pqos操作，也没有恢复已暂停的VII.E。

入口：

- `python check_osml_plus.py`：真实A/B/C权重、作者管理方法和资源边界检查。
- `python check_orchid.py`：作者双目标/Pareto/多版本逻辑9项检查。
- `python check_plugins.py`：公共输入接口与零硬件调用检查。
- `python replay_osml_plus.py trace.json --output decisions.json`。
- `python orchid_adapter.py orchid_synthetic_trace_input.json --output orchid_decisions.json`。

前两个检查中的输入均是明确标识的合成fixture；不能据其动作计算论文P99、QoS或吞吐量成绩。运行时依赖NumPy。OSML+读取导出的真实权重；重新导出才需要兼容checkpoint reader/protobuf及本地Torch，在线不需要TensorFlow。

选定OSML+源目录，不使用旧OSML。Orchid原链接重定向和两个源码commit、所有适配差异见68号及两份COMPATIBILITY.md。原upstream未修改。Orchid发布代码缺完整采集函数，接口要求真实18维上下文和明确的奖励来源，不能将缺失输入补零或称已通过硬件资格。

未来候选清单：Lias/PARTIES/CLITE/OSML+/Orchid，Orchid硬件资格通过后替换OLPart。设计矩阵45/135次只作候选，没有启动授权或排队任务。实际有待服务器空闲后进行技术接入。
