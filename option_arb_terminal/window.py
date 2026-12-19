"""策略终端主窗口：环境配置、组合控制与VeighNa标准交易监视器。"""

from __future__ import annotations
import json
import time
import uuid
from vnpy.trader.ui import QtCore, QtGui, QtWidgets
from vnpy.trader.ui import widget as widgets
from vnpy.trader.ui.widget import (
    OrderMonitor,
    TradeMonitor,
    PositionMonitor,
    AccountMonitor,
    BaseCell,
    LogMonitor,
)
from vnpy.trader.utility import TEMP_DIR
from .gateway import (
    EVENT_STATE,
    EVENT_DEFAULTS,
    EVENT_RESET,
    EVENT_RESULT,
    EVENT_CONNECTION,
)

# 同时使用文字方向和蓝/橙，避免依赖红绿色差辨认持仓。
widgets.COLOR_LONG = QtGui.QColor("#1676c9")
widgets.COLOR_SHORT = QtGui.QColor("#e69f00")


class CurrencyCell(BaseCell):
    """金额统一显示两位小数，源值仍保留在绑定对象中。"""

    def set_content(self, content, data):
        super().set_content(f"{content:,.2f}", data)


class MicrosecondCell(BaseCell):
    """历史事件显示交易所时间及微秒，避免掩盖0.5ms模拟延迟。"""

    def set_content(self, content, data):
        super().set_content(content.strftime("%H:%M:%S.%f") if content else "", data)
        self.setToolTip(content.isoformat() if content else "")


class StrategyOrderMonitor(OrderMonitor):
    headers = {key: dict(value) for key, value in OrderMonitor.headers.items()}
    headers["datetime"]["cell"] = MicrosecondCell


class StrategyTradeMonitor(TradeMonitor):
    headers = {key: dict(value) for key, value in TradeMonitor.headers.items()}
    headers["datetime"]["cell"] = MicrosecondCell


class StrategyPositionMonitor(PositionMonitor):
    # 协议没有提供逐合约冻结/昨仓/浮盈，不把默认零伪装成已核对数据。
    headers = {
        key: dict(value)
        for key, value in PositionMonitor.headers.items()
        if key not in ("yd_volume", "frozen", "pnl")
    }


class StrategyAccountMonitor(AccountMonitor):
    headers = {
        "accountid": {"display": "模拟账户", "cell": BaseCell, "update": False},
        "balance": {"display": "账户权益（元）", "cell": CurrencyCell, "update": True},
        "margin": {"display": "保证金（元）", "cell": CurrencyCell, "update": True},
        "frozen": {"display": "委托冻结（元）", "cell": CurrencyCell, "update": True},
        "available": {
            "display": "可用资金（元）",
            "cell": CurrencyCell,
            "update": True,
        },
        "interest": {"display": "累计利息（元）", "cell": CurrencyCell, "update": True},
        "fees": {"display": "手续费（元）", "cell": CurrencyCell, "update": True},
    }


