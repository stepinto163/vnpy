"""经已有SSH隧道验证易达公共测试真实报撤开平和VeighNa缓存；会向测试柜台报单。"""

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
parser.add_argument("--connection", required=True, type=Path)
parser.add_argument("--evidence", required=True, type=Path)
parser.add_argument("--execute-public-test", action="store_true", required=True)
parser.add_argument(
    "--timeout-cleanup", action="store_true", help="验证挂单30秒超时后撤单与独立归零"
)
args = parser.parse_args()
connection = json.loads(args.connection.resolve().read_text(encoding="utf8"))
evidence = args.evidence.resolve()
state = ROOT / "build/yd-check-state"
(state / ".vntrader").mkdir(parents=True, exist_ok=True)
os.chdir(state)
from vnpy.event import EventEngine
from vnpy.trader.engine import MainEngine
from vnpy.trader.constant import Status, Exchange
from option_arb_terminal.gateway import StrategyGateway, ManagementClient
from option_arb_terminal.cache import install_cache_reset


def wait(read, predicate, label, timeout=45):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = read()
        if predicate(value):
            return value
        time.sleep(0.1)
    raise AssertionError("超时：" + label)


client = ManagementClient(**connection)
proof = {"scope": "Windows→SSH→Ubuntu→供应商易达公共柜台；cu2701单手，非套利收益测试"}
engine = None
run = None
try:
    defaults = client.request("/api/defaults")
    assert not client.request("/api/state")["active"]
    events = EventEngine()
    engine = MainEngine(events)
    gateway = engine.add_gateway(StrategyGateway)
    install_cache_reset(engine, events)
    gateway.connect(connection)
    wait(lambda: gateway.ready, bool, "终端连接")
    request = {"request_id": str(uuid.uuid4()), "profile": defaults["yd_values"]}
    run = client.request("/api/start", request)["id"]
    proof["run"] = run
    assert client.request("/api/start", request)["id"] == run
    gateway.submit_task("select", run)

    def item():
        row = next(r for r in client.request("/api/state")["runs"] if r["id"] == run)
        if row["status"] in ("failed", "unknown"):
            raise AssertionError("核心失败，保留未决标记：" + row["status"])
        return row

    def snap():
        return item()["snapshot"]

    def control(action):
        current = snap()
        body = dict(
            run=run,
            request_id=str(uuid.uuid4()),
            epoch=current["epoch"],
            session=current["session"],
            action=action,
        )
        reply = client.request("/api/control", body)
        assert client.request("/api/control", body)["id"] == reply["id"]
        result = wait(
            lambda: item()["replies"].get(reply["id"]),
            lambda r: r and r["status"] in ("completed", "failed", "rejected"),
            action,
        )
        assert result["status"] == "completed", result
        proof.setdefault("controls", []).append(
            dict(action=action, status=result["status"])
        )
        return result

    initial = wait(
        snap, lambda s: s and s["ready"] and s["funds_valid"], "柜台初始化和资金核对"
    )
    assert initial["paused"] and initial["orders"] == 0
    proof["initial"] = initial
    try:
        current = snap()
        client.request(
            "/api/control",
            dict(
                run=run,
                request_id=str(uuid.uuid4()),
                epoch=current["epoch"],
                session=current["session"],
                action="pause_replay",
            ),
        )
        raise AssertionError("易达错误接受历史时钟控制")
    except ValueError:
        proof["history_control_rejected"] = True
    control("resume")
    wait(
        lambda: engine.get_all_orders(),
        lambda rows: any(o.status == Status.NOTTRADED for o in rows),
        "柜台已受理挂单",
        7,
    )
    if args.timeout_cleanup:
        final = wait(
            item, lambda row: row["status"] == "completed", "挂单超时后的撤单归零", 50
        )
        latest = final["snapshot"]
        assert latest["finished"] and latest["orders"] == 1 and latest["fills"] == 0
        assert latest["active_orders"] == 0 and latest["funds_current"]
        assert all(p["quantity"] == 0 for p in latest["positions"])
        assert all(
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
            == 0
            for p in latest["broker_positions"]
        )
        wait(
            lambda: engine.get_all_orders(),
            lambda rows: len(rows) == 1 and rows[0].status == Status.CANCELLED,
            "超时撤单客户端回报",
        )
        proof.update(status="passed", scenario="passive_timeout_cleanup", final=latest)
        raise SystemExit(0)
    control("cancel")
    wait(
        lambda: engine.get_all_orders(),
        lambda rows: any(o.status == Status.CANCELLED for o in rows),
        "撤单回报",
    )
    # 控制回执先于周期快照发布；等待服务快照追上，不把旧帧当执行结果。
    wait(snap, lambda s: s["paused"] and s["active_orders"] == 0, "撤单后的暂停快照")
    control("resume")
    held = wait(
        snap,
        lambda s: (
            s["fills"] == 1
            and s["funds_current"]
            and s["positions"][0]["quantity"] == 1
        ),
        "真实买开和持仓核对",
    )
    wait(
        lambda: engine.get_all_positions(),
        lambda rows: any(p.volume == 1 and p.exchange == Exchange.SHFE for p in rows),
        "客户端持仓",
    )
    proof["holding"] = held
    # 真实持仓时重建整个终端引擎，服务器PID和仓位不变；随后仍用远程控制退出。
    pid = item()["pid"]
    engine.close()
    assert item()["pid"] == pid and snap()["positions"][0]["quantity"] == 1
    events = EventEngine()
    engine = MainEngine(events)
    gateway = engine.add_gateway(StrategyGateway)
    install_cache_reset(engine, events)
    gateway.connect(connection)
    wait(
        lambda: gateway.last_item,
        lambda r: r and r["id"] == run and gateway.ready,
        "持仓断连恢复",
    )
    wait(lambda: engine.get_all_trades(), lambda rows: len(rows) == 1, "成交重建无重复")
    proof["reconnect_same_pid"] = pid
    control("exit")
    final = wait(item, lambda r: r["status"] == "completed", "柜台结束")
    latest = final["snapshot"]
    assert latest["finished"] and latest["active_orders"] == 0 and latest["fills"] == 2
    assert all(p["quantity"] == 0 for p in latest["positions"])
    assert all(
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
        == 0
        for p in latest["broker_positions"]
    )
    wait(
        lambda: engine.get_all_accounts(),
        lambda rows: rows and abs(rows[0].available - latest["available"]) < 0.00001,
        "真实资金缓存",
    )
    wait(lambda: engine.get_all_trades(), lambda rows: len(rows) == 2, "真实成交缓存")
    assert len(engine.get_all_orders()) == 3
    assert not any(p.volume for p in engine.get_all_positions())
    assert abs(engine.get_all_accounts()[0].balance - latest["equity"]) < 0.00001
    proof.update(status="passed", final=latest, terminal_orders=3, terminal_trades=2)
except Exception as error:
    proof.update(status="failed", error=repr(error))
    raise
finally:
    evidence.parent.mkdir(parents=True, exist_ok=True)
    evidence.write_text(
        json.dumps(proof, ensure_ascii=False, indent=2), encoding="utf8"
    )
    print(
        json.dumps(
            {k: proof[k] for k in ("status", "run", "error") if k in proof},
            ensure_ascii=False,
        ),
        flush=True,
    )
    if engine:
        engine.close()
