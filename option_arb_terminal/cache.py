"""运行切换时在VeighNa事件线程清理本适配器缓存，避免旧账户污染新视图。"""

from .gateway import EVENT_RESET


def install_cache_reset(main_engine, event_engine):
    def reset(event):
        oms = main_engine.get_engine("oms")
        for name in (
            "ticks",
            "orders",
            "trades",
            "positions",
            "accounts",
            "contracts",
            "quotes",
            "active_orders",
            "active_quotes",
        ):
            cache = getattr(oms, name)
            for key, value in list(cache.items()):
                if value.gateway_name == "OPTION_ARB":
                    del cache[key]
        oms.offset_converters.pop("OPTION_ARB", None)

    event_engine.register(EVENT_RESET, reset)
