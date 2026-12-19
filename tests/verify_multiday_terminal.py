"""真实CSV→Linux管理服务→VeighNa缓存→Qt表格，多日与日志闭环。"""

import argparse
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--connection", type=Path, required=True)
parser.add_argument("--evidence", type=Path, required=True)
parser.add_argument("--from", dest="first", default="20260511")
parser.add_argument("--through", default="20260515")
args = parser.parse_args()
connection = json.loads(args.connection.resolve().read_text())
evidence = args.evidence.resolve()
state = ROOT / "build/multiday-check-state"
(state / ".vntrader").mkdir(parents=True, exist_ok=True)
os.chdir(state)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from vnpy.event import EventEngine
from vnpy.trader.engine import MainEngine
from vnpy.trader.ui import create_qapp
from option_arb_terminal.gateway import StrategyGateway, ManagementClient
from option_arb_terminal.cache import install_cache_reset
from option_arb_terminal.window import TerminalWindow
from option_arb_terminal.profit import profit_breakdown

app = create_qapp("多日端到端验证")
events = EventEngine()
engine = MainEngine(events)
gateway = engine.add_gateway(StrategyGateway)
install_cache_reset(engine, events)
window = TerminalWindow(engine, events, connection)
window.show()
client = ManagementClient(**connection)


def wait(predicate, label, timeout=120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.025)
    raise AssertionError("超时：" + label + "；界面回执：" + window.receipt.text())


def messages():
    monitor = window.monitors["日志"]
    return [monitor.item(row, 1).text() for row in range(monitor.rowCount())]