class TerminalWindow(QtWidgets.QMainWindow):
    event_signal = QtCore.Signal(object)

    def __init__(self, main_engine, event_engine, connection=None):
        super().__init__()
        self.main_engine, self.event_engine = main_engine, event_engine
        self.gateway = main_engine.get_gateway("OPTION_ARB")
        self.connected = False
        self.item = None
        self.last_received = 0.0
        self.control_waiting = False
        self.reply_sequence = 0
        self.defaults = None
        self.editors = {}
        self.control_buttons = {}
        self.monitors = {}
        self.setWindowTitle("Option Arb · 策略终端 | 历史模拟")
        self.resize(1520, 960)
        self._build()
        self.event_signal.connect(self._event)
        for kind in (
            EVENT_STATE,
            EVENT_DEFAULTS,
            EVENT_RESET,
            EVENT_RESULT,
            EVENT_CONNECTION,
        ):
            event_engine.register(kind, self.event_signal.emit)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._availability)
        self.timer.start(250)
        if connection:
            self.url.setText(connection["url"])
            self.token.setText(connection["token"])
            QtCore.QTimer.singleShot(0, self.connect_service)

    def _build(self):
        outer = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(outer)
        title = QtWidgets.QLabel("OPTION ARB   期货期权组合策略")
        title.setStyleSheet("font-size:22px;font-weight:600;padding:8px")
        layout.addWidget(title)
        self.connection_status = QtWidgets.QLabel("未连接管理服务")
        self.connection_status.setWordWrap(True)
        layout.addWidget(self.connection_status)
        splitter = QtWidgets.QSplitter()
        layout.addWidget(splitter, 1)
        self.setCentralWidget(outer)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(340)
        scroll.setMaximumWidth(420)
        panel = QtWidgets.QWidget()
        left = QtWidgets.QVBoxLayout(panel)
        self._build_connection(left)
        self._build_configuration(left)
        left.addStretch()
        scroll.setWidget(panel)
        splitter.addWidget(scroll)

        right = QtWidgets.QWidget()
        view = QtWidgets.QVBoxLayout(right)
        self._build_controls(view)
        self._build_monitors(view)
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 1)

    def _build_connection(self, left):
        self.url = QtWidgets.QLineEdit("http://127.0.0.1:8787")
        self.url.setAccessibleName("管理服务地址")
        self.token = QtWidgets.QLineEdit()
        self.token.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.token.setAccessibleName("管理令牌")
        form = QtWidgets.QFormLayout()
        form.addRow("管理服务", self.url)
        form.addRow("管理令牌", self.token)
        left.addLayout(form)
        connections = QtWidgets.QHBoxLayout()
        for label, callback in [
            ("连接", self.connect_service),
            ("断开", self.disconnect_service),
        ]:
            button = QtWidgets.QPushButton(label)
            button.clicked.connect(callback)
            connections.addWidget(button)
        left.addLayout(connections)
        note = QtWidgets.QLabel("远程连接使用SSH隧道；断开终端不停止服务端策略。")
        note.setWordWrap(True)
        left.addWidget(note)

    def _build_configuration(self, left):
        left.addWidget(QtWidgets.QLabel("环境与运行配置"))
        config = QtWidgets.QFormLayout()
        self.mode = QtWidgets.QComboBox()
        self.mode.addItems(["历史模拟", "易达测试（尚未接入本终端）", "生产（未开放）"])
        self.mode.model().item(1).setEnabled(False)
        self.mode.model().item(2).setEnabled(False)
        config.addRow("运行环境", self.mode)
        config.addRow("行情通道", QtWidgets.QLabel("historical · 真实历史CSV"))
        config.addRow("交易通道", QtWidgets.QLabel("simulated · 独立模拟柜台"))
        fields = [
            ("account", "模拟账户"),
            ("start", "开始日期"),
            ("end", "结束日期"),
            ("initial_yuan", "本金（元）"),
            ("borrowed_yuan", "借款（元）"),
            ("rate_percent", "借贷年利率（%）"),
            ("open_points", "开仓点差"),
            ("exit_points", "平仓点差"),
            ("repair_points", "补齐点差"),
            ("depth", "盘口档数"),
            ("units", "最多组合份数"),
            ("latency_us", "下单延迟（微秒）"),
            ("loss_weight", "损失权重"),
            ("seed", "随机种子"),
            ("speed", "回放倍速（0=最快）"),
        ]
        for key, label in fields:
            editor = QtWidgets.QLineEdit()
            editor.setAccessibleName(label)
            editor.setObjectName(key)
            self.editors[key] = editor
            config.addRow(label, editor)
        self.start_paused = QtWidgets.QCheckBox("启动时暂停新开仓")
        self.start_paused.setChecked(True)
        self.breakpoint = QtWidgets.QCheckBox("首批报单后暂停历史时间")
        config.addRow(self.start_paused)
        config.addRow(self.breakpoint)
        left.addLayout(config)
        save = QtWidgets.QPushButton("保存环境草稿")
        save.clicked.connect(self.save_profile)
        left.addWidget(save)
        self.start_button = QtWidgets.QPushButton("启动历史策略")
        self.start_button.setStyleSheet(
            "background:#175f9e;color:white;padding:9px;font-weight:600"
        )
        self.start_button.clicked.connect(self.start_run)
        self.start_button.setEnabled(False)
        left.addWidget(self.start_button)
        self.dataset = QtWidgets.QLabel("等待服务提供可用数据与配置")
        self.dataset.setWordWrap(True)
        left.addWidget(self.dataset)

    def _build_controls(self, view):
        self.run_choice = QtWidgets.QComboBox()
        self.run_choice.setAccessibleName("运行记录")
        self.run_choice.activated.connect(self.select_run)
        view.addWidget(self.run_choice)
        self.runtime_status = QtWidgets.QLabel("尚无运行实例")
        self.runtime_status.setWordWrap(True)
        self.runtime_status.setStyleSheet(
            "font-size:15px;padding:6px;border:1px solid #53687e"
        )
        view.addWidget(self.runtime_status)
        row = QtWidgets.QHBoxLayout()
        actions = [
            ("pause", "暂停新开仓"),
            ("resume", "恢复新开仓"),
            ("cancel", "撤销在途委托"),
            ("exit", "平仓并核对"),
            ("pause_replay", "暂停历史时间"),
            ("resume_replay", "继续历史时间"),
        ]
        for action, label in actions:
            button = QtWidgets.QPushButton(label)
            button.setEnabled(False)
            button.clicked.connect(lambda checked=False, a=action: self.control(a))
            self.control_buttons[action] = button
            row.addWidget(button)
        view.addLayout(row)
        self.receipt = QtWidgets.QLabel("控制回执：尚无命令")
        self.receipt.setWordWrap(True)
        self.receipt.setStyleSheet("padding:8px;color:#e6b65e")
        view.addWidget(self.receipt)
        self.capital = QtWidgets.QLabel("账户权益 —    保证金 —    可用资金 —")
        self.capital.setWordWrap(True)
        self.capital.setStyleSheet("font-size:15px;padding:10px;background:#25364a")
        view.addWidget(self.capital)

    def _build_monitors(self, view):
        tabs = QtWidgets.QTabWidget()
        tabs.setAccessibleName("交易监视")
        for name, cls in [
            ("委托", StrategyOrderMonitor),
            ("成交", StrategyTradeMonitor),
            ("持仓", StrategyPositionMonitor),
            ("资金明细", StrategyAccountMonitor),
            ("日志", LogMonitor),
        ]:
            monitor = cls(self.main_engine, self.event_engine)
            monitor.verticalHeader().setDefaultSectionSize(29)
            monitor.setAccessibleName(name + "表")
            for column, key in enumerate(monitor.headers):
                width = (
                    170 if key in ("symbol", "datetime", "orderid", "tradeid") else 130
                )
                monitor.setColumnWidth(column, width)
            self.monitors[name] = monitor
            tabs.addTab(monitor, name)
        self.tabs = tabs
        view.addWidget(tabs, 1)
        self.audit = QtWidgets.QPlainTextEdit()
        self.audit.setReadOnly(True)
        self.audit.setMaximumBlockCount(500)
        self.audit.setMaximumHeight(140)
        self.audit.setAccessibleName("控制回执历史")
        view.addWidget(self.audit)
        view.addWidget(
            QtWidgets.QLabel(
                "成交为概率模型模拟结果；回放结束可能仍有持仓。按钮完成状态以核心独立核对为准。"
            )
        )

    def connect_service(self):
        try:
            self.gateway.connect(
                {"url": self.url.text().strip(), "token": self.token.text().strip()}
            )
        except Exception as error:
            self.message(str(error))

    def disconnect_service(self):
        self.gateway.close()
        self.connected = False
        self._availability()

    def profile(self):
        result = {key: editor.text().strip() for key, editor in self.editors.items()}
        result["speed"] = int(result["speed"])
        result.update(
            mode="historical",
            market_channel="historical",
            execution_channel="simulated",
            start_paused=self.start_paused.isChecked(),
            pause_on_order=self.breakpoint.isChecked(),
        )
        return result

    def save_profile(self):
        try:
            profile = self.profile()
            path = TEMP_DIR / "option-arb-profile.json"
            path.write_text(
                json.dumps(
                    {"url": self.url.text(), "profile": profile},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf8",
            )
            self.message("环境草稿已保存；未修改运行中实例，管理令牌未写入草稿")
        except Exception as error:
            self.message(str(error))

    def start_run(self):
        try:
            self.gateway.submit_task(
                "start", {"request_id": str(uuid.uuid4()), "profile": self.profile()}
            )
            self.message("已请求启动，等待服务校验实际配置")
            self.start_button.setEnabled(False)
        except Exception as error:
            self.message(str(error))

    def select_run(self):
        try:
            self.gateway.submit_task("select", self.run_choice.currentData())
        except Exception as error:
            self.message(str(error))

    def control(self, action):
        if not self.item or not self.item.get("snapshot"):
            return
        if action in ("cancel", "exit"):
            text = (
                "撤销当前组合的在途委托，并暂停新开仓。迟到成交仍可能产生持仓。"
                if action == "cancel"
                else "按后续有效历史盘口退出当前组合，并等待独立核对归零。不会假定全部立即成交。"
            )
            if (
                QtWidgets.QMessageBox.question(self, "确认组合操作", text)
                != QtWidgets.QMessageBox.StandardButton.Yes
            ):
                return
        snap = self.item["snapshot"]
        try:
            self.gateway.submit_task(
                "control",
                {
                    "request_id": str(uuid.uuid4()),
                    "run": self.item["id"],
                    "epoch": snap["epoch"],
                    "session": snap["session"],
                    "action": action,
                },
            )
            self.control_waiting = True
            self._availability()
            self.message("操作已排队；等待服务与核心回执")
        except Exception as error:
            self.message(str(error))

    def message(self, text):
        self.receipt.setText(text)
        self.audit.appendPlainText(text)

    def _event(self, event):
        data = event.data
        if event.type == EVENT_CONNECTION:
            self.connected = data["connected"]
            self.connection_status.setText(data["message"])
        elif event.type == EVENT_DEFAULTS:
            self.defaults = data
            values = dict(data["values"])
            saved = TEMP_DIR / "option-arb-profile.json"
            if saved.exists():
                try:
                    values.update(
                        json.loads(saved.read_text(encoding="utf8"))["profile"]
                    )
                except (ValueError, KeyError, OSError):
                    self.message("旧环境草稿无法读取，使用服务默认值")
            for key, editor in self.editors.items():
                editor.setText(str(values[key]))
            self.start_paused.setChecked(values["start_paused"])
            self.breakpoint.setChecked(values["pause_on_order"])
            self.dataset.setText(
                "数据："
                + data["dataset"]
                + "\n可用日期："
                + data["days"][0]
                + "—"
                + data["days"][-1]
                + "\n平仓规则：固定目标，不定时强平。"
            )
        elif event.type == EVENT_RESET:
            for monitor in self.monitors.values():
                monitor.setRowCount(0)
                monitor.cells.clear()
            self.item = None
            self.control_waiting = False
            self.reply_sequence = 0
            self.runtime_status.setText("正在同步运行状态，请等待核心快照")
            self.capital.setText("账户权益 —    保证金 —    可用资金 —")
        elif event.type == EVENT_RESULT:
            if data["status"] in ("completed", "rejected", "failed", "unknown"):
                self.control_waiting = False
                self.reply_sequence = max(self.reply_sequence, data.get("seq", 0))
            names = {
                "submitted": "已提交",
                "executing": "执行中",
                "completed": "已完成",
                "rejected": "已拒绝",
                "failed": "失败",
                "unknown": "未确认",
            }
            self.message(
                "控制 "
                + str(data.get("id", ""))
                + " "
                + names.get(data["status"], data["status"])
                + "："
                + data.get("message", "")
            )
        elif event.type == EVENT_STATE:
            self.last_received = time.monotonic()
            self.item = data["item"]
            items = [(r["id"], r["status"]) for r in data["runs"]]
            if getattr(self, "listed", None) != items:
                self.listed = items
                self.run_choice.blockSignals(True)
                self.run_choice.clear()
                for key, status in items:
                    self.run_choice.addItem(key + " | " + status, key)
                self.run_choice.blockSignals(False)
            index = self.run_choice.findData(data["selected"])
            if index >= 0:
                self.run_choice.setCurrentIndex(index)
            if self.item and self.item.get("snapshot"):
                s = self.item["snapshot"]
                clock = self.gateway.timestamp(s).strftime("%Y-%m-%d %H:%M:%S.%f")
                status = {
                    "running": "运行中",
                    "completed": "回放结束",
                    "failed": "失败",
                    "starting": "启动中",
                    "unknown": "待核对",
                }.get(self.item["status"], self.item["status"])
                self.runtime_status.setText(
                    f"历史模拟 | {self.item['account']} | {status} | {clock}\n"
                    f"新开仓：{'暂停' if s['paused'] else '启用'}    历史时间：{'暂停' if s['clock_paused'] else '推进'}    "
                    f"委托 {s['orders']} / 成交 {s['fills']} / 持仓组合 {s['active_combos']} / 对账 {s['reconciliations']}    门禁 {s['gate']}"
                )
                self.capital.setText(
                    f"权益 ¥{s['equity']:,.2f}    保证金 ¥{s['margin']:,.2f}    可用 ¥{s['available']:,.2f}\n"
                    f"冻结 ¥{s['frozen']:,.2f}    手续费 ¥{s['fees']:,.2f}    利息 ¥{s['interest']:,.2f}    压力可用 ¥{s['stress_available']:,.2f}"
                    + ("    估值含陈旧报价" if s["valuation_stale"] else "")
                )
        self._availability()

    def _availability(self):
        fresh = self.connected and time.monotonic() - self.last_received < 3
        running = (
            fresh
            and self.item
            and self.item["status"] == "running"
            and bool(self.item.get("snapshot"))
            and self.item.get("snapshot_age_s", 1e9) < 3
        )
        # 终态回执之后还需收到更新快照，避免用撤单前的旧状态继续操作。
        synchronized = running and self.item["snapshot"]["seq"] > self.reply_sequence
        for button in self.control_buttons.values():
            button.setEnabled(bool(synchronized and not self.control_waiting))
        active = any(
            status in ("starting", "running", "unknown")
            for _, status in getattr(self, "listed", [])
        )
        self.start_button.setEnabled(bool(fresh and self.defaults and not active))

    def closeEvent(self, event):
        if (
            QtWidgets.QMessageBox.question(
                self,
                "退出终端",
                "只断开管理界面，服务端策略继续运行；不会撤单或平仓。确认退出？",
            )
            != QtWidgets.QMessageBox.StandardButton.Yes
        ):
            event.ignore()
            return
        self.timer.stop()
        self.main_engine.close()
        event.accept()
