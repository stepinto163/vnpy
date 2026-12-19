"""历史账户收益展示；只使用所选运行的资金口径，不读取待启动配置。"""

from decimal import Decimal, InvalidOperation
from vnpy.trader.ui import QtWidgets


def profit_breakdown(item):
    """历史账户无出入金：权益差额含浮盈亏；借入本金已在期初资金中。"""
    if not item or item.get("profile", {}).get("mode") != "historical":
        return None
    snapshot = item.get("snapshot", {})
    if snapshot.get("funds_valid") is False:
        return None
    try:
        initial = Decimal(str(item["profile"]["initial_yuan"]))
        values = {
            key: Decimal(str(snapshot[key]))
            for key in ("equity", "gross", "fees", "interest")
        }
        if (
            initial <= 0
            or not initial.is_finite()
            or not all(x.is_finite() for x in values.values())
        ):
            return None
    except (KeyError, InvalidOperation, TypeError, ValueError):
        return None
    # 费用和利息已经进入权益，净收益不能再重复扣一次；保证金占用不是费用。
    net = values["equity"] - initial
    realized_net = values["gross"] - values["fees"] - values["interest"]
    return dict(
        initial=initial,
        net=net,
        realized=values["gross"],
        unrealized=net - realized_net,
        fees=values["fees"],
        interest=values["interest"],
        realized_net=realized_net,
        return_percent=net / initial * 100,
    )


class ProfitSummary(QtWidgets.QGroupBox):
    """收益固定显示在交易表上方；符号和文字同时表达盈亏，兼顾色弱。"""

    def __init__(self):
        super().__init__("收益概览")
        self.setAccessibleName("收益概览")
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        self.period = QtWidgets.QLabel()
        self.period.setWordWrap(True)
        self.headline = QtWidgets.QLabel()
        self.headline.setWordWrap(True)
        self.headline.setAccessibleName("扣费扣息总盈亏")
        layout.addWidget(self.period)
        layout.addWidget(self.headline)
        grid = QtWidgets.QGridLayout()
        self.fields = {}
        for index, (key, title) in enumerate(
            (
                ("realized", "已实现毛盈亏"),
                ("unrealized", "浮动盈亏"),
                ("return_percent", "账户收益率"),
                ("fees", "累计手续费"),
                ("interest", "累计利息"),
                ("realized_net", "不含浮盈亏净损益"),
            )
        ):
            label = QtWidgets.QLabel()
            label.setWordWrap(True)
            label.setAccessibleName(title)
            self.fields[key] = (title, label)
            grid.addWidget(label, index // 3, index % 3)
        for column in range(3):
            grid.setColumnStretch(column, 1)
        layout.addLayout(grid)
        self.note = QtWidgets.QLabel()
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color:#c4ced8;font-size:12px")
        layout.addWidget(self.note)
        self.setStyleSheet(
            "QGroupBox {border:1px solid #526779;border-radius:5px;margin-top:8px;padding-top:6px;} QGroupBox::title {subcontrol-origin:margin;left:10px;}"
        )
        self.reset()

    def reset(self):
        self.period.setText("等待所选运行的账户数据")
        self.headline.setText("总盈亏 —")
        self.headline.setStyleSheet("font-size:22px;font-weight:600")
        for title, label in self.fields.values():
            label.setText(title + "：—")
        self.note.setText("总盈亏包含浮动盈亏，并已扣除手续费和利息。")

    def update_run(self, item, clock):
        values = profit_breakdown(item)
        if values is None:
            self.reset()
            if item and item.get("profile", {}).get("mode") == "yd_test_execution":
                self.period.setText("易达公共测试 · 共享账户")
                self.note.setText(
                    "尚无本策略独立盈亏数据；不将共享账户权益变化归为本策略收益。"
                )
            return
        start = str(item["profile"]["start"])
        start = f"{start[:4]}-{start[4:6]}-{start[6:8]}"
        snapshot = item["snapshot"]
        stale = bool(snapshot.get("valuation_stale", True))
        self.period.setText(
            f"累计区间：{start} → {clock}  |  期初资金 ¥{values['initial']:,.2f}"
        )
        sign = "盈利" if values["net"] > 0 else "亏损" if values["net"] < 0 else "持平"
        self.headline.setText(
            f"累计净收益  {values['net']:+,.2f} 元 · {sign}"
            + (" · 估值待更新" if stale else "")
        )
        color = "#79c0ff" if values["net"] >= 0 else "#f5bd63"
        self.headline.setStyleSheet(f"font-size:22px;font-weight:600;color:{color}")
        for key, (title, label) in self.fields.items():
            value = values[key]
            if key == "return_percent":
                text = f"{value:+.4f}%"
            elif key in ("fees", "interest"):
                text = f"{value:,.2f} 元"
            else:
                text = f"{value:+,.2f} 元"
            label.setText(title + "：" + text)
        self.note.setText(
            "净收益＝已实现毛盈亏＋浮动盈亏−手续费−利息；收益率分母为期初资金（含借款）。"
            + (
                " 报价陈旧，含浮盈亏结果暂供参考。"
                if stale
                else " 浮盈亏为持仓估值，未兑现。"
            )
        )
        self.fields["realized_net"][1].setToolTip(
            "已实现毛盈亏减本次运行全部手续费和利息；包含尚未平仓部分已经发生的费用。"
        )
        self.fields["realized"][1].setToolTip(
            "所有已成交平仓部分的毛盈亏，含组合部分平仓；不是仅统计整组归零。"
        )
