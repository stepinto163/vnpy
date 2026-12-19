# Option Arb Terminal

本仓是VeighNa社区版的个人定制分支，用于期货期权组合策略的桌面管理终端。已接入现有C++历史市场，可查看委托、成交、持仓、资金及执行组合控制；Windows经SSH管理Ubuntu历史进程的断连恢复已验证，尚未完成实盘验收。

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

当前已安装隔离依赖并运行原生桌面窗口，历史数据经C++策略与模拟市场产生真实回放事件。没有连接私人或生产柜台，未修改开平仓价格/概率算法；不能把历史验证当作实盘验收。

## 记录

[工作记录入口](docs/task-memos/INDEX.md)

## 安装与启动

Windows使用Python3.13，固定依赖文件来自已验证的隔离环境。保持上游vnpy源码不变，自有代码在option_arb_terminal目录。

```powershell
py -3.13 -m venv build/terminal-venv
./build/terminal-venv/Scripts/python.exe -m pip install -r requirements-terminal.lock.txt
./build/terminal-venv/Scripts/python.exe -m pip install --no-deps -e .
./build/terminal-venv/Scripts/python.exe run_option_arb.py
```

桌面连接独立管理服务；填写服务地址与管理令牌，或使用`--connection <本机连接JSON>`。配置草稿保存在build/terminal-state/.vntrader，不含令牌。关闭终端不停止服务端回放。

本轮WSL环境已建SSH回环端口2223、Linux管理端口8789、Windows转发8790。完整数据准备/编译/服务启动/隧道及故障边界见主项目`D:/workspace/personal/option-combo-arb/docs/veighna-terminal.md`。真实托管机房仍需单独验收。

## 结构与验证

- gateway.py：后台HTTP、断连识别、序号补齐、标准VeighNa事件映射；不在Qt线程等待网络。
- cache.py：切换运行/重建连接时清除本适配器的OMS缓存，避免旧仓位残留。
- window.py：环境草稿、启动、暂停、撤单、退出回执及VeighNa交易监视器；不实现第二套策略。
- tests/verify_remote_history.py：真实历史数据、Linux核心、SSH隧道、VeighNa缓存的一体化检查；会中断自己创建的测试隧道，需要端口空闲，不能与手工隧道并开。

```powershell
./build/terminal-venv/Scripts/python.exe tests/verify_remote_history.py --connection D:/workspace/personal/option-combo-arb/build/terminal-linux-validation/connection.local.json --ssh-key D:/workspace/personal/option-combo-arb/build/terminal-linux-validation/client_key --known-hosts D:/workspace/personal/option-combo-arb/build/terminal-linux-validation/known_hosts --evidence build/remote-history-check.json
```

命令针对当前WSL测试端口，测试密钥及行情不随仓库提供。支持暂停新开仓、首单观察断点、撤单、组合退出和独立归零；重复请求幂等，断线不重发未知控制。资金available采用核心字段，未提供的逐腿浮盈/昨仓/冻结不显示默认零。当前仅历史固定阈值IM/MO，不支持从本窗口切换易达/CTP实盘或编辑滚动规则。
