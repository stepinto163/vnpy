"""从核心已有事件生成业务日志；不按报价逐点打印，不改变交易链路。"""

from datetime import datetime, timezone, timedelta
from vnpy.trader.object import LogData


class BusinessLog:
    def __init__(self, gateway):
        self.gateway = gateway
        self.snapshot = {}
        self.status = None

    def emit(self, message, event=None):
        log = LogData(msg=message, gateway_name=self.gateway.gateway_name)
        if event and ("wall_ms" in event or event.get("day")):
            log.time = self.gateway.timestamp(event)
        else:
            log.time = datetime.now(timezone(timedelta(hours=8)))
        self.gateway.on_log(log)

    def lifecycle(self, item):
        status = item["status"]
        if status == self.status:
            return
        self.status = status
        label = {
            "starting": "启动中",
            "running": "运行中",
            "completed": "进程正常结束",
            "stopping": "正在停止回测并保存结果",
            "stopped": "回测已停止（部分结果）；原持仓和委托保留",
            "failed": "运行失败",
            "unknown": "运行状态待核查",
        }.get(status, status)
        # 管理时间与历史交易时间分别标记，结束不表示持仓已清空。
        self.emit(f"[管理] {item['id']} · {label}")
        if status == "failed":
            self.emit(
                "[管理] 请核查服务端本次运行的 core.log；退出码 "
                + str(item.get("exit_code", "未知"))
            )

    def apply(self, event, item):
        kind = event["type"]
        prefix = (
            "[历史行情] " if item["profile"]["mode"] == "historical" else "[柜台观察] "
        )
        if kind == "hello":
            self.emit("[管理] 已接入核心事件流 · " + item["id"])
        elif kind in ("order", "trade"):
            symbol = self.gateway.contracts[event["instrument"]]["symbol"]
            side = "买" if event["side"] == 0 else "卖"
            offset = ["开仓", "平今", "平昨"][event["offset"]]
            identity = event["session"] + "." + event["reference"]
            detail = f"{symbol} {side}{offset} {event['quantity']}手 @ {event['price']:g} · 委托 {identity}"
            if kind == "order":
                states = [
                    "待提交",
                    "未成交",
                    "部分成交",
                    "全部成交",
                    "已撤销",
                    "已拒绝",
                    "状态待确认",
                ]
                message = f"委托{states[event['state']]} · {detail} · 已成交{event['filled']}手"
            else:
                message = f"成交 · {detail} · 成交号 {event['trade_id']}"
            self.emit(prefix + message, event)
        elif kind == "snapshot":
            self._snapshot(event, prefix)
        elif kind == "reply":
            self.emit(
                "[管理] 控制 "
                + event["id"]
                + " · "
                + event["status"]
                + " · "
                + event["message"],
                event,
            )

    def _snapshot(self, event, prefix):
        previous = self.snapshot
        if event.get("day") != previous.get("day"):
            positions = []
            for position in event["positions"]:
                quantity = position["quantity"]
                if quantity:
                    symbol = self.gateway.contracts[position["instrument"]]["symbol"]
                    positions.append(
                        f"{symbol} {'多' if quantity > 0 else '空'}{abs(quantity)}手"
                    )
            self.emit(
                prefix
                + f"交易日 {event['day']} · 当前持仓："
                + ("；".join(positions) or "空仓"),
                event,
            )
        for key, label, render in (
            ("paused", "策略状态", lambda x: "观察模式" if x else "自动运行"),
            ("gate", "交易门禁", str),
            ("reconciliations", "累计独立对账次数", str),
        ):
            if key in event and event[key] != previous.get(key):
                self.emit(prefix + label + "：" + render(event[key]), event)
        if event.get("finished") and not previous.get("finished"):
            self.emit(
                prefix
                + ("回测中途停止" if event.get("stop_requested") else "行情回放结束")
                + f" · 委托{event['orders']}笔 / 成交{event['fills']}条 / 未平组合{event['active_combos']}组；未平仓保留估值",
                event,
            )
        self.snapshot = event
