"""HTTP管理客户端与VeighNa事件映射。Qt线程不等待网络或策略进程。"""

from __future__ import annotations
from datetime import datetime, timedelta, timezone
import json
from queue import Queue, Empty, Full
import threading
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from vnpy.trader.gateway import BaseGateway
from vnpy.trader.constant import Direction, Exchange, Offset, Status, Product
from vnpy.trader.object import (
    AccountData,
    ContractData,
    OrderData,
    PositionData,
    TradeData,
)

from .business_log import BusinessLog

EVENT_STATE = "eOptionArbState"
EVENT_DEFAULTS = "eOptionArbDefaults"
EVENT_RESET = "eOptionArbReset"
EVENT_RESULT = "eOptionArbResult"
EVENT_CONNECTION = "eOptionArbConnection"


class ManagementClient:
    def __init__(self, url: str, token: str):
        parsed = urlsplit(url)
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("管理地址不能包含账号、查询或片段")
        if parsed.scheme != "https" and not (
            parsed.scheme == "http"
            and parsed.hostname in ("127.0.0.1", "localhost", "::1")
        ):
            raise ValueError("远程请使用HTTPS，或经SSH隧道连接本机HTTP端口")
        self.url, self.token = url.rstrip("/"), token

    def request(self, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        request = Request(
            self.url + path,
            data=data,
            headers={
                "Authorization": "Bearer " + self.token,
                "Content-Type": "application/json",
            },
        )
        try:
            with urlopen(request, timeout=3) as response:
                return json.load(response)
        except HTTPError as error:
            try:
                message = json.load(error).get("error", "管理服务拒绝请求")
            except (ValueError, OSError):
                message = "管理服务拒绝请求"
            raise ValueError(message) from None


class StrategyGateway(BaseGateway):
    default_name = "OPTION_ARB"
    exchanges = [Exchange.CFFEX, Exchange.SHFE, Exchange.INE]
    default_setting = {}

    def __init__(self, event_engine, gateway_name):
        super().__init__(event_engine, gateway_name)
        self.client = None
        self.thread = None
        self.stop_event = threading.Event()
        self.commands = Queue(maxsize=32)
        self.selected = None
        self.cursor = 0
        self.sequence = 0
        self.contracts = {}
        self.previous_positions = {}
        self.last_item = None
        self.trade_ids = set()
        self.ready = False
        self.business_log = BusinessLog(self)

    def connect(self, setting):
        if self.thread and self.thread.is_alive():
            raise ValueError("管理连接已存在，请先断开后修改地址")
        # 显式重连重新构建完整视图，旧账户/运行的缓存不带入新连接。
        self.client = ManagementClient(setting["url"], setting["token"])
        self._select(None, force=True)
        self.ready = False
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._worker, daemon=True)
        self.thread.start()

    def close(self):
        # 只断开观察与控制链路；服务端运行、订单及持仓保持原状态。
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=5)
        self.ready = False
        self._discard_commands()
        self.on_event(
            EVENT_CONNECTION,
            {"connected": False, "message": "已断开管理连接；服务端策略继续运行"},
        )

    def submit_task(self, kind, payload):
        if not self.thread or not self.thread.is_alive() or not self.ready:
            raise ValueError("尚未连接管理服务")
        try:
            self.commands.put_nowait((kind, payload))
        except Full:
            raise ValueError("管理请求队列已满，请等待回执") from None

    def _discard_commands(self):
        # 未发送的人工意图不跨断线保存；已发送但回执丢失的操作由服务审计核对。
        while True:
            try:
                kind, payload = self.commands.get_nowait()
            except Empty:
                return
            self.on_event(
                EVENT_RESULT,
                {"status": "rejected", "message": "连接中断，未发送的管理请求已丢弃"},
            )

    def _select(self, key, force=False):
        if self.selected == key and not force:
            return
        self.selected = key
        self.cursor = self.sequence = 0
        self.contracts.clear()
        self.previous_positions.clear()
        self.trade_ids.clear()
        self.last_item = None
        self.business_log = BusinessLog(self)
        self.on_event(EVENT_RESET, key)

    def _worker(self):
        defaults_ready = False
        connected = False
        while not self.stop_event.is_set():
            try:
                if not defaults_ready:
                    self.on_event(EVENT_DEFAULTS, self.client.request("/api/defaults"))
                    defaults_ready = True
                while not self.stop_event.is_set():
                    try:
                        kind, payload = self.commands.get_nowait()
                    except Empty:
                        break
                    try:
                        if kind == "select":
                            self._select(payload)
                        elif kind == "start":
                            item = self.client.request("/api/start", payload)
                            self._select(item["id"])
                            self.on_event(
                                EVENT_RESULT,
                                {
                                    "message": "运行已创建，等待核心就绪",
                                    "status": "submitted",
                                },
                            )
                        elif kind == "stop_replay":
                            result = self.client.request("/api/stop-replay", payload)
                            self.on_event(EVENT_RESULT, result)
                        elif kind == "control":
                            result = self.client.request("/api/control", payload)
                            result["message"] = "命令已提交，等待核心回执"
                            self.on_event(EVENT_RESULT, result)
                    except Exception as error:
                        # 响应丢失不能推断未执行，也不能自动换ID重发。
                        self.on_event(
                            EVENT_RESULT,
                            {
                                "status": "unknown",
                                "message": "请求未确认：" + str(error),
                            },
                        )
                state = self.client.request("/api/state")
                if self.selected is None and state["runs"]:
                    self._select(state["active"] or state["runs"][-1]["id"])
                item = next(
                    (r for r in state["runs"] if r["id"] == self.selected), None
                )
                if item:
                    self.last_item = item
                    # 必须追上所读快照的序号才允许操作；分页补历史期间不冒充就绪。
                    caught_up = self._synchronize(item)
                    if not caught_up:
                        self.ready = False
                        connected = False
                        self.on_event(
                            EVENT_CONNECTION,
                            {
                                "connected": False,
                                "message": "正在补齐断线期间的事件，控制暂不可用",
                            },
                        )
                        self.stop_event.wait(0.2)
                        continue
                if item:
                    self.business_log.lifecycle(item)
                self.on_event(
                    EVENT_STATE,
                    {"runs": state["runs"], "selected": self.selected, "item": item},
                )
                self.ready = True
                if not connected:
                    connected = True
                    self.write_log("[管理] 连接已就绪；核心事件已同步")
                    self.on_event(
                        EVENT_CONNECTION,
                        {
                            "connected": True,
                            "message": "管理服务已连接；运行状态以核心快照为准",
                        },
                    )
            except Exception as error:
                self.ready = False
                self._discard_commands()
                if connected or not defaults_ready:
                    self.write_log(
                        "[管理] 连接中断；终端不能确认服务端当前状态，正在重连"
                    )
                    self.on_event(
                        EVENT_CONNECTION,
                        {"connected": False, "message": "管理连接异常：" + str(error)},
                    )
                connected = False
            self.stop_event.wait(0.2)

    def _synchronize(self, item):
        """先校验整页序号，再投递，防止半页成功后重放造成重复成交。"""
        target = item.get("snapshot", {}).get("seq", 0)
        for _ in range(10):
            if self.stop_event.is_set():
                return False
            page = self.client.request(
                "/api/events?"
                + urlencode({"run": self.selected, "cursor": self.cursor})
            )
            expected = self.sequence + 1
            for event in page["events"]:
                if event["seq"] != expected:
                    self._select(self.selected, force=True)
                    raise ValueError("核心事件序号缺口；已清空旧视图，重新同步完整事件")
                expected += 1
            try:
                for event in page["events"]:
                    self._apply(event, item)
                    self.sequence = event["seq"]
            except Exception:
                self._select(self.selected, force=True)
                raise
            self.cursor = page["cursor"]
            if self.sequence >= target:
                return True
            if not page["events"]:
                return False
        return False

    @staticmethod
    def timestamp(event):
        # 交易所历史时刻固定为中国时区，不随桌面所在地发生偏移。
        if "wall_ms" in event:
            return datetime.fromtimestamp(
                event["wall_ms"] / 1000, timezone(timedelta(hours=8))
            )
        day = datetime.strptime(str(event["day"]), "%Y%m%d").replace(
            tzinfo=timezone(timedelta(hours=8))
        )
        return day + timedelta(
            microseconds=(int(event["mono_ns"]) // 1000) % 86_400_000_000
        )

    def _apply(self, event, item):
        kind = event["type"]
        if kind == "hello":
            if (
                event.get("schema") != 1
                or event.get("environment") != item["profile"]["mode"]
            ):
                raise ValueError("管理协议版本或运行环境不匹配")
        elif kind == "contract":
            self.contracts[event["instrument"]] = event
            self.on_contract(
                ContractData(
                    symbol=event["symbol"],
                    exchange=Exchange(event.get("exchange", "CFFEX")),
                    name=event["symbol"],
                    product=Product.FUTURES
                    if event.get("product") == "futures" or event["instrument"] == 1
                    else Product.OPTION,
                    size=event["multiplier"],
                    pricetick=event.get("tick_size", 0.2),
                    gateway_name=self.gateway_name,
                )
            )
        elif kind in ("order", "trade"):
            symbol = self.contracts[event["instrument"]]["symbol"]
            identity = item["id"] + "." + event["session"] + "." + event["reference"]
            common = dict(
                symbol=symbol,
                exchange=Exchange(
                    self.contracts[event["instrument"]].get("exchange", "CFFEX")
                ),
                orderid=identity,
                direction=Direction.LONG if event["side"] == 0 else Direction.SHORT,
                offset=[Offset.OPEN, Offset.CLOSETODAY, Offset.CLOSEYESTERDAY][
                    event["offset"]
                ],
                price=event["price"],
                volume=event["quantity"],
                datetime=self.timestamp(event),
                gateway_name=self.gateway_name,
            )
            if kind == "order":
                states = [
                    Status.SUBMITTING,
                    Status.NOTTRADED,
                    Status.PARTTRADED,
                    Status.ALLTRADED,
                    Status.CANCELLED,
                    Status.REJECTED,
                    Status.SUBMITTING,
                ]
                self.on_order(
                    OrderData(
                        **common,
                        traded=event["filled"],
                        status=states[event["state"]],
                        reference="易达公共测试"
                        if item["profile"]["mode"] == "yd_test_execution"
                        else "历史模拟",
                    )
                )
            else:
                trade_id = item["id"] + "." + event["session"] + "." + event["trade_id"]
                if trade_id not in self.trade_ids:
                    self.trade_ids.add(trade_id)
                    self.on_trade(TradeData(**common, tradeid=trade_id))
                else:
                    return
        elif kind == "snapshot":
            current = {}
            for position in event["positions"]:
                contract = self.contracts[position["instrument"]]
                symbol = contract["symbol"]
                position = dict(position, exchange=contract.get("exchange", "CFFEX"))
                quantity = position["quantity"]
                direction = Direction.LONG if quantity >= 0 else Direction.SHORT
                if quantity:
                    current[(symbol, direction)] = position
            # 完整快照中消失的旧持仓必须明确置零，不能在界面残留上一周期仓位。
            for key in self.previous_positions.keys() | current.keys():
                symbol, direction = key
                position = current.get(key, {})
                self.on_position(
                    PositionData(
                        symbol=symbol,
                        exchange=Exchange(
                            (current.get(key) or self.previous_positions[key])[
                                "exchange"
                            ]
                        ),
                        direction=direction,
                        volume=abs(position.get("quantity", 0)),
                        price=position.get("price", 0),
                        gateway_name=self.gateway_name,
                    )
                )
            self.previous_positions = current
            if event.get("funds_valid") is False:
                self.business_log.apply(event, item)
                return
            account = AccountData(
                accountid=item["account"],
                balance=event["equity"],
                frozen=event["frozen"] or 0,
                gateway_name=self.gateway_name,
            )
            # VeighNa构造时要求数值，展示仍保留不可用为None，不伪造冻结为0。
            account.frozen = event["frozen"]
            account.available = event["available"]
            account.margin = event["margin"]
            account.interest = event["interest"]
            account.fees = event["fees"]
            self.on_account(account)
        elif kind == "reply":
            self.on_event(EVENT_RESULT, event)
        self.business_log.apply(event, item)

    def send_order(self, req):
        self.write_log("单腿手工报单未开放；请通过组合策略控制")
        return ""

    def cancel_order(self, req):
        self.write_log("请使用组合撤单按钮并确认；不会把单笔操作扩大成全组合撤单")

    def subscribe(self, req):
        pass

    def query_account(self):
        pass

    def query_position(self):
        pass
