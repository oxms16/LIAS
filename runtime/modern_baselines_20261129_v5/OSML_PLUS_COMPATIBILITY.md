# OSML+ 本地适配记录

来源：Sys-Inventor-Lab/AI4System-OSML，commit `bd0eaa480a6a8bb67100f479dbd612fd5d0ce189`，仅使用 `OSML+_on_server_with_Intel_Xeon_E5_2697_v4`。没有用 `OSML_on_server...` 旧版目录替代。

## 已实际运行的部分

- 读取作者A/B/C三个真实checkpoint；A为12→32→64→32→4，B为14→32→64→32→1，C actor为8→32→64→32→5。
- `export_osml_plus.py`从原TensorFlow checkpoint提取真实变量，解析其原MetaGraphDef中的推理子图，与NumPy运行结果逐项核对；又与独立PyTorch CPU前向比较64组输入。三个模型原图子图检查最大差均为0；PyTorch/NumPy最大差分别约3.05e-5/7.63e-6/1.19e-7。
- 本轮不是运行了完整TensorFlow框架：本地TensorFlow大包下载未完成，已停止该可选安装；实际采用只读纯Python checkpoint reader、原计算图解释器和PyTorch交叉检查。`identity.json`明确记录验证后端，未把它标为TensorFlow原框架验证。
- 推理运行时仅需NumPy，checkpoint转换工具不是在线依赖。导出文件SHA在 `osml_plus_models/identity.json`；缺文件或SHA不符则拒绝运行，不回退随机权重。
- 调用作者原 `use_model_A/use_model_B/use_model_C/adjust_using_model_B/get_normalized_features/model_C_reward` 方法；以AST只提取方法定义，避免导入原program_mgr顶层创建模型、启动监测和写日志的副作用。
- `check_osml_plus.py`用明确标识的合成输入执行A初始化、C动作选择及B预测；检查资源界限和输入缺失拒绝。测试不是新实测、分类准确率或性能结论。

## 评价适配范围

1. 当前为**OSML+ 单LC、CPU/LLC、预训练冻结评价适配版**。作者E5 v4分支自身 `MBA_SUPPORT=False`，保留该CPU/LLC动作空间；并非从Gold平台版移除MBA。
2. 作者manager构造函数提供training参数，本适配显式采用evaluation/frozen权重，不在评价请求上训练C、写训练CSV或重估A/B。未声称复现了默认入口training=True的全部在线DDPG学习。
3. 保留作者C actor在choose_action路径中的Normal(softmax输出,0.6)随机探索，以独立固定种子保证可追溯；未改成挑效果差或好的动作。
4. 原三个隐藏线性层在actor代码中没有ReLU，转换按原图保留；A/B保留三层ReLU。原归一化常数从所选OSML+分支configs.py原样提取，不按本项目结果重选。
5. 管理预算统一为LC最多6核12路，实际总预算10核20路、BE保留剩余；实际MiB/LLC路必须由目标机器提供 `mb_per_way`。不能沿用作者机器2.25MiB/路，也不把MiB数当路数直接输入。单LC情况下没有第二个LC可被剥夺，不虚构受害应用。
6. 历史延迟长度保留5；QoS判定与under/over provision条件对应作者实现。当前组件以调用者提供的观测推进历史；真实采样周期需硬件接入时按作者0.1秒监测/调度、0.5秒延迟更新要求核对，不能把1秒旧采集改名为100ms。
7. 保留模型跨平台身份：原权重在作者E5-2697v4训练，未在本机迁移训练。没有声称源平台成绩可直接迁移到本机。

## 硬件接入需要的真实观测

必须提供A_FEATURES全部12项：CPU_Utilization、Frequency、IPC、Misses、MBL、Virt_Memory、Res_Memory、Allocated_Cache、Allocated_Core，以及邻居MBL_N/Allocated_Cache_N/Allocated_Core_N；另有当前P99、真实配置、唯一采样ID与来源。QoS状态使用当前目标与真实历史计算。

这些数不能由旧IIE/RF十项向量代填。特别是MBL应来自真实本地带宽计量，Misses应核对作者pqos显示的千次量级和采样区间，内存字段对应原top解析口径；不能因变量名看似字节就擅改数量级。邻居不存在时可以记录已确认的无邻居0值，不能把缺采集当无邻居。实际频率、内存与RDT监测尚待空闲服务器技术检查。

公开原入口会自动docker、pqos、taskset、重置和启动应用；本轮没有执行。服务器当前其他实验和已暂停VII.E均未改动。

## 本地命令

```powershell
python check_osml_plus.py
python replay_osml_plus.py trace.json --output decisions.json
```

trace.json根含 `settings:{seed,mb_per_way,qos_ms}` 与 `observations` 列表；每项参数为 `features,p99_ms,cores,ways,sample_id,provenance`。每项features包含上述12项；cores/ways必须与实测配置一致。输入来自其他控制器时只可作离线动作诊断，不能据此产生OSML+闭环P99。
