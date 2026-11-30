"""One slow MCP tool must not freeze every other caller (30 Nov 2026): a
12-name on-demand income scan held FastMCP's event loop for ~15 minutes and
get_health timed out behind it."""
import time

import anyio
import pytest

pytest.importorskip("mcp")

from tradepro_strategies.mcp import tools as t  # noqa: E402
from tradepro_strategies.mcp.server import _run_sync_tools_off_the_loop  # noqa: E402


def _server():
    from mcp.server.fastmcp import FastMCP
    mcp = FastMCP("t")
    _run_sync_tools_off_the_loop(mcp)

    @mcp.tool()
    def slow(seconds: float = 1.0) -> str:
        """slow"""
        time.sleep(seconds)
        return "slow done"

    @mcp.tool()
    def fast() -> str:
        """fast"""
        return "fast done"

    return mcp


def test_a_fast_call_returns_while_a_slow_one_runs():
    mcp = _server()
    done: dict = {}

    async def main():
        t0 = time.perf_counter()

        async def call(name, args):
            await mcp.call_tool(name, args)
            done[name] = time.perf_counter() - t0

        async with anyio.create_task_group() as tg:
            tg.start_soon(call, "slow", {"seconds": 1.0})
            await anyio.sleep(0.05)
            tg.start_soon(call, "fast", {})

    anyio.run(main)
    assert done["fast"] < 0.5 < done["slow"]


def test_the_schema_still_comes_from_the_original_signature():
    mcp = _server()
    tools = anyio.run(mcp.list_tools)
    slow = next(x for x in tools if x.name == "slow")
    assert "seconds" in slow.inputSchema["properties"]


def test_on_demand_refuses_more_names_than_the_cap_and_names_the_batches(monkeypatch):
    from tradepro_strategies import income_spreads as I
    monkeypatch.setattr(t, "_api_base", lambda: "http://x")
    monkeypatch.setattr(t, "_resolve_api_token", lambda: "tok")
    monkeypatch.setattr(I, "settings", lambda b, k: dict(I.DEFAULTS))
    called = []
    monkeypatch.setattr(I, "scan", lambda *a, **k: called.append(1))
    r = t.income_scan("on_demand", "V,JNJ,PG,KO,HD,AAPL")
    assert r["ok"] is False and not called
    assert "'AAPL,HD,JNJ,KO', 'PG,V'" in r["error"]
    r = t.income_scan("on_demand", "")
    assert r["ok"] is False and "Name the symbols" in r["error"]
