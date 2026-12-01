# perf收尾修复与显式续跑版本

日期：2026-11-03。v1目录和原始数据保持原样；新代码部署在/home/zhaoanbang/lias_revision/source_response_20261103_v2。

## 故障与修复

原批次run_20261103_He5w5lR8完成6次独立标定和5次有效对照；第6次eval_s401_q1800_cache在stop_perf向PID906437发送INT时返回1，随后主动停批。原代码先检查/proc再发送信号，目标在两步间退出会抛异常。这种收尾竞争由确定性测试覆盖；旧错误文本没有保留stderr，不能从归档逐字确认该次系统errno。

原normal_application_exit检查还同时要求failure为None，故perf收尾异常也让这个标志为false；原摘要没有单独保存应用/采样器退出码，不能把它直接解释成应用崩溃，也不将失败记录改为通过。

新增perf_lifecycle.py：在发送停止信号前核验perf进程名和完整输出路径参数；仅当进程确已消失、成为僵尸或发送时出现ProcessLookupError时，将其记为已结束。权限错误、身份不符和其他失败仍向上传播。使用实际退出码判断采样器是否正常；保存收尾事件。新的load_base只替换模块中的stop_perf函数，原collector_base.py字节不变。

run_response.py额外保存application_returncode、perf_returncode及错误阶段/stderr；分开判断应用退出和驱动异常，整体仍要求两者都通过。连续确认、阈值、采样、请求预算、压力时序、工作线程、资源和质量边界不变。

## 标定与续跑规则

protocol.json、metrics.py、perf_frames.py、collector_base.py、freeze_threshold.py与v1逐字节相同。续跑器只接受指定原批次及已知旧驱动哈希，核对原标定文件、τ来源、24项设计和所有已完成二进制身份。数值τ保持1.2660074623438902，保留原始τ文件；另存带旧/新身份和操作性修复说明的tau_reused_v2.json，不根据已有对照结果重新调参。

repair_plan.json明确保留5个通过项，对唯一已审阅的收尾失败项及18个未执行项安排19次采集，顺序沿用原设计。遇到其他失败、身份变化或进度不符则拒绝续跑。原始失败不覆盖，不自动改为通过。新旧数据分别保存；完成后复制成24项完整有效视图，并通过provenance.json与CSV的acquisition_segment标明两段采集及保留的原技术失败。总尝试数为原6＋新19＝25项对照尝试，不声称连续24次全通过。

resume_last.sh仅启动续跑，不重做标定；源码/短检查身份和计划在启动前再次校验。结束后独立检查资源与原始源码，随后分析完整视图。任何新技术错误都停止，不自动再试。

## 验证范围

check_lifecycle.py覆盖：不存在、僵尸、检查后退出、拒绝权限错误、拒绝无关进程、拒绝其他输出文件的采样器、保存已结束进程退出码。原指标和设计/标定负例检查继续通过；check_resume_guards.py确认改动条件或未经批准的源身份在输出目录/资源操作前被拒绝。缓存压力实际短试跑通过，应用退出码0、perf退出码−2，二进制19800条精确相等，恢复独立核验通过。长续跑仍由用户启动，不把就绪状态当作19次已完成。用status.sh查看新目录的19次采集进度，原v1状态继续保留STOPPED。

分析采用 norman-paper-reading 技能｜作者：N同学｜小红书：N同学｜B站/抖音：耐心的N同学  
Analysis performed using the norman-paper-reading skill | Author: N同学 | Xiaohongshu: N同学 | Bilibili/Douyin: 耐心的N同学
