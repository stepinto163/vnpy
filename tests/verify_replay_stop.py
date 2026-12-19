"""真实历史行情→Linux进程→HTTP→VeighNa缓存→Qt：停止、隔离、重新回测。"""

import argparse
import json
import os
from pathlib import Path
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--connection", type=Path, required=True)
parser.add_argument("--evidence", type=Path, required=True)
args = parser.parse_args()
connection = json.loads(args.connection.resolve().read_text())
evidence = args.evidence.resolve()
state = ROOT / "build/stop-check-state"
(state / ".vntrader").mkdir(parents=True, exist_ok=True)
os.chdir(state)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from vnpy.event import EventEngine
from vnpy.trader.engine import MainEngine
from vnpy.trader.ui import create_qapp
from vnpy.trader.setting import SETTINGS

SETTINGS["log.console"] = False
from option_arb_terminal.gateway import StrategyGateway, ManagementClient
from option_arb_terminal.cache import install_cache_reset
from option_arb_terminal.window import TerminalWindow

app = create_qapp("停止与重新回测验证")
events = EventEngine()
engine = MainEngine(events)
gateway = engine.add_gateway(StrategyGateway)
install_cache_reset(engine, events)
window = TerminalWindow(engine, events, connection)
window.show()
client = ManagementClient(**connection)


def wait(predicate, label, timeout=45):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.025)
    raise AssertionError(label + "；" + window.receipt.text())


def source(run):
    result, cursor = [], 0
    while True:
        page = client.request(f"/api/events?run={run}&cursor={cursor}")
        if not page["events"]:
            return result
        result.extend(page["events"])
        cursor = page["cursor"]


def item(run):
    return next(x for x in client.request("/api/state")["runs"] if x["id"] == run)


def stop_request(run):
    return client.request(
        "/api/stop-replay", {"run": run, "request_id": str(uuid.uuid4())}
    )


try:
    wait(lambda: gateway.ready and window.start_button.isEnabled(), "初始连接")
    assert client.request("/api/state")["active"] is None
    window.editors["start"].setText("20260511")
    window.editors["end"].setText("20260511")
    window.editors["speed"].setText("600")
    previous = gateway.selected
    window.start_button.click()
    wait(lambda: gateway.selected != previous, "开始回测")
    first = gateway.selected
    wait(
        lambda: (
            window.item
            and window.item["id"] == first
            and window.item.get("snapshot", {}).get("active_combos", 0) > 0
            and window.item["snapshot"]["fills"] > 0
            and window.stop_button.isEnabled()
        ),
        "等待真实模拟成交与持仓",
    )
    before_stop = window.item["snapshot"]
    started = time.monotonic()
    window.stop_button.click()
    wait(lambda: window.item["status"] == "stopped", "正常停止")
    stop_seconds = time.monotonic() - started
    stopped = item(first)
    assert stopped["exit_code"] == 0 and stopped["stop_confirmed"]
    snapshot = stopped["snapshot"]
    assert snapshot["finished"] and snapshot["stop_requested"]
    assert snapshot["active_combos"] > 0
    assert snapshot["fills"] >= before_stop["fills"]
    wait(lambda: window.start_button.isEnabled(), "允许重新回测")
    assert window.start_button.text() == "重新回测"
    assert not window.stop_button.isEnabled()
    assert window.monitors["成交"].rowCount() == snapshot["fills"]
    old_events = source(first)
    assert old_events[-1]["type"] == "replay_stopped"
    assert stop_request(first)["status"] == "stopped"
    assert source(first) == old_events

    # 修改倍速后重新回测。检查真实源事件起点，而非给界面补零。
    window.editors["speed"].setText("0.1")
    window.start_button.click()
    wait(lambda: gateway.selected != first, "创建独立新回测")
    second = gateway.selected
    wait(
        lambda: (
            window.item
            and window.item["id"] == second
            and window.item.get("snapshot")
            and window.speed_button.isEnabled()
        ),
        "新账户初始化",
    )
    initial = next(x for x in source(second) if x["type"] == "snapshot")
    assert initial["day"] == 20260511
    assert initial["fills"] == 0 and initial["fees"] == 0 and initial["gross"] == 0
    assert initial["equity"] == float(window.profile()["initial_yuan"])
    assert not any(p["quantity"] for p in initial["positions"])
    assert not engine.get_all_trades()
    assert window.monitors["成交"].rowCount() == 0
    assert stop_request(first)["status"] == "stopped"
    assert client.request("/api/state")["active"] == second
    assert item(second)["status"] == "running"
    # 在0.1倍速的等待循环中也必须能迅速停止。
    started = time.monotonic()
    window.stop_button.click()
    wait(lambda: window.item["status"] == "stopped", "慢速等待中停止")
    slow_stop_seconds = time.monotonic() - started
    assert slow_stop_seconds < 5

    # 再从头最快运行至自然结束，确认旧停止标记不污染新进程。
    wait(lambda: window.start_button.isEnabled(), "第二轮停止后允许启动")
    window.editors["speed"].setText("0")
    window.start_button.click()
    wait(lambda: gateway.selected != second, "第三轮重新回测")
    third = gateway.selected
    wait(
        lambda: (
            window.item
            and window.item["id"] == third
            and window.item["status"] in ("completed", "failed")
        ),
        "完整单日回放",
        90,
    )
    assert window.item["status"] == "completed", window.item.get("error")
    assert not window.item["snapshot"]["stop_requested"]
    assert window.item["snapshot"]["day"] == 20260511
    assert window.monitors["成交"].rowCount() == window.item["snapshot"]["fills"]
    assert source(first) == old_events
    completed = item(third)
    assert stop_request(third)["status"] == "completed"

    # 启动即停：无需等待首张快照或市场心跳，不越过环境边界。
    profile = window.profile()
    early = client.request(
        "/api/start", {"request_id": str(uuid.uuid4()), "profile": profile}
    )
    stop_request(early["id"])
    wait(lambda: item(early["id"])["status"] in ("stopped", "failed"), "加载期间停止")
    assert item(early["id"])["status"] == "stopped", item(early["id"]).get("error")
    yd = next(
        (
            r
            for r in client.request("/api/state")["runs"]
            if r["mode"] == "yd_test_execution"
        ),
        None,
    )
    assert yd is not None, "需要已有公共测试记录验证停止接口的环境隔离，不新增柜台报单"
    try:
        stop_request(yd["id"])
    except Exception as error:
        assert "仅适用于历史" in str(error)
    else:
        raise AssertionError("易达记录被错误受理")
    result = {
        "first": first,
        "slow": second,
        "complete": third,
        "early": early["id"],
        "stop_seconds": stop_seconds,
        "slow_stop_seconds": slow_stop_seconds,
        "stopped_snapshot": snapshot,
        "fresh_snapshot": initial,
        "completed_snapshot": completed["snapshot"],
        "old_run_unchanged": True,
        "yd_rejected": True,
    }
    evidence.parent.mkdir(parents=True, exist_ok=True)
    evidence.write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8"
    )
    print(
        json.dumps(
            {
                k: result[k]
                for k in (
                    "first",
                    "slow",
                    "complete",
                    "early",
                    "stop_seconds",
                    "slow_stop_seconds",
                    "old_run_unchanged",
                    "yd_rejected",
                )
            },
            ensure_ascii=False,
        )
    )
finally:
    window.timer.stop()
    engine.close()
