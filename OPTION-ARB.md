# Option Arb Terminal

本仓是VeighNa社区版的个人定制分支，用于期货期权组合策略的桌面管理终端。当前仅完成源码基线与接入设计，尚未实现自有桌面集成或完成实盘验收。

## 仓库与基线

- 个人fork：https://github.com/stepinto163/vnpy
- 上游：https://github.com/vnpy/vnpy
- 本地目录：D:/workspace/personal/option-arb-terminal
- 定制分支：codex/option-arb-terminal
- 当前上游基线：45710294136b82e006475ec0c245105a7655b3de
- 旧master保留在59d85726，不覆盖、不强推。
- C++策略仓库：https://github.com/stepinto163/option-combo-arb
- 本地完整接入评估：D:/workspace/personal/option-combo-arb/docs/design/veighna-terminal-assessment.md

保留上游README、许可证、版权及提交历史。终端界面可直接定制；业务适配集中于独立模块，避免修改无关网关、应用及上游公共接口。包名vnpy暂不全库改名。

## 产品结构

Windows桌面终端管理Linux上的现有C++策略：

1. 环境与账号：历史回放、公共测试、生产档案；行情和交易通道分别选择；保存草稿、校验和生效版本明确。
2. 策略管理：组合、品种、行权价、动态开平阈值、暂停新开仓、撤单、组合退出及执行回执。
3. 交易监视：复用VeighNa委托、成交、行情、持仓和日志组件，数据来自核心事件与独立核对。
4. 资金风险：权益、保证金、权利金、冻结、可用、利息、压力资金及报价有效性；保留真实柜台值与策略估值口径。
5. 历史研究：连接现有历史市场运行器，展示完整报单、成交、资金和对账，不另写一套交易逻辑。

自动行情→决策→报单→成交链路留在C++进程。终端不另开同账号交易通道绕过账本；界面关闭不发撤平指令，也不停止服务器上的策略。已有Web工作台保留为研究与控制原型。

## 实施与验证

先固定Python/GUI依赖，启动原生桌面窗口与自有应用；再用已有真实CSV贯穿核心事件、桌面显示和控制回执。随后验证Windows→Linux远程、断线重连、事件缺口、过期命令和易达公共环境。CTP、股指三腿真实对账及生产恢复分别验收。

当前未安装依赖、未运行VeighNa、未连接柜台，也未修改三腿策略算法。不要将源码fork或此前C++测试结果当作桌面端到端通过。

## 记录

[工作记录入口](docs/task-memos/INDEX.md)
