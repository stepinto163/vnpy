"""易达公共测试退出后切换历史回测；真实柜台挂一手被动单并撤销。"""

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
parser.add_argument("--execute-public-test", action="store_true", required=True)
args = parser.parse_args()
connection = json.loads(args.connection.resolve().read_text())
evidence = args.evidence.resolve()
state = ROOT / "build/yd-switch-check-state"
(state / ".vntrader").mkdir(parents=True, exist_ok=True)
os.chdir(state)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from vnpy.event import EventEngine
from vnpy.trader.engine import MainEngine
from vnpy.trader.ui import create_qapp, QtCore, QtWidgets
from vnpy.trader.setting import SETTINGS

SETTINGS["log.console"] = False
from option_arb_terminal.gateway import StrategyGateway, ManagementClient
from option_arb_terminal.cache import install_cache_reset
from option_arb_terminal.window import TerminalWindow

app = create_qapp("易达退出和环境切换验证")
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


def confirm_stop(accept):
    def answer():
        dialog = QtWidgets.QApplication.activeModalWidget()
        assert isinstance(dialog, QtWidgets.QMessageBox)
        assert "停止易达测试" in dialog.windowTitle()
        assert "本轮" in dialog.text()
        choice = (
            QtWidgets.QMessageBox.StandardButton.Yes
            if accept
            else QtWidgets.QMessageBox.StandardButton.No
        )
        dialog.button(choice).click()

    QtCore.QTimer.singleShot(50, answer)
    window.stop_button.click()


try:
    wait(lambda: gateway.ready and window.start_button.isEnabled(), "连接")
    assert client.request("/api/state")["active"] is None
    window.mode.setCurrentIndex(1)
    previous = gateway.selected
    window.start_button.click()
    wait(lambda: gateway.selected != previous, "启动公共测试")
    yd_run = gateway.selected
    wait(
        lambda: (
            window.item
            and window.item["id"] == yd_run
            and window.control_buttons["resume"].isEnabled()
        ),
        "柜台初始化及独立对账",
    )
    assert window.item["snapshot"]["orders"] == 0
    window.control_buttons["resume"].click()
    wait(
        lambda: (
            window.item["snapshot"].get("active_orders") == 1
            and window.stop_button.isEnabled()
        ),
        "真实被动挂单",
    )
    window.mode.setCurrentIndex(0)
    wait(
        lambda: (
            window.stop_button.text() == "停止易达测试"
            and window.stop_button.isEnabled()
        ),
        "改选历史后保留易达退出入口",
    )
    assert not window.start_button.isEnabled()
    assert "下一次运行" in window.environment_switch_note.text()
    confirm_stop(False)
    assert item(yd_run)["status"] == "running"
    confirm_stop(True)
    wait(lambda: window.item["status"] in ("completed", "failed"), "撤单对账后易达退出")
    assert window.item["status"] == "completed", window.item.get("error")
    final = item(yd_run)
    snap = final["snapshot"]
    assert snap["finished"] and snap["active_orders"] == 0 and snap["funds_current"]
    assert snap["orders"] == 1 and snap["fills"] == 0
    assert not any(p["quantity"] for p in snap["positions"])
    assert not any(
        sum(
            p[k]
            for k in (
                "long_today",
                "long_history",
                "short_today",
                "short_history",
                "frozen",
            )
        )
        for p in snap["broker_positions"]
    )
    assert any(r["status"] == "completed" for r in final["replies"].values())
    wait(lambda: window.start_button.isEnabled(), "退出后解锁回测启动")
    assert window.start_button.text() == "开始回测"
    yd_events = source(yd_run)
    assert any(e["type"] == "order" and e["state"] == 4 for e in yd_events)
    assert len(engine.get_all_orders()) == 1
    assert not engine.get_all_trades()
    assert abs(engine.get_all_accounts()[0].balance - snap["equity"]) < 0.001

    window.editors["start"].setText("20260511")
    window.editors["end"].setText("20260511")
    window.editors["speed"].setText("0.1")
    window.start_button.click()
    wait(lambda: gateway.selected != yd_run, "实际切换并启动历史市场")
    history = gateway.selected
    wait(
        lambda: (
            window.item
            and window.item["id"] == history
            and window.item.get("snapshot")
            and window.stop_button.isEnabled()
        ),
        "历史账户就绪",
    )
    initial = window.item["snapshot"]
    assert window.stop_button.text() == "停止回测"
    assert initial["orders"] == 0 and initial["fills"] == 0
    assert initial["equity"] == float(window.profile()["initial_yuan"])
    assert not engine.get_all_orders() and not engine.get_all_trades()
    assert window.monitors["委托"].rowCount() == 0
    window.stop_button.click()
    wait(lambda: window.item["status"] == "stopped", "结束验证回测")
    assert source(yd_run) == yd_events
    evidence.parent.mkdir(parents=True, exist_ok=True)
    evidence.write_text(
        json.dumps(
            {
                "yd_run": yd_run,
                "history_run": history,
                "yd_final": snap,
                "history_initial": initial,
                "cancel_confirmation_unchanged": True,
                "mode_change_preserves_stop": True,
                "yd_events_unchanged": True,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf8",
    )
    print(json.dumps({"yd_run": yd_run, "history_run": history, "status": "passed"}))
finally:
    window.timer.stop()
    engine.close()
