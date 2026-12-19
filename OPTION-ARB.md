# Option Arb Terminal

本仓是VeighNa社区版的个人定制分支，用于期货期权组合策略的桌面管理终端。已接入现有C++历史市场，可查看委托、成交、持仓、资金及执行组合控制；Windows经SSH管理Ubuntu历史及易达公共测试，已验证远程报撤开平、资金和带仓关闭重连；私人实盘仍另验。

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

1. 环境与账号：历史回放、公共测试、生产档案；行情和交易通道分别选择；保存配置，区分下次启动参数与当前运行。
2. 策略管理：组合、品种、行权价、动态开平阈值、暂停策略（观察模式）、撤单、组合退出及执行回执。
3. 交易监视：复用VeighNa委托、成交、行情、持仓和日志组件，数据来自核心事件与独立核对。
4. 资金风险：权益、保证金、权利金、冻结、可用、利息、压力资金及报价有效性；保留真实柜台值与策略估值口径。
5. 历史研究：连接现有历史市场运行器，展示完整报单、成交、资金和对账，不另写一套交易逻辑。

自动行情→决策→报单→成交链路留在C++进程。终端不另开同账号交易通道绕过账本；界面关闭不发撤平指令，也不停止服务器上的策略。已有Web工作台保留为研究与控制原型。

## 实施与验证

先固定Python/GUI依赖，启动原生桌面窗口与自有应用；再用已有真实CSV贯穿核心事件、桌面显示和控制回执。已验证Windows→Linux远程、断线重连、过期命令和易达公共执行环境。CTP、股指三腿真实对账及生产恢复分别验收。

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

桌面连接独立管理服务；填写服务地址与管理令牌，或使用`--connection <本机连接JSON>`。配置保存在build/terminal-state/.vntrader，不含令牌。关闭终端不停止服务端回放。

本轮WSL环境已建SSH回环端口2223、Linux管理端口8789、Windows转发8790。完整数据准备/编译/服务启动/隧道及故障边界见主项目`D:/workspace/personal/option-combo-arb/docs/veighna-terminal.md`。真实托管机房仍需单独验收。

## 结构与验证

- gateway.py：后台HTTP、断连识别、序号补齐、标准VeighNa事件映射；不在Qt线程等待网络。
- cache.py：切换运行/重建连接时清除本适配器的OMS缓存，避免旧仓位残留。
- window.py：配置、启动、暂停、撤单、退出回执及VeighNa交易监视器；不实现第二套策略。
- tests/verify_remote_history.py：真实历史数据、Linux核心、SSH隧道、VeighNa缓存的一体化检查；会中断自己创建的测试隧道，测试专用Windows转发端口8791需空闲，不中断手工8790隧道。

```powershell
./build/terminal-venv/Scripts/python.exe tests/verify_remote_history.py --connection D:/workspace/personal/option-combo-arb/build/terminal-linux-validation/connection.local.json --ssh-key D:/workspace/personal/option-combo-arb/build/terminal-linux-validation/client_key --known-hosts D:/workspace/personal/option-combo-arb/build/terminal-linux-validation/known_hosts --evidence build/remote-history-check.json
```

命令针对当前WSL测试端口，测试密钥及行情不随仓库提供。支持暂停策略（观察模式）、运行中倍速、撤单、组合退出和独立归零；重复请求幂等，断线不重发未知控制。资金available采用核心字段，未提供的逐腿浮盈/昨仓/冻结不显示默认零。支持历史固定阈值IM/MO与易达供应商公共测试切换；私人/生产CTP或易达账户及滚动规则编辑尚未开放。


## 易达公共测试使用

Linux管理服务增加`--yd-template /home/loongx/option-arb-lab/yd-public.local.ini`；SDK与公共授权资料留服务器。已有WSL服务已启用。账户不是用户私人账户；本次公共环境仅SHFE/INE，无IF/IO、IH/HO、IM/MO，因此使用cu2701单手验收执行链路。

