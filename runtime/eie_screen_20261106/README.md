# EIE已有数据离线筛选

本地项目工具，读取项目revision准备目录中的既有归档；不连接SSH、不访问Docker/PMU、不改变CPU/LLC，不执行新基准。服务器源码仓库中的同步副本用于版本管理，不是新的在线实验入口。

plan.json、extension_plan.json、final_plan.json分别保存原始子集/整体比例筛选、既有22项比例诊断及小组合、最终候选和2×2解释性消融。逐阶段保留原数据角色，不将已查看结果称为盲测或独立确认。

依次运行screen.py、extend.py、finalize.py，均拒绝已有输出目录。已生成的本地结果分别在revision准备/source/20261106_EIE离线筛选/screen_v1、extension_v1、final_v1；不要覆盖它们。各程序的--help给出必需参数，首次筛选和扩展均使用--out，最后用--source指向三阶段父目录及--out指向新目录。

45次既有采集中，24次旧固定来源＋12次新固定资源承担主要开发比较，9次B/I/C在首次资源动作后截断，仅作原公式与动作前诊断。144个输入文件留SHA，4044个保存公式帧核对通过，完整候选、逐事件、42个比例诊断、原22项响应及原生规则均保留。比例不变合成用例核验归一化与原生单位/floor语义。

首选下一轮候选是resource_stalls.any、cycle_activity.stalls_l1d_miss按同帧instructions归一化；各自20帧基线、alpha0.3、raw-window20的core UCL及k3规则保持一致。新UCL数值不是复用原版那一条线。当前仍有CPU覆盖与内部饱和交叉响应需要验证，没有发布生产替换或24次新验证的运行资格。

完整结果、图及下一轮方案在本地项目revision准备/14_EIE离线筛选与下一轮来源验证_20261106.md。旧运行源码、IIE、RF模型及动作映射、原始数据均保持不变。

补充audit_selected.py独立用NumPy重建四组合，11592条观察及114个实际边沿核对/导出通过；结果在independent_audit_v1。144输入已与远端保存副本核对一致。
