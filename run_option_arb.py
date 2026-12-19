"""运行个人VeighNa策略终端；先配置本地数据目录，再导入VeighNa。"""

import argparse
import json
import os
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--connection", type=Path, help="管理服务生成的连接文件，仅本机保存，不纳入Git"
    )
    parser.add_argument(
        "--state-directory",
        type=Path,
        default=Path(__file__).resolve().parent / "build/terminal-state",
    )
    args = parser.parse_args()
    connection = (
        json.loads(args.connection.resolve().read_text(encoding="utf8"))
        if args.connection
        else None
    )
    state = args.state_directory.resolve()
    (state / ".vntrader").mkdir(parents=True, exist_ok=True)
    os.chdir(state)
    from vnpy.event import EventEngine
    from vnpy.trader.engine import MainEngine
    from vnpy.trader.ui import create_qapp
    from option_arb_terminal.gateway import StrategyGateway
    from option_arb_terminal.cache import install_cache_reset
    from option_arb_terminal.window import TerminalWindow

    app = create_qapp("Option Arb Terminal")
    event_engine = EventEngine()
    engine = MainEngine(event_engine)
    engine.add_gateway(StrategyGateway)
    install_cache_reset(engine, event_engine)
    window = TerminalWindow(engine, event_engine, connection)
    window.show()
    app.exec()


if __name__ == "__main__":
    main()