界面选择“易达公共测试” → “连接易达测试” → 初始化和独立对账就绪 → “继续测试”（被动挂单） → “撤销委托” → “继续测试”（买开） → “全部平仓”。运行最长5—120秒可配置，到期自动清理；挂单最长30秒、撤单后独立等待8秒。该流程是通讯验收，不是股指套利策略收益测试。

历史参数在易达模式隐藏；切回历史后恢复。配置只影响下一次启动，不修改现有运行。资金取易达独立账户视图；共享账户总保证金不等于本次合约保证金，cu2701归零后总保证金仍可非零。未提供的冻结、借贷利息、压力可用显示“—”。完整启动、字段和恢复说明：主项目`docs/veighna-terminal.md`。

```powershell
./build/terminal-venv/Scripts/python.exe tests/verify_remote_yd.py --connection D:/workspace/personal/option-combo-arb/build/terminal-linux-validation/connection.local.json --evidence build/remote-yd-check.json --execute-public-test
```

已有SSH隧道且无其他活动运行时执行；会向公共测试柜台发单。加`--timeout-cleanup`复验30秒挂单自动撤单归零。正常测试使用真实VeighNa MainEngine/EventEngine，带仓重建终端、验证PID不变、成交去重和账户缓存，不手工补上游字段。真实可见窗口亦已逐步完成3报1撤2成交与归零。

## 回测和策略控制（2026-12-19修订）

选择历史回放、设置参数，点击**开始回测**即可连续运行；不再有启动暂停或首批报单断点勾选项。旧保存配置中的暂停选项自动忽略，服务拒绝旧客户端显式开启这两个选项。

- **保存配置**：下次启动时使用，不修改运行中参数。启动和保存按钮固定在左侧底部。
- **暂停策略**：进入观察模式，停止自动开仓、补腿、撤单和平仓；行情、已有委托回报、持仓、资金、对账继续。未成交委托仍可能成交。
- **继续策略**：基于当前状态继续，不重置回测、不重发已成交订单，原有风控和期限仍适用。
- **撤销委托**：进入观察模式，撤本次运行全部在途；不等于平仓。
- **全部平仓**：进入观察模式，人工执行本次运行的全部持仓退出；独立对账后才显示完成。
- **回放速度／应用倍速**：1×原速、0.1×慢放、600×快放、0最快；顶部“当前”显示实际生效值。只改变观察速度，不改变模拟延迟和成交概率。

回放时钟冻结不作为日常按钮。生产行情不能由终端暂停。观察模式停止策略自己的自动风险减仓，资金风险仍显示；柜台／交易所风控不受影响。易达公共通讯测试到期清理仍执行，界面使用“暂停测试／继续测试”，不把cu2701单手验收冒充股指策略。

正常回测与代码断点调试分开，流程参考VeighNa官方CTA回测／策略管理及LEAN显式调试，来源和行为边界见主项目`docs/veighna-terminal.md`。本轮不修改原策略价差、手续费、延迟或概率模型。

## 日志与多日回测（2026-12-19）

日志表现在接收核心真实的委托、成交、交易日、持仓承接、对账、策略状态和运行结果；管理连接用当前时间，历史事件用交易日时间。日志最多显示最近5,000条，完整事件留服务端；切换运行清空旧数据，重连补齐且不重复成交。时间列包含完整日期，防止跨日同一时刻混淆。

现有Ubuntu服务已准备2026-05-11—05-15五日、205 CSV、4,609,652行。界面选择历史回放，开始日期`20260511`、结束日期`20260515`，速度`600`或`0`（最快），点击开始回测。程序自动跨日，未平仓与累计利息承接，不每日重置账户。已保存当前桌面五日配置；更长范围需先在服务器准备数据并更新模板，步骤见主项目`docs/veighna-terminal.md`。不同到期月份不自动换月。

