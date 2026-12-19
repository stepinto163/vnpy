"""真实历史CSV→Linux核心→SSH→VeighNa事件缓存；显式中断隧道并核对重连。"""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--connection", type=Path, required=True)
parser.add_argument("--ssh-key", type=Path, required=True)
parser.add_argument("--known-hosts", type=Path, required=True)
parser.add_argument("--evidence", type=Path, required=True)
args = parser.parse_args()
args.ssh_key = args.ssh_key.resolve()
args.known_hosts = args.known_hosts.resolve()
args.connection = args.connection.resolve()
args.evidence = args.evidence.resolve()
state = ROOT / "build/remote-check-state"
(state / ".vntrader").mkdir(parents=True, exist_ok=True)
os.chdir(state)
from vnpy.event import EventEngine
from vnpy.trader.engine import MainEngine
from option_arb_terminal.gateway import StrategyGateway, ManagementClient
from option_arb_terminal.cache import install_cache_reset


def tunnel():
    command = [
        "C:/Windows/System32/OpenSSH/ssh.exe",
        "-N",
        "-p",
        "2223",
        "-i",
        str(args.ssh_key.resolve()),
        "-o",
        "BatchMode=yes",
        "-o",
        "ExitOnForwardFailure=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "UserKnownHostsFile=" + str(args.known_hosts.resolve()),
        "-o",
        "ServerAliveInterval=5",
        "-L",
        "127.0.0.1:8791:127.0.0.1:8789",
        "loongx@127.0.0.1",
    ]
    return subprocess.Popen(
        command,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def wait_for(read, predicate, label, timeout=25):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            value = read()
            if predicate(value):
                return value
        except (OSError, ValueError):
            pass
        time.sleep(0.1)
    raise AssertionError("超时：" + label)


connection = json.loads(args.connection.read_text())
connection["url"] = "http://127.0.0.1:8791"
client = ManagementClient(**connection)
ssh = tunnel()
engine = None
run = None
proof = {}
try:
    defaults = wait_for(
        lambda: client.request("/api/defaults"), lambda v: bool(v), "隧道连接"
    )
    assert ssh.poll() is None, "SSH测试端口被占用或隧道启动失败"
    try:
        ManagementClient(connection["url"], "invalid-test-token").request("/api/state")
        raise AssertionError("缺少合法身份仍能读取账户")
    except ValueError:
        proof["authentication_rejection_verified"] = True
    events = EventEngine()
    engine = MainEngine(events)
    gateway = engine.add_gateway(StrategyGateway)
    install_cache_reset(engine, events)
    gateway.connect(connection)
    wait_for(lambda: gateway.ready, bool, "VeighNa就绪")
    wait_for(
        lambda: client.request("/api/state"),
        lambda state: not state["active"],
        "上一轮历史运行结束",
        180,
    )
    profile = dict(defaults["values"])
    profile.update(
        end=profile["start"], speed=600, start_paused=False, pause_on_order=False
    )
    request = {"request_id": str(uuid.uuid4()), "profile": profile}
    run = client.request("/api/start", request)["id"]
    assert client.request("/api/start", request)["id"] == run
    gateway.submit_task("select", run)

    def item():
        return next(r for r in client.request("/api/state")["runs"] if r["id"] == run)

    def snapshot():
        return item()["snapshot"]

    def control(action, **parameters):
        current = snapshot()
        request = {
            "request_id": str(uuid.uuid4()),
            "run": run,
            "epoch": current["epoch"],
            "session": current["session"],
            "action": action,
            **parameters,
        }
        response = client.request("/api/control", request)
        assert client.request("/api/control", request)["id"] == response["id"]
        result = wait_for(
            lambda: item()["replies"].get(response["id"]),
            lambda r: r and r["status"] in ("completed", "rejected", "failed"),
            action,
            30,
        )
        assert result["status"] == "completed", result
        proof.setdefault("commands", []).append({"action": action, "reply": result})
        return result

    first = wait_for(snapshot, lambda v: bool(v), "首帧")
    assert not first["paused"]
    proof["automatic_start_verified"] = True
    wait_for(
        snapshot,
        lambda v: (
            v["active_combos"] > 0
            and sorted(p["quantity"] for p in v["positions"] if p["quantity"])
            == [-2, 1, 2]
        ),
        "完整持仓",
        35,
    )
    control("pause")
    paused = wait_for(snapshot, lambda v: v["paused"], "观察模式生效")
    control("speed", speed=0.1)
    slow = wait_for(snapshot, lambda v: v.get("speed") == 0.1, "十分之一倍速生效")
    time.sleep(1)
    later = snapshot()
    assert later["orders"] == paused["orders"]
    assert int(later["mono_ns"]) >= int(slow["mono_ns"])
    proof["slow_speed"] = {"speed": later["speed"], "before_ns": slow["mono_ns"], "after_ns": later["mono_ns"]}
    control("speed", speed=60)
    held = wait_for(snapshot, lambda v: v.get("speed") == 60 and int(v["mono_ns"]) > int(paused["mono_ns"]), "观察期间行情继续")
    assert held["orders"] == paused["orders"]
    proof["observation_continues_market"] = True
    control("resume")
    wait_for(snapshot, lambda v: not v["paused"], "继续策略")
    control("pause")
    held = wait_for(snapshot, lambda v: v["paused"], "再次进入观察模式")
    try:
        client.request(
            "/api/control",
            {
                "request_id": str(uuid.uuid4()),
                "run": run,
                "epoch": "stale-epoch",
                "session": held["session"],
                "action": "pause",
            },
        )
        raise AssertionError("旧实例指令未被拒绝")
    except ValueError:
        proof["stale_command_rejection_verified"] = True
    assert any(p["quantity"] for p in held["positions"])
    wait_for(
        lambda: engine.get_all_trades(),
        lambda rows: len(rows) == held["fills"],
        "成交进入VeighNa缓存",
    )
    assert len(engine.get_all_orders()) == held["orders"]
    assert len([p for p in engine.get_all_positions() if p.volume]) == 3
    proof["held"] = {
        k: held[k]
        for k in ("orders", "fills", "positions", "equity", "available", "margin")
    }
    before = snapshot()
    pid = item()["pid"]
    ssh.terminate()
    ssh.wait(timeout=5)
    wait_for(lambda: gateway.ready, lambda v: not v, "断线识别")
    try:
        gateway.submit_task("control", {})
        raise AssertionError("断线仍可提交控制")
    except ValueError:
        pass
    time.sleep(2)
    ssh = tunnel()
    wait_for(lambda: gateway.ready, bool, "自动重连")
    after = snapshot()
    assert item()["pid"] == pid and int(after["mono_ns"]) > int(before["mono_ns"])
    wait_for(
        lambda: engine.get_all_trades(),
        lambda rows: len(rows) == after["fills"],
        "补齐成交且无重复",
    )
    proof["tunnel_disconnect"] = {
        "same_core_pid": pid,
        "before_ns": before["mono_ns"],
        "after_ns": after["mono_ns"],
        "fills": after["fills"],
    }
    # 完整销毁终端引擎后，服务端时钟和进程必须继续；再新建引擎重放事件恢复账户。
    engine.close()
    engine = None
    before = snapshot()
    time.sleep(2)
    after = snapshot()
    assert item()["pid"] == pid and int(after["mono_ns"]) > int(before["mono_ns"])
    events = EventEngine()
    engine = MainEngine(events)
    gateway = engine.add_gateway(StrategyGateway)
    install_cache_reset(engine, events)
    gateway.connect(connection)
    wait_for(lambda: gateway.ready, bool, "新终端恢复")
    wait_for(
        lambda: engine.get_all_trades(),
        lambda rows: len(rows) == after["fills"],
        "重启后成交恢复",
    )
    proof["terminal_engine_closed"] = {
        "same_core_pid": pid,
        "before_ns": before["mono_ns"],
        "after_ns": after["mono_ns"],
    }
    control("cancel")
    control("exit")
    flat = wait_for(
        snapshot,
        lambda v: (
            v["active_combos"] == 0 and all(p["quantity"] == 0 for p in v["positions"])
        ),
        "独立归零",
    )
    wait_for(
        lambda: engine.get_all_positions(),
        lambda rows: all(p.volume == 0 for p in rows),
        "VeighNa持仓归零",
    )
    assert flat["margin"] == 0 and flat["frozen"] == 0
    proof["flat"] = {
        k: flat[k]
        for k in (
            "orders",
            "fills",
            "reconciliations",
            "positions",
            "equity",
            "margin",
            "frozen",
            "available",
        )
    }
    print("CONTROLS_RECONNECT_AND_FLAT_VERIFIED", flush=True)
    control("speed", speed=0)
    final = wait_for(
        item, lambda v: v["status"] in ("completed", "failed"), "完整历史运行结束", 220
    )
    assert final["status"] == "completed", final.get("error")
    proof["run"] = run
    proof["output"] = final["output"]
    proof["final"] = final["snapshot"]
    assert len(engine.get_all_trades()) == final["snapshot"]["fills"]
    assert len({t.vt_tradeid for t in engine.get_all_trades()}) == len(
        engine.get_all_trades()
    )
    # HTTP终态可能先于VeighNa事件队列消费，等待客户端真实缓存追上最后一帧。
    account = wait_for(
        lambda: engine.get_all_accounts()[0],
        lambda account: (
            abs(account.balance - final["snapshot"]["equity"]) < 0.01
            and abs(account.available - final["snapshot"]["available"]) < 0.01
        ),
        "期末资金进入VeighNa缓存",
    )
    proof["status"] = "passed"
finally:
    if engine:
        engine.close()
    if ssh.poll() is None:
        ssh.terminate()
        ssh.wait(timeout=5)
    args.evidence.parent.mkdir(parents=True, exist_ok=True)
    args.evidence.write_text(
        json.dumps(proof, ensure_ascii=False, indent=2), encoding="utf8"
    )
print(
    json.dumps(
        {
            "status": proof["status"],
            "run": run,
            "orders": proof["final"]["orders"],
            "fills": proof["final"]["fills"],
        },
        ensure_ascii=False,
    ),
    flush=True,
)