try:
    wait(lambda: gateway.ready and window.defaults is not None, "连接与默认参数")
    assert client.request("/api/state")["active"] is None, "有其他活动运行，不能启动"
    assert (
        args.first in window.defaults["days"]
        and args.through in window.defaults["days"]
    )
    wait(
        lambda: window.start_button.isEnabled() and window.item is not None,
        "界面运行状态与启动按钮就绪",
    )
    previous = gateway.selected
    window.editors["start"].setText(args.first)
    window.editors["end"].setText(args.through)
    window.editors["speed"].setText("0")
    window.start_button.click()
    wait(lambda: gateway.selected != previous, "界面创建新运行", 15)
    run = gateway.selected
    wait(
        lambda: (
            window.item
            and window.item["id"] == run
            and window.item["status"] in ("completed", "failed")
        ),
        "多日运行结束",
        180,
    )
    assert window.item["status"] == "completed", window.item.get("error")
    profit = profit_breakdown(window.item)
    assert profit is not None
    wait(
        lambda: f"{profit['net']:+,.2f}" in window.profit.headline.text(),
        "净收益已显示",
    )
    for key, (_, label) in window.profit.fields.items():
        expected = (
            f"{profit[key]:+.4f}%" if key == "return_percent" else f"{profit[key]:,.2f}"
        )
        assert expected in label.text(), (key, label.text())
    # 左侧是下次启动配置，编辑它不能改变已运行账户的收益分母。
    window.editors["initial_yuan"].setText("999999")
    original_profit = window.profit.headline.text()
    wait(lambda: gateway.ready, "配置编辑后继续接收真实状态")
    assert profit_breakdown(window.item) == profit
    assert window.profit.headline.text() == original_profit

    wait(lambda: any("行情回放结束" in s for s in messages()), "结束日志显示")
    snapshot = window.item["snapshot"]
    wait(lambda: len(engine.get_all_trades()) == snapshot["fills"], "成交缓存追上核心")
    source = []
    cursor = 0
    while True:
        page = client.request(f"/api/events?run={run}&cursor={cursor}")
        source.extend(page["events"])
        if not page["events"]:
            break
        cursor = page["cursor"]
    snapshots = [e for e in source if e["type"] == "snapshot"]
    days = sorted({str(e["day"]) for e in snapshots})
    expected_days = [
        d for d in window.defaults["days"] if args.first <= d <= args.through
    ]
    assert days == expected_days
    assert all(any("交易日 " + day in s for s in messages()) for day in days)
    assert (
        len([s for s in messages() if s.startswith("[历史行情] 成交 ·")])
        == snapshot["fills"]
    )
    assert window.monitors["成交"].rowCount() == snapshot["fills"]
    assert window.monitors["委托"].rowCount() == snapshot["orders"]
    assert engine.get_all_accounts()[0].balance == snapshot["equity"]
    assert window.monitors["资金明细"].item(0, 1).text() == f"{snapshot['equity']:,.2f}"
    # 核对日末持仓在下一日仍存在，不能每天重置成新账户。
    overnight = []
    for first_day, next_day in zip(days, days[1:], strict=False):
        previous_day = [s for s in snapshots if str(s["day"]) == first_day][-1]
        current_day = [s for s in snapshots if str(s["day"]) == next_day][0]
        if previous_day["active_combos"]:
            assert previous_day["session"] == current_day["session"]
            assert current_day["positions"] == previous_day["positions"]
            assert current_day["interest"] >= previous_day["interest"]
            overnight.append(
                {
                    "from": first_day,
                    "to": next_day,
                    "session": current_day["session"],
                    "positions_before": previous_day["positions"],
                    "positions_after": current_day["positions"],
                    "interest_before": previous_day["interest"],
                    "interest_after": current_day["interest"],
                }
            )
    assert overnight, "此数据未覆盖持仓跨日，需要更换验证区间"
    before_fills = len(engine.get_all_trades())
    gateway.close()
    gateway.connect(connection)
    wait(
        lambda: (
            gateway.ready
            and len(engine.get_all_trades()) == before_fills
            and any("行情回放结束" in s for s in messages())
        ),
        "重连恢复日志与交易视图",
    )
    assert (
        len([s for s in messages() if s.startswith("[历史行情] 成交 ·")])
        == before_fills
    )
    assert any(
        window.monitors["日志"].item(row, 0).text().startswith("2026-05-")
        for row in range(window.monitors["日志"].rowCount())
    )
    assert f"{profit['net']:+,.2f}" in window.profit.headline.text()
    shared = [
        r
        for r in client.request("/api/state")["runs"]
        if r["profile"]["mode"] == "yd_test_execution"
    ]
    if shared:
        gateway.submit_task("select", shared[-1]["id"])
        wait(
            lambda: (
                window.item
                and window.item["id"] == shared[-1]["id"]
                and "共享账户" in window.profit.period.text()
            ),
            "共享账户不误计策略收益",
        )
        assert window.profit.headline.text() == "总盈亏 —"
        gateway.submit_task("select", run)
        wait(
            lambda: (
                window.item
                and window.item["id"] == run
                and f"{profit['net']:+,.2f}" in window.profit.headline.text()
            ),
            "历史收益恢复",
        )
    window.tabs.setCurrentWidget(window.monitors["日志"])
    app.processEvents()
    evidence.parent.mkdir(parents=True, exist_ok=True)
    window.grab().save(str(evidence.with_suffix(".png")))
    proof = {
        "status": "passed",
        "run": run,
        "days": days,
        "orders": snapshot["orders"],
        "fills": snapshot["fills"],
        "reconciliations": snapshot["reconciliations"],
        "active_combos": snapshot["active_combos"],
        "equity": snapshot["equity"],
        "interest": snapshot["interest"],
        "log_rows": window.monitors["日志"].rowCount(),
        "overnight": overnight,
        "reconnect_no_duplicate_fills_or_logs": True,
        "qt_tables_checked": True,
        "profit": {key: str(value) for key, value in profit.items()},
        "shared_account_profit_unavailable_checked": bool(shared),
    }
    evidence.write_text(
        json.dumps(proof, ensure_ascii=False, indent=2), encoding="utf8"
    )
    print(
        json.dumps(
            {k: v for k, v in proof.items() if k != "overnight"}, ensure_ascii=True
        )
    )
finally:
    window.timer.stop()
    window.hide()
    engine.close()