真实多日Qt端到端检查（使用已有SSH隧道；无其他运行时执行）：

```powershell
./build/terminal-venv/Scripts/python.exe tests/verify_multiday_terminal.py --connection D:/workspace/personal/option-combo-arb/build/terminal-linux-validation/connection.local.json --evidence build/multiday-terminal-verified.json
```

脚本从界面启动实际Linux五日回测，核对源事件、VeighNa缓存、Qt资金/委托/成交/日志表、跨日仓位一致及重连。离屏测试校验控件内容；可见字体和操作另由真实桌面验收。本次38委托/40成交/18次核对/末仓1组，147条日志，非收益策略优化。

## 收益概览

交易表上方固定显示本次运行从起始日期到当前历史时刻的累计结果：净收益、账户收益率、已实现毛盈亏、浮动盈亏、累计手续费、累计利息，以及不含浮盈亏净损益。正负号和盈利/亏损文字同时显示，不依赖红绿颜色。读取所选运行的实际初始资金和核心快照，修改左侧下次启动配置不会改变已有结果。

历史账户没有中途出入金，计算为：

- 累计净收益（含浮盈亏，已扣费息）＝当前权益−期初资金。
- 不含浮盈亏净损益＝已实现毛盈亏−本次累计手续费−累计利息。
- 浮动盈亏＝累计净收益−不含浮盈亏净损益。
- 账户收益率＝累计净收益÷期初资金；分母包含借款，不当作自有资本回报率。

已实现毛盈亏包含部分平仓已成交部分；不含浮盈亏净损益扣除本次全部已发生费用，含未平仓的开仓费用。浮盈亏是核心持仓估值，不能保证按估值价格平仓。估值陈旧时明确标记；缺失数据显示—，不补零。保证金和冻结资金是占用，不作为费用再次扣除。

易达公共账户共享，现有协议不提供本策略独立收益基线和损益归属，因此收益概览显示—及原因；不以整个共享账户的权益变化推算本策略盈利。该范围不同于历史独立模拟账户。


## 停止当前回测并从头重跑

1. 运行记录选中当前历史回测，点击左下角 **停止回测**。启动中、正常运行和慢速回放均可操作。
2. 等待状态变为 **已停止（部分回测）**。停止推进历史行情，保留截止时刻的委托、成交、持仓、资金及盈亏；未平仓不会被自动平掉。结果只覆盖已处理时段，不能作为完整配置区间的收益。
3. 按需修改左侧日期、初始资金、策略参数或倍速，点击 **重新回测**。新建独立运行，行情从起始日期开始，模拟账户、持仓、委托、手续费及利息重新初始化；旧运行仍可在运行记录中查看。无需先手工清空或删除结果。

“暂停策略”只是进入观察模式，行情和已有订单处理继续；“继续策略”接着当前状态运行。关闭终端也不停止服务端。停止回测后不能接着原轮继续，应重新回测。

停止仅限历史环境，不提供通过此按钮终止易达或生产进程的能力。收尾异常或超过30秒时会显示失败并保留部分结果，不冒充已正常停止。加载当日CSV期间可能需等待加载结束才响应。`inputs.csv`/`rows`仍表示已加载输入文件行数，实际推进范围以停止时刻、`batches`和事件流为准。

验收脚本（已启动Ubuntu服务与SSH隧道，且没有其他活动运行）：

```powershell
./build/terminal-venv/Scripts/python.exe tests/verify_replay_stop.py --connection D:/workspace/personal/option-combo-arb/build/terminal-linux-validation/connection.local.json --evidence build/replay-stop-verified.json
```

脚本在终端仓库执行；核对真实核心事件→管理接口→VeighNa缓存→Qt表格，覆盖持仓停止、0.1倍速停止、重跑空账户、旧请求隔离、自然结束、启动即停和易达环境拒绝。不会发出新的柜台交易。
