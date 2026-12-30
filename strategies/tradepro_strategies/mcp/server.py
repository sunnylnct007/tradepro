"""FastMCP server registering tools, resources, and decomposition prompts.

Two transports, two surfaces:

  `tradepro-mcp`       stdio, FULL surface — Claude Desktop on the Mac.
  `tradepro-mcp-http`  streamable-HTTP, READ-ONLY — the deployed
                       endpoint any remote agent (claude.ai in the
                       browser, another Claude Code) connects to.

The read-only surface is not a convention, it is enforced: see
MUTATING_TOOLS and _apply_read_only below. Anything that moves a
position, rewrites strategy config, or writes a shared store is
removed from the registry before the server ever binds a port.
"""
from __future__ import annotations

import json
from typing import Any

from . import tools as t
from . import verify as v
from .session import instrumented, session, session_path
from .trace import new_trace, AnswerTrace, TRACE_ROOT


# Tools removed from the READ-ONLY (remote HTTP) surface. Each one
# either moves a position, changes what the desk will trade, or writes
# a store something else reads. Money-touching entries first.
#
# This list is the security boundary for the public endpoint. Adding a
# tool that mutates anything means adding it HERE in the same commit.
MUTATING_TOOLS = frozenset({
    # --- moves a position / places or cancels an order -----------------
    "approve_paper_order",        # releases a pending order to the broker
    "reject_paper_order",
    "set_paper_placement_mode",   # flips manual -> auto placement
    "close_option_leg",
    "flatten_short_options",
    "run_paper_session",          # spawns tradepro-paper as a subprocess
    # --- changes what the desk will trade ------------------------------
    "apply_paper_override",       # PAUSE/RESUME/VETO/FORCE_CLOSE
    "configure_paper_llm_gate",
    "update_paper_strategy_config",
    # --- writes a shared store -----------------------------------------
    "record_strangle_manual_trade",  # books a REAL trade into the record
    "run_comparison",                # push=True overwrites the compare
                                     # cache the Compare page renders
})

# Per-process trace bookkeeping. Verb-shaped names, no shared state —
# they write only this process's own trace file, so they survive the
# tripwire below.
_READ_ONLY_TRACE_TOOLS = frozenset({
    "begin_trace", "record_step", "finalize_trace",
})

# Owner inputs — the ONE write the remote reviewing agent is given (owner,
# 28 Nov 2026: "ensure the update functionality is available to claude for
# review"). It writes only the display-only fields in owner_inputs.FIELDS
# (cash available, hike odds, per-contract put decisions), validated, dated
# and audit-logged; nothing that places, sizes or releases an order reads
# them. Named here so the verb tripwire below still catches every other set_*.
_REMOTE_OWNER_INPUT_TOOLS = frozenset({"set_owner_input"})

# Default-deny backstop. A denylist alone fails open: rename
# `flatten_short_options` and it silently reappears on the public
# endpoint. Any surviving tool whose name starts with a mutating verb
# and is not explicitly exempted aborts startup instead.
_MUTATING_VERBS = (
    "apply_", "approve_", "arm_", "cancel_", "close_", "configure_",
    "delete_", "disarm_", "execute_", "flatten_", "place_", "record_",
    "reject_", "reset_", "set_", "submit_", "update_",
)


def _apply_read_only(mcp) -> list[str]:
    """Strip the mutating tools, then prove none got through.

    Raises RuntimeError rather than serving a surface we cannot vouch
    for — a public endpoint that can flatten the book is worse than no
    public endpoint.
    """
    present = {tool.name for tool in mcp._tool_manager.list_tools()}

    # A name in the denylist that is no longer registered means the tool
    # was renamed or dropped. Fail loudly: the rename may have landed a
    # mutating tool back on the surface under a new name.
    stale = MUTATING_TOOLS - present
    if stale:
        raise RuntimeError(
            "MUTATING_TOOLS names tools that are no longer registered: "
            f"{sorted(stale)}. A rename? Update MUTATING_TOOLS in the "
            "same commit as the rename."
        )

    for name in sorted(MUTATING_TOOLS):
        mcp.remove_tool(name)

    survivors = {tool.name for tool in mcp._tool_manager.list_tools()}
    leaked = sorted(
        name for name in survivors
        if name.startswith(_MUTATING_VERBS) and name not in _READ_ONLY_TRACE_TOOLS
        and name not in _REMOTE_OWNER_INPUT_TOOLS
    )
    if leaked:
        raise RuntimeError(
            f"read-only surface still exposes mutating-looking tools: {leaked}. "
            "Add each to MUTATING_TOOLS, or to _READ_ONLY_TRACE_TOOLS if it "
            "genuinely writes nothing shared."
        )
    return sorted(survivors)


def _run_sync_tools_off_the_loop(mcp) -> None:
    """ONE SLOW TOOL FROZE EVERY CALLER (30 Nov 2026). FastMCP (mcp 1.27)
    calls a plain `def` tool directly ON the event loop, and every tool here
    is a plain `def`. A 12-name on-demand income scan (~20 s a name) therefore
    held the loop: get_health, quotes and every other agent's call timed out
    for ~15 minutes while the API itself answered in 0.1 s.

    Re-point `mcp.tool` so each sync tool is registered as an async wrapper
    that runs it in a worker thread. functools.wraps keeps `__wrapped__`, so
    FastMCP still reads the ORIGINAL signature for the tool's schema. Async
    tools pass through untouched. The session trace is already lock-guarded."""
    import functools
    import inspect

    import anyio

    register = mcp.tool

    def tool(*args: Any, **kwargs: Any):
        reg = register(*args, **kwargs)

        def deco(fn):
            if inspect.iscoroutinefunction(fn):
                return reg(fn)

            @functools.wraps(fn)
            async def off_loop(*a: Any, **k: Any) -> Any:
                return await anyio.to_thread.run_sync(functools.partial(fn, *a, **k))

            return reg(off_loop)

        return deco

    mcp.tool = tool


def build_server(read_only: bool = False, **fastmcp_kwargs):
    """Construct and return the FastMCP server. Lazily imports so the
    package can be loaded without mcp installed (e.g. for tests).

    read_only=True removes every tool in MUTATING_TOOLS — the surface
    served over HTTP to remote agents. Extra kwargs (host, port,
    stateless_http, ...) pass straight through to FastMCP.
    """
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("tradepro", **fastmcp_kwargs)
    _run_sync_tools_off_the_loop(mcp)
    # Touch the session so its file exists from process start, even
    # before the LLM has called anything — gives the operator something
    # to tail while waiting for the first tool call.
    session()

    # ---- TOOLS (LLM-callable functions) -----------------------------------

    @mcp.tool()
    @instrumented("get_swing_candidates")
    def get_swing_candidates() -> str:
        """Swing (mean-reversion) candidates. The strategy is STOPPED (owner,
        14 Nov 2026) and nothing publishes the list: the response says
        retired/stale with the reason and carries NO candidates. Read `stale`
        first. For what it used to say, see the archive (get_candidate_log)."""
        return _json(t.get_swing_candidates())

    @mcp.tool()
    @instrumented("get_momentum_signal")
    def get_momentum_signal() -> str:
        """TODAY's signal from the core engine (monthly momentum rotation):
        BUY / SELL / HOLD rows, each with its reason, and what the IBKR paper
        account did about it (waiting, ordered, filled). Holdings carry their
        entry, last close, P&L and the 20% trailing-stop price. Published by
        the paper sleeve every 15 minutes; check generated_at_utc for age."""
        return _json(t.get_momentum_signal())

    @mcp.tool()
    @instrumented("get_panel_snapshot_status")
    def get_panel_snapshot_status() -> str:
        """Whether the nightly one-file price snapshot exists and is usable:
        when it was built, how many symbols, the last date it holds. Call this
        when backtest_momentum_rotation keeps answering "warming": with a
        usable snapshot the load takes seconds; without one the whole bar
        store is read and that can take half an hour on this server."""
        return _json(t.get_panel_snapshot_status())

    @mcp.tool()
    @instrumented("get_market_movers")
    def get_market_movers(limit: int = 25) -> str:
        """Today's biggest gainers and losers across every harvested stock —
        the latest 5-minute close against the previous session's settled
        close, with 52-week range and volume against the same time of day.
        The market's list, NOT a signal: no strategy has judged these names.
        Read `not_ranked` before trusting a thin list: it names the stocks
        left out and why (no bars today, bars behind, or a stored daily close
        older than the previous session). Check `stale` and `bar_time_ny`."""
        return _json(t.get_market_movers(limit))

    @mcp.tool()
    @instrumented("backtest_momentum_rotation")
    def backtest_momentum_rotation(overrides: dict | None = None) -> str:
        """Backtest the monthly momentum rotation (the core engine, owner spec
        12 Nov 2026) on TradePro's golden store, 2008 to now. Pass NO overrides
        for the pre-registered design. Overrides are Params fields, e.g.
        {"top_n": 12, "trailing_stop": null, "lookbacks": [126],
        "market_filter": "none", "rebalance_day": 0}. Returns account metrics
        (the engine at <=50% of NLV), SPY, SPY at the same 50% budget, an
        equal-weight hold of the universe, activity and the last rebalances.
        Universe = TradePro's daily-harvest symbols with a sector label, filtered
        at each rebalance (252 days of history, close > $10, $20M median traded
        value). Those symbols were chosen in 2026 and include no delisted names,
        so results are survivor-biased — say so when quoting any number.
        Computes only; never trades.

        IF THE ANSWER HAS status "warming": nothing ran. The price history is
        loading (seconds with the nightly snapshot); call again with the same arguments
        after `retry_after_s`. Every answer carries `allowed`, the exact
        override names. The ones asked for most: top_n, lookbacks (sessions,
        e.g. [63,126,252]), skip_recent (sessions skipped at the end of each
        lookback), market_filter ("spy200" or "none"), stock_trend_filter,
        sector_cap (max picks per sector), corr_cap (e.g. 0.7: skip a name
        that moves with one already picked), trailing_stop, vol_target,
        base_allocation, rebalance_day, rebalance_every ("monthly",
        "biweekly", "weekly"), entry_above_sma50, min_ret_3m, start, end, and
        symbols (a list of tickers to use INSTEAD of the default universe —
        funds included; get_backtest_universe lists what is held; there is no
        point-in-time universe here). `data` in the answer names any ticker
        never eligible and why. For many combinations use
        sweep_momentum_rotation."""
        return _json(t.backtest_momentum_rotation(overrides))

    @mcp.tool()
    @instrumented("compare_momentum_rotation_variants")
    def compare_momentum_rotation_variants(variants: list[dict]) -> str:
        """Run up to 40 momentum-rotation variants on the same data (one load)
        and return EVERY row with the count — report them all, never only the
        best. Each variant is an overrides dict as in backtest_momentum_rotation;
        {} is the decided design. A setting that only works at one exact value
        fails the spec's robustness gate. status "warming" means nothing ran:
        call again with the same variants after `retry_after_s`."""
        return _json(t.compare_momentum_rotation_variants(variants))

    @mcp.tool()
    @instrumented("sweep_momentum_rotation")
    def sweep_momentum_rotation(grid: dict, base: dict | None = None, periods: list | None = None,
                                skip: int = 0) -> str:
        """Run EVERY combination of a grid of rotation settings in one call,
        over the full period and any sub-periods, beside the control.

        grid:    {"corr_cap": [0.6, 0.7, 0.8], "top_n": [3, 5, 6]} = 9 combinations
                 (null is a value: "trailing_stop": [0.15, 0.2, null]).
        base:    overrides shared by every run AND the control, e.g. a custom
                 universe {"symbols": ["SPY","QQQ","TLT","GLD"]}.
        periods: [["2008-01-01","2017-12-31"], ["2018-01-01", null]] — the
                 full period is always run as well.

        Returns the control per period, every combination per period, and each
        row's difference from the control (CAGR points, Sharpe, drawdown
        points). It stops after about 35 seconds: when `complete` is false,
        call again with the SAME arguments and skip=`next_skip`. Setting names
        are in `allowed`. `data` lists names never eligible and why, names
        that only became eligible part-way (`eligible_from`), and names with
        no sector label (sector_cap does not count those).

        Funds and other tickers: any name in get_backtest_universe can go in
        `symbols`. The stop, volatility target and market filter were chosen
        on single stocks — vary them in the grid rather than assume they fit.
        Default universe and any list you choose are today's names: results
        are leads, not evidence, until tested point-in-time. Report the number
        of combinations tested with any row you quote. Computes only."""
        return _json(t.sweep_momentum_rotation(grid, base, periods, skip))

    @mcp.tool()
    @instrumented("get_price_panel")
    def get_price_panel(symbols: list[str], start: str | None = None, end: str | None = None,
                        freq: str = "W", field: str = "total_return") -> str:
        """Closing prices for a list of tickers as CSV text (`csv`: a date
        column, then one column per ticker) — for building and testing your
        OWN strategy in your own sandbox. Paste `csv` into a file there.

        freq:  "W" last session of each week (default), "M" of each month,
               "D" daily. field: "total_return" (dividends reinvested: use
               for returns and signals) or "raw" (the traded price).
        An answer carries at most ~12,000 values. When `complete` is false,
        call again with start=`next_start` and append the rows. Fifteen funds
        weekly from 2006 is two calls; monthly is one; daily is about seven —
        use daily only when the rule needs it (a 200-day average is close to
        a 40-week one).

        History runs from 2006. get_backtest_universe lists every ticker held.
        `price_convention_pending` names tickers whose 2025-26 prices may
        still carry small seams. Single stocks here are today's names, not a
        point-in-time universe: a stock result is a lead, not evidence.
        Read-only."""
        return _json(t.get_price_panel(symbols, start, end, freq, field))

    @mcp.tool()
    @instrumented("get_backtest_universe")
    def get_backtest_universe(symbols: list[str] | None = None) -> str:
        """Which tickers a backtest can use: each name in the nightly price
        snapshot with first bar, last bar, sector label, and whether it is in
        the rotation's default universe. Pass `symbols` to check a list before
        a run — `not_held` names the ones with no history here. Read-only."""
        return _json(t.get_backtest_universe(symbols))

    @mcp.tool()
    @instrumented("get_symbol_outlook")
    def get_symbol_outlook(symbols: list[str]) -> str:
        """What the SWING rule HAS DONE on these names — a distribution, never a
        forecast. Read `estimate_is_supported` FIRST: below 30 instances the
        mean is WITHHELD on purpose and only the range is shown, because an
        average of eleven trades is anecdote. A name with little history is not
        a bad name — it is a name this rule has no record on. The pooled 21,948
        trades are the evidence; one name is context."""
        return _json(t.get_symbol_outlook(symbols))

    @mcp.tool()
    @instrumented("simulate_signals")
    def simulate_signals(strategy: str = "all", days: int = 0) -> str:
        """WOULD THE PUBLISHED SIGNALS HAVE MADE MONEY? Replays the signal
        archive through each strategy's OWN exit rules against the golden bar
        store — never the broker, whose book has been corrupted twice. Closed
        trades, open marks and unmeasured signals are reported separately;
        re-derivable by anyone, which is what makes it trustworthy."""
        return _json(t.simulate_signals(strategy or "all", days or None))

    @mcp.tool()
    @instrumented("get_strategy_rules")
    def get_strategy_rules(strategy: str = "") -> str:
        """THE RULE ITSELF — entry, exit and every constant, read from the LIVE
        code at call time. get_research_studies says a strategy passed its
        gates; this says what the strategy DOES, so the two can be checked
        against each other. They have diverged twice here. Carries `measured_on`
        (a gate result describes the universe it ran over) and `caveats` naming
        what the headline hides — including momentum's gates being measured on
        256 symbols while it screens 956."""
        return _json(t.get_strategy_rules(strategy or None))

    @mcp.tool()
    @instrumented("get_research_studies")
    def get_research_studies(verdict: str = "") -> str:
        """THE EVIDENCE REGISTER — every pre-registered study and its verdict.
        Read this BEFORE calling any strategy proven. Gates were committed to git
        BEFORE each run, so every claim is checkable with `git show <sha>`. A
        strategy absent from this list has NO graded evidence behind it."""
        return _json(t.get_research_studies(verdict or None))

    @mcp.tool()
    @instrumented("get_name_context")
    def get_name_context(symbols: list[str]) -> str:
        """What we KNOW about specific names — and what we do NOT. History depth,
        staleness, where the rule stands, that name's own record under it,
        earnings proximity and CURRENT fundamentals. No score, no verdict: the
        judgement stays with the caller."""
        return _json(t.get_name_context(symbols))

    @mcp.tool()
    @instrumented("get_put_check")
    def get_put_check(symbols: list[str], otm_pct: float = 0.10, dte: int = 30) -> str:
        """Is THIS name a sensible put-sell? Trend, IV vs realised, earnings inside
        the hold, fundamentals, and the OUTCOME HISTORY — how often that put
        expired worthless, was assigned, or touched the strike, split by tenor
        from weekly to 45 sessions. Numbers only, no verdict. No premium assumed."""
        return _json(t.get_put_check(symbols, otm_pct, dte))

    @mcp.tool()
    @instrumented("get_post_earnings_puts")
    def get_post_earnings_puts() -> str:
        """TODAY's post-earnings PUT candidates. UNPROVEN — passed 8/8 gates with
        a NAMED weak pass (W6 on nine events). Live signals Aug to Dec 2026 graded:
        55 trades, 85.5% won, +0.24% a trade. On PAPER only for the January 2027
        season; paper trades: get_candidate_log('post_earnings_puts_paper').
        Paper trades are graded at expiry, single put beside the bought-put
        version, with real and estimated quotes counted: `paper.results`.
        A short put is an OBLIGATION: assigned, it buys 100 shares at the strike."""
        return _json(t.get_post_earnings_puts())

    @mcp.tool()
    @instrumented("get_candidate_log")
    def get_candidate_log(strategy: str, days: int = 90) -> str:
        """What a screen PUBLISHED day by day — the forward-test record, not
        orders. The get_*_candidates tools show only TODAY and are overwritten
        each run; this is the append-only history."""
        return _json(t.get_candidate_log(strategy, days))

    @mcp.tool()
    @instrumented("get_momentum_candidates")
    def get_momentum_candidates() -> str:
        """Momentum pullback candidates. The strategy is STOPPED (14 Nov 2026,
        winding down open positions only) and nothing publishes the list: the
        response says retired/stale with the reason and carries NO candidates.
        Read `stale` first. Not the momentum ROTATION engine (get_momentum_signal)."""
        return _json(t.get_momentum_candidates())

    @mcp.tool()
    @instrumented("get_tradeable_universe")
    def get_tradeable_universe() -> str:
        """The 244 symbols we trade and why each is in — price, turnover,
        history, data quality, coverage. Every exclusion carries its reason, so
        "why isn't X on the screen" is always answerable."""
        return _json(t.get_tradeable_universe())

    @mcp.tool()
    @instrumented("evaluate_swing_symbol")
    def evaluate_swing_symbol(symbol: str) -> str:
        """Does the Swing rule fire on this symbol today, HOW FAR from firing if
        not, and how has the rule actually done on it? Includes a sample-size
        caveat: below 10 trades a symbol cannot be called better or worse than
        average however flattering its record looks."""
        return _json(t.evaluate_swing_symbol(symbol))

    @mcp.tool()
    @instrumented("get_forward_test_status")
    def get_forward_test_status() -> str:
        """The Swing paper forward test, and what a NORMAL result looks like —
        simulated and recorded BEFORE the window opened. There is a 1-in-5
        chance 12 weeks loses money while the strategy works exactly as
        measured, so a losing quarter is not evidence of failure."""
        return _json(t.get_forward_test_status())

    @mcp.tool()
    @instrumented("list_universes")
    def list_universes() -> str:
        """Available comparator universes (etf_us_core, etf_uk_core, etc.)
        with their freshness. Call this first if you don't know which
        universe a symbol belongs to."""
        return _json(t.list_universes())

    @mcp.tool()
    @instrumented("get_compare")
    def get_compare(
        universe: str,
        top_n: int = 20,
        fields: str | None = None,
        strip_bloat: bool = True,
    ) -> str:
        """Ranked-comparison payload for a universe — MCP-sized by default.

        Defaults are tuned to fit Claude's tool-result limit on busy
        universes (etf_uk_core with 13 ETFs × 5 strategies = 65 rows
        of full envelopes blows past 1 MB). Override the defaults if
        you specifically need verbose context:

          top_n=0 → return all rows (no truncation; only safe on small
            universes — uk_ftse100_sample produces ~100 rows).
          strip_bloat=False → keep the per-row verbose blocks
            (decision_trace, news, rationale, regimes, fundamentals,
            historical_earnings, swing_score, horizon_classification).
            Together they're ~20 KB per row.
          fields="symbol,bucket,stats,current_action" → return ONLY
            those fields per row. Overrides strip_bloat. Identity +
            citation fields (symbol, strategy, _source) are always
            kept so citations still work.

        For deep per-symbol context, prefer get_market_state /
        get_news_with_sentiment / get_regime_history on the symbols
        you actually want to drill into.

        Cite a number as `tradepro://compare/<universe>/rows[<i>]/<field>`.
        """
        # top_n=0 sentinel → no truncation (None on the tools side).
        effective_top_n: int | None = top_n if top_n > 0 else None
        return _json(t.get_compare(
            universe,
            top_n=effective_top_n,
            fields=fields,
            strip_bloat=strip_bloat,
        ))

    @mcp.tool()
    @instrumented("symbol_workup")
    def symbol_workup(symbol: str) -> str:
        """The decision brief for one symbol: state+triggers, per-symbol
        calibration (n disclosed), options context, vitals, today-vs-market,
        journal, and what the desk cannot know. The analyst surface."""
        return _json(t.symbol_workup(symbol))

    @mcp.tool()
    @instrumented("preearnings_status")
    def preearnings_status(symbol: str = "MU") -> str:
        """Pre-earnings watch engine state for one symbol: config, last
        evaluation, fired alerts, board row and live options context
        (IV term structure, event premium, P/C OI, top OI strikes).
        The verification surface for the per-symbol spec engine."""
        return _json(t.preearnings_status(symbol))

    @mcp.tool()
    @instrumented("preearnings_evaluate")
    def preearnings_evaluate(symbol: str = "MU") -> str:
        """Run one pre-earnings evaluation NOW (same code as the 5-min
        schedule) — returns action, detail and the full gate trace.
        Sends nothing, saves nothing: a pure verification read."""
        return _json(t.preearnings_evaluate(symbol))

    @mcp.tool()
    @instrumented("get_option_chain_context")
    def get_option_chain_context(symbol: str, anchor_date: str = "") -> str:
        """Captured option chain, aggregated: per-expiry ATM IV + implied
        move (term structure), event premium vs the next confirmed print,
        P/C OI ratio, top OI strikes near spot. Context, never direction.
        anchor_date (YYYY-MM-DD): today or earlier = the chain AS CAPTURED on
        or before that day (store keeps ~90 days readable); a future date =
        the print date for the event premium."""
        return _json(t.get_option_chain_context(symbol, anchor_date or None))

    @mcp.tool()
    @instrumented("get_market_state")
    def get_market_state(symbol: str, lookback_days: int = 365) -> str:
        """Live market state for any ticker on demand — price vs
        SMA200, RSI, drawdown, 52w-high distance, momentum, plus the
        rule-based decision_trace. Use this when the symbol isn't in
        any cached universe.
        """
        return _json(t.get_market_state(symbol, lookback_days))

    @mcp.tool()
    @instrumented("get_news_with_sentiment")
    def get_news_with_sentiment(symbol: str, limit: int = 8) -> str:
        """Recent headlines + LLM-scored sentiment per headline. IBKR is the
        main feed; each item carries `source_label` ("IBKR · Dow Jones",
        "Finnhub"). `news_read.note` says when IBKR failed and another feed
        filled in. 7-day rolling summary included. Cite individual headlines as
        `live://news/<symbol>/items[<i>]`."""
        return _json(t.get_news_with_sentiment(symbol, limit))

    @mcp.tool()
    @instrumented("get_intraday_setups")
    def get_intraday_setups() -> str:
        """Intraday setups forming (rules 7 and 2 conditions as of the last
        harvested 5m bar; 29 names; NOT a signal — verdict-tagged; no orders)."""
        return _json(t.get_intraday_setups())

    @mcp.tool()
    @instrumented("get_sector_washout_candidates")
    def get_sector_washout_candidates() -> str:
        """Sector-washout PAPER forward test: market gate, each sector fund's
        trigger conditions, today's triggers and names, open/closed paper
        baskets and the record against the fixed bars. "market gate off" when
        SPY is not above its 200-day average. A list; no orders."""
        return _json(t.get_sector_washout_candidates())

    @mcp.tool()
    @instrumented("get_swing_playbook")
    def get_swing_playbook() -> str:
        """The owner's swing playbook on PAPER: the nightly log (switches,
        fast-lane and trend-lane names, open/closed log trades) and the two
        IBKR PAPER order lanes (buys, holdings, round trips, each beside the
        log's booking of the same trade). Failed its daily-close backtest."""
        return _json(t.get_swing_playbook())

    @mcp.tool()
    @instrumented("get_four_asset_core")
    def get_four_asset_core() -> str:
        """The four-asset core on IBKR PAPER (FOUR_ASSET_GBP_V1, PASS on 4 of 5
        gates): CSP1, EQQQ, IBTL, SGLN at 25% each, in pounds. Value, gain,
        weights, orders working, the monthly ledger, distributions and issues.
        Paper only; review end of March 2027."""
        return _json(t.get_four_asset_core())

    @mcp.tool()
    @instrumented("get_relative_drop_orders")
    def get_relative_drop_orders() -> str:
        """Relative-drop PAPER orders (IBKR paper only, $2,000 a trade, at most
        5 open): today's buys with order state, holdings with the session each
        sells in, closed trades. Execution practice on an unproven rule."""
        return _json(t.get_relative_drop_orders())

    @mcp.tool()
    @instrumented("get_shadow_books")
    def get_shadow_books() -> str:
        """Shadow books scoreboard (SHADOW_BOOKS_V1): swing, momentum pullback,
        defensive rotation, SPY<200d intraday tag, and `relative_drop` with
        its names (paper buys at the next open, open, closed) — frozen rules
        replayed nightly, NO orders, verdicts against pre-registered marks.
        An unproven paper record is not a recommendation."""
        return _json(t.get_shadow_books())

    @mcp.tool()
    @instrumented("option_contracts")
    def option_contracts(symbol: str = "") -> str:
        """Stored IBKR option contract IDs: which names hold resolved contracts for
        expiries 14 to 60 days out, on which sides, and when IBKR last confirmed them.
        No symbol: one row per name and side, plus the owner's names that are missing
        a side. With a symbol: every stored contract with its conid. Identifiers only,
        no prices. Read only."""
        return _json(t.option_contracts(symbol or None))

    @mcp.tool()
    @instrumented("trade_list")
    def trade_list(symbols: str = "", all_rows: bool = False, shortlist: bool = False) -> str:
        """THE one list for credit spreads: every name on the owner's lists (then the scan's
        other names and the stored IBKR screen names), a put row and a call row each, with ONE
        result (READY / CLOSE / CHECK / NO) and ONE reason. Four ordered checks: data, earnings
        before expiry, the existing price rule, and similar movers (credit at least 1.5 times
        the average loss of stocks that were moving about as much). READY only on IBKR quotes
        read in the current session; CLOSE gives the credit needed. A `warning` at the top means
        the live price read was short: say so, and never report "nothing today" from that list. Chart readings, the desk
        verdict and news sit under `info` and never change a result or the order. Read this
        first, before spread_candidates, desk_verdicts or levels_board. Checks frozen until
        the 29 Jan 2027 review. Screening rules, not a proven edge. Places nothing. shortlist=true: at most 15 pairs, best credit over minimum credit first, each with the
        short, long and underlying contract IDs and the minimum credit at five share prices,
        for pricing elsewhere when TradePro's prices are dark; it answers even when the live
        run has failed. """
        return _json(t.trade_list(symbols or None, all_rows, shortlist))

    @mcp.tool()
    @instrumented("spread_candidates")
    def spread_candidates(symbols: str = "", max_loss_gbp: float = 0) -> str:
        """Credit spreads, puts and calls (`side` P/C), that PASS the owner's price rule (credit ≥ 1.5×
        the historical break-even, ≥ 10% of width, max loss ≤ £3,000): the
        best per name and side across every captured chain. Calls only
        when the price has rallied to just under its 20/50-day average. Trend, earnings, held
        names and quote quality are WARNINGS on the row, not blocks. No
        symbols = the published list; symbols (≤ 8) = run now. The pair per
        name has the highest credit ÷ break-even, not the largest credit
        (`why_this_pair`); `choices` = the same name at a smaller max loss.
        max_loss_gbp = each name's best pair within that loss (default
        1500; 3000 = the rule's ceiling).
        `top` = at most 5 rows with the usual reasons to drop a row applied (near the
        52-week high, daily downtrend, earnings before expiry, strike inside the nearest
        swing); `left_out_of_top` on each row says why it is not there.
        `list` = live (IBKR quotes read this session by the 09:50 / 11:30 / 14:30 New York run,
        under 3 hours old, up to 45 names, `quote_time_utc` per row) or nightly
        (stored closing quotes: confirm a row with spread_recheck; `live_list` says
        why the live one is not served). Places nothing."""
        return _json(t.spread_candidates(symbols or None, max_loss_gbp if max_loss_gbp and max_loss_gbp > 0 else None))

    @mcp.tool()
    @instrumented("put_repair")
    def put_repair() -> str:
        """Repair scanner: every UNDERWATER live short put with the call credit
        spreads (same expiry, short call at or above the put strike and the
        price) whose max loss is covered by the put's premium — ranked by
        credit ÷ width, or 'none passes'. Each row: mid and bid/ask credit,
        max loss, flags (green/red close, near the 20/50-day average,
        long-term hold, earnings inside), and P&L at expiry at five prices
        against the put alone. Flags are conditions met, not instructions.
        Built nightly from the last statement; quotes name their source.
        Places nothing."""
        return _json(t.put_repair())

    @mcp.tool()
    @instrumented("put_floors")
    def put_floors() -> str:
        """Floors for live short puts that carry an earnings report: for each,
        2–3 lower puts of the same expiry with cost (ask and mid), max loss
        before and after, P&L at a −20% and −35% gap, cost per dollar of loss
        removed, the close-outright cost, and timing (ready on a green close;
        do it today within 10 sessions of the report). Earnings dates are
        marked calendar or ESTIMATE. Built nightly after the capture; quotes
        name their source. Places nothing."""
        return _json(t.put_floors())

    @mcp.tool()
    @instrumented("spread_recheck")
    def spread_recheck(symbol: str, side: str, expiry: str, short_strike: float, long_strike: float) -> str:
        """Re-price ONE spread from spread_candidates at IBKR's LIVE chain and
        run the same rule: does it still pass now? side P or C, expiry
        YYYY-MM-DD. Returns verdict (PASSES / DOES NOT PASS / NOT CHECKED),
        the reasons, live price, credit (mid and bid/ask), distance, max loss,
        chance of profit, and `market_open` — outside US hours the quotes are
        the last IBKR holds, not a live market. Read-only; places nothing."""
        return _json(t.spread_recheck(symbol, side, expiry, short_strike, long_strike))

    @mcp.tool()
    @instrumented("income_scan")
    def income_scan(mode: str = "latest", symbols: str = "") -> str:
        """Options Income Engine scan (put credit spreads + the cash-secured
        alternative, INCOME_PUT_SPREADS_V1). mode="latest" = last scheduled
        scan; mode="on_demand" = run now for `symbols` with live IBKR quotes
        (slow, no orders). Every gate's number is on the row; rejections
        carry reasons. TradePro never places; stage G is on approval."""
        return _json(t.income_scan(mode, symbols or None))

    @mcp.tool()
    @instrumented("events_for_contract")
    def events_for_contract(symbol: str, expiry: str) -> str:
        """Events inside an option's life (earnings, catalysts, FOMC, CPI,
        jobs) between today and the expiry; `verified` + `gaps` carried."""
        return _json(t.events_for_contract(symbol, expiry))

    @mcp.tool()
    @instrumented("earnings_moves")
    def earnings_moves(symbol: str, back_days: int = 760) -> str:
        """The symbol's realised moves on its past earnings prints (report
        dates from the store; non-earnings shocks excluded by construction)."""
        return _json(t.earnings_moves(symbol, back_days))

    @mcp.tool()
    @instrumented("covered_calls")
    def covered_calls() -> str:
        """Share lots' cover, roll flags on short calls, ~0.30Δ proposals
        into strength with strike vs cost basis. Read-only."""
        return _json(t.covered_calls())

    @mcp.tool()
    @instrumented("owner_inputs")
    def owner_inputs() -> str:
        """The owner inputs the desk waits on (cash available, FOMC hike odds,
        per-contract put decisions) with the date each was set and the recent
        changes. Read-only."""
        return _json(t.owner_inputs())

    @mcp.tool()
    @instrumented("set_owner_input")
    def set_owner_input(field: str, value: Any, reason: str, contract: str | None = None) -> str:
        """Record ONE owner input. field: cash_available_usd (US dollars) | account_value_usd (US dollars) | account_floor_gbp (pounds) |
        fomc_hike_odds_pct (0–100) | trade_fit_symbol (a ticker to score and
        harvest daily; prefix '-' to remove) | put_override (value ACCEPT, CLOSE, HOLD,
        ROLL or CLEAR; contract = the put-book row's contract) | spread_rule
        (an object of any of expectancy_multiple 1–5, min_credit_share 0–0.5,
        min_credit_usd 0–20, max_loss_gbp 100–20000: the owner's "makes money
        on average" rule that spread_check grades on). A reason is required.
        price_level (value 'SKHY >= 137' or 'SNOW <= 250' to store an alert
        level, 'CANCEL <id>' to cancel one; the reason is the note the alert
        email carries, e.g. 'close the 160 put when green').
        Display-only / advisory inputs: the put book, cash calendar, stress
        test and spread_check read them; nothing that places an order does. Dated and
        audit-logged; takes effect at the next live-risk publish (a price
        level: at the watcher's next 15-minute check)."""
        return _json(t.set_owner_input(field, value, reason, contract))

    @mcp.tool()
    @instrumented("price_levels")
    def price_levels() -> str:
        """The owner's stored price levels: active, recently reached and
        cancelled, with the note each carries. A watcher checks them every 15
        minutes in the US regular session and emails once when one is reached.
        Alerts on the owner's own levels, not signals; nothing is placed.
        Set one with set_owner_input(field='price_level', value='SKHY >= 137',
        reason='what it is for'). Read-only."""
        return _json(t.price_levels())

    @mcp.tool()
    @instrumented("levels_board")
    def levels_board(symbols: str = "") -> str:
        """Technical FACTS for the names the owner watches: trend description,
        distance to the 20-, 50- and 200-day averages, RSI(14), the day's move
        against the sector fund, the price now, and each stored price level
        with how far away it is. Names: those with a level, the want-to-own
        list, plus any in `symbols` (comma-separated). Not buy signals: no
        technical entry rule has passed a pre-registered test here (see
        get_research_studies). Computed on demand; read-only."""
        return _json(t.levels_board(symbols))

    @mcp.tool()
    @instrumented("daily_pack")
    def daily_pack(section: str | None = None, symbol: str | None = None) -> str:
        """START HERE for a desk review. The daily analysis pack (pre-market,
        midday, after the close): decisions needed, book exposure + stress,
        every position, symbol technicals/RS/sector regime, volatility,
        triggers, income, data freshness, owner inputs — finished numbers,
        not broker calls. section: decisions | book | positions | symbols |
        volatility | triggers | income | freshness | owner_inputs; or symbol
        for one row. Read-only."""
        return _json(t.daily_pack(section, symbol))

    @mcp.tool()
    @instrumented("trade_fit")
    def trade_fit(symbol: str) -> str:
        """Is this a trade, and which kind? One symbol scored against each
        setup type with every condition's number; best fit or no trade;
        evidence status; sector-cap block. Display only. Read-only."""
        return _json(t.trade_fit(symbol))

    @mcp.tool()
    @instrumented("fomc_stress")
    def fomc_stress() -> str:
        """Live book under base / hawkish / dovish scenarios vs the floor,
        next FOMC/CPI dates, index implied moves. Read-only."""
        return _json(t.fomc_stress())

    @mcp.tool()
    @instrumented("desk_verdicts")
    def desk_verdicts(symbols: str = "") -> str:
        """One verdict per candidate: BUY / WAIT / NO / CANNOT TELL with a
        level, a stop, targets and a one-line reason (daily downtrend,
        earnings, short-term lower highs, news, too extended, then the two
        setups; first match wins). JUDGEMENT RULES, NOT A TESTED EDGE: say
        "not proven" with any row you quote. Do not give a BUY that this list
        shows as WAIT or NO without saying why. symbols: optional,
        comma-separated; a name not on the nightly list is judged on demand.
        The owner's live book is NOT read: do not present a row as checked
        against his holdings. Whether to trade it live is his decision; this places nothing."""
        return _json(t.desk_verdicts(symbols))

    @mcp.tool()
    @instrumented("core_candidates")
    def core_candidates() -> str:
        """Nightly core-building list: names in an uptrend (above 50- and
        200-day, sector fund above its 50-day), outside any over-cap segment
        of the live book, with dip and earnings flags and today's market
        state. Says what is tested and what is context. Places nothing."""
        return _json(t.core_candidates())

    @mcp.tool()
    @instrumented("book_risk")
    def book_risk() -> str:
        """Daily book risk check on the live book: daily risk by segment,
        named falls and a rally vs the floor (options repriced, volatility
        raised), the fall that first breaches the floor, first trims and the
        scenarios after them. Proposals only; places nothing. Read-only."""
        return _json(t.book_risk())

    @mcp.tool()
    @instrumented("put_book")
    def put_book() -> str:
        """Live short puts classified by the owner's policy (close / repair /
        hold-accept / hold), cheap-exit triggers, cash calendar by month vs
        the reserve, hedge coverage gap. Read-only."""
        return _json(t.put_book())

    @mcp.tool()
    @instrumented("get_market_light")
    def get_market_light() -> str:
        """The desk's market light, GREEN / AMBER / RED, labelled "not proven",
        from the last close: SPY and QQQ against their 200-day, QQQ against its
        50-day, VIX over 5 sessions, the share of S&P 500 members above their
        50-day, and the macro regime. Each input comes with its value and the
        close that would flip it. RED means "no full-size new buys; no new
        cash-secured puts". Also returns the watchlist momentum top 10: the
        desk's list names ranked by the mean of their 3-, 6- and 12-month
        returns, with next earnings and today's desk verdict. Display only;
        the four-asset core ignores the light. Read-only."""
        return _json(t.get_market_light())

    @mcp.tool()
    @instrumented("pre_trade_check")
    def pre_trade_check(trade: str, purpose: str = "", done_today: str = "", price: float = 0, stop: float = 0,
                        override_reason: str = "") -> str:
        """Run BEFORE proposing or agreeing to ANY trade in the owner's live
        account: sale, trim, short, purchase or option. Answers STOP /
        CANNOT TELL / CAUTION / CLEAR with the reason and number for each
        check. STOP IS FINAL for that trade: do not argue around it.
        purpose: REQUIRED for a trade that opens or adds: "hedge" or "bet".
        Hedge = a bought put or put spread only (no short call leg), entered on
        a green day (STOP after a -2% index day). Bet = shares or bought calls
        need a desk BUY; a credit spread must PASS spread_check.
        Daily structure comes first: a stock purchase in a daily downtrend is a
        STOP; a short call (or call credit spread) on a name in a daily uptrend
        is a STOP unless the name is at resistance AND shares cover the call.
        Also: would it leave a short call uncovered, open a short, sit within
        2 sessions of the name's or its group leader's earnings, follow a
        report in the last 5 sessions (CAUTION: the move is the earnings
        reaction), breach the short-put limits, crowd one group, or sell over
        a third of a holding in one day. CLEAR means nothing was found
        against it, NOT that it is a good trade. Places nothing.
        trade: "SELL 25 MU" | "BUY 100 ORCL" | "SELL 1 MU 2027-02-19 900C" |
        "SELL 2 AMD 2027-01-15 400P/380P" (spread: first strike takes the action).
        done_today: trades ALREADY made since the last close, same format,
        separated by ";". The book is the last end-of-day statement, so always
        ask the owner for these and pass them. price: per share (else the latest
        is used). stop: optional, shows the loss at the stop in pounds.
        override_reason: ONLY when the owner himself says he is going ahead
        against a STOP: his one-line reason, logged and counted
        ("overrides_this_month"). Never fill it in for him."""
        return _json(t.pre_trade_check(trade, done_today, price, stop, purpose, override_reason))

    @mcp.tool()
    @instrumented("live_book_exposure")
    def live_book_exposure() -> str:
        """Live book in dollar-delta by segment (gross long, hedges, net, % of
        NAV, 1% move, per-segment cap flags, named gaps). Read-only; from the
        latest live-risk publish."""
        return _json(t.live_book_exposure())

    @mcp.tool()
    @instrumented("income_monitor")
    def income_monitor(mode: str = "latest") -> str:
        """Income engine monitor: open spreads with exit level, spread mid as
        % of credit and keyed alerts (TAKE_PROFIT / EXIT_NEXT_SESSION /
        GAMMA_RISK / LEDGER_MISMATCH). ledger_check = the ledger against the
        live book's legs and IBKR's fills report, run with every publish: a
        trade the account no longer holds is closed from its fills, or flagged
        with its price alerts withheld. mode="now" recomputes with live quotes
        and runs no ledger check."""
        return _json(t.income_monitor(mode))

    @mcp.tool()
    @instrumented("income_ledger")
    def income_ledger() -> str:
        """Income engine ledger: recorded spreads and hedges, open max loss by
        sector against the caps, realised income vs the 10%/yr target.
        ledger_check = the last comparison with IBKR (live book legs + fills),
        with the day of the book and the days the fills report covered; null
        means unverified, not agreed."""
        return _json(t.income_ledger())

    @mcp.tool()
    @instrumented("get_ibkr_fyi")
    def get_ibkr_fyi(max_items: int = 20) -> str:
        """IBKR FYIs — IBKR's own alerts on the session's holdings (analyst
        rating changes, corporate actions, account notices). Not general news.
        `account` names whose holdings. ok=false = could NOT be read."""
        return _json(t.get_ibkr_fyi(max_items))

    @mcp.tool()
    @instrumented("get_market_news")
    def get_market_news(category: str = "general", limit: int = 20) -> str:
        """Market-wide news. category `briefing` = the Briefing.com market
        column from IBKR, full text in `text` (read this first for the day's
        market); `top` = IBKR top headlines; general | forex | crypto | merger
        = Finnhub headlines. ok=false with a reason means the feed could NOT
        be read; that is not the same as a quiet day. Cite as
        `live://market_news/<category>` or `.../items[<i>]`."""
        return _json(t.get_market_news(category, limit))

    @mcp.tool()
    @instrumented("get_ibkr_headlines")
    def get_ibkr_headlines(symbol: str, limit: int = 50) -> str:
        """IBKR headlines for one name (Dow Jones, Briefing and the other
        feeds the paper login carries), newest first, up to 100. Raw: no
        other feed mixed in; use this to read the news on a name. `route` = `gateway` means the stored read taken before the
        US open (`read_at_utc`); later headlines are not in it. Only names on
        the candidate lists are covered. Insider share filings are dropped
        and a repeated headline is listed once with `repeats`. `score` on an
        item is a local model's reading (about / direction / sentiment -1..1):
        INFORMATION ONLY, not tested against later price moves, never a
        reason to trade or to hold back. ok=false = could NOT be read, which
        is not a quiet tape. Cite as `live://ibkr/headlines/<symbol>/items[<i>]`."""
        return _json(t.get_ibkr_headlines(symbol, limit))

    @mcp.tool()
    @instrumented("get_ibkr_news_read_status")
    def get_ibkr_news_read_status() -> str:
        """When the IBKR Gateway headline read last ran, whether it worked
        (`last_run`), and whether a requested read is waiting (`request` =
        none | pending | expired)."""
        return _json(t.get_ibkr_news_read_status())

    @mcp.tool()
    @instrumented("request_ibkr_news_read")
    def request_ibkr_news_read() -> str:
        """Ask for a fresh IBKR headline read over the Gateway (the same as
        the desk's "Read now" button). It leaves a request; the owner's Mac
        picks it up within about 2 minutes and the read takes about 3, during
        which the PAPER API session is paused. Allowed mid-session for a
        short read; refused from 45 minutes before the US open to 45 after
        it, from 45 minutes before the close to 10 after it, and around
        timed jobs that need the API. Then
        poll get_ibkr_news_read_status. Reads headlines only: PAPER login, no
        orders, nothing from the live account."""
        return _json(t.request_ibkr_news_read())

    @mcp.tool()
    @instrumented("get_regime_history")
    def get_regime_history(
        universe: str,
        symbol: str,
        strategy: str | None = None,
    ) -> str:
        """How a symbol's strategy survived past stress windows
        (GFC, COVID, 2022 rate shock, etc.). If strategy is omitted,
        returns the best-ranked strategy's regime history."""
        return _json(t.get_regime_history(universe, symbol, strategy))

    @mcp.tool()
    @instrumented("get_strategy_leaderboard")
    def get_strategy_leaderboard(
        universe: str,
        symbol: str,
        metric: str = "sharpe",
    ) -> str:
        """Per-symbol strategy leaderboard — the answer to "which
        strategy is doing best on this symbol?". Sorts every strategy
        cell for the symbol by sharpe (default), cagr_pct, or
        max_drawdown_pct and returns the ranked list with action
        labels collapsed to BUY / SELL / HOLD-IN / HOLD-OUT and a
        delta vs the buy-and-hold null model.

        Each row carries `excluded_for_fit` (true when the strategy
        is structurally incompatible with the symbol's factor type —
        e.g. RSI mean-reversion on MTUM) so the LLM can flag "this
        strategy is the top of the list by Sharpe BUT shouldn't vote
        here" instead of recommending a tactically wrong signal.

        Cite individual entries as
        `tradepro://compare/<universe>/leaderboard/<symbol>/strategies[<i>]`.
        """
        return _json(t.get_strategy_leaderboard(universe, symbol, metric))

    @mcp.tool()
    @instrumented("get_instrument_fit")
    def get_instrument_fit(symbol: str) -> str:
        """Instrument-strategy fit classification: which factor type
        is this symbol (momentum / value / quality / low_vol /
        broad_equity / bond / commodity / crypto / single_stock / ...)
        and which TradePro strategies are structurally incompatible
        with that classification.

        Use this BEFORE recommending or rejecting a strategy on a
        specific symbol — the consensus engine already filters
        incompatible votes, but the LLM should be able to explain
        *why* a strategy was suppressed (e.g. "RSI mean-reversion
        was excluded on MTUM because MTUM is a momentum-factor ETF
        and elevated RSI is what it's designed to have").

        Cite as `tradepro://instruments/<symbol>/factor_type`.
        """
        return _json(t.get_instrument_fit(symbol))

    @mcp.tool()
    @instrumented("get_portfolio")
    def get_portfolio() -> str:
        """User's open Trading 212 positions with unrealised P&L per
        row. Each position carries `yahooSymbol` so you can chain
        into get_compare / evaluate_symbols for today's verdict on
        the same ticker. Returns enabled=false when T212 isn't
        configured — surface that to the user instead of guessing."""
        return _json(t.get_portfolio())

    @mcp.tool()
    @instrumented("get_portfolio_status")
    def get_portfolio_status() -> str:
        """Trading 212 connection health: configured / reachable /
        authenticated / mode (demo|live). Use this when get_portfolio
        looks empty to distinguish 'no positions' from 'creds missing'."""
        return _json(t.get_portfolio_status())

    @mcp.tool()
    @instrumented("get_portfolio_signals")
    def get_portfolio_signals(horizon: str = "1y") -> str:
        """Per-position BUY_MORE / HOLD / TRIM recommendations across
        the user's T212 portfolio. Combines current positions (from
        get_portfolio) with today's compare verdict per symbol and
        runs the analyse_holding engine — same logic the dashboard
        and email digest use. Sorted TRIM → BUY_MORE → HOLD so the
        most time-sensitive calls come first.

        horizon ∈ {"6mo", "1y", "3y", "5y"} — picks the threshold
        profile (6mo is most reactive, 5y most patient). Default 1y."""
        return _json(t.get_portfolio_signals(horizon))

    @mcp.tool()
    @instrumented("get_horizon_signals")
    def get_horizon_signals(symbol: str) -> str:
        """Three independent horizon verdicts for one symbol — swing
        (1-8w), long-term (6-18mo), passive (3-5y). Each has its own
        0-8 score, BUY/WATCH/AVOID/N/A signal, reasons list and
        optional entry note. Single-stock symbols return signal
        N/A on the passive horizon (use long-term instead).

        Use when the user asks 'is X a good buy' WITHOUT specifying
        timeframe — the answer differs by horizon and this tool
        surfaces all three in one call. TRADEPRO-SPEC-001 §6.3."""
        return _json(t.get_horizon_signals(symbol))

    @mcp.tool()
    @instrumented("get_hypothetical_return")
    def get_hypothetical_return(
        symbol: str,
        from_date: str,
        to_date: str | None = None,
        quantity: float | None = None,
    ) -> str:
        """"If I'd bought <symbol> on <from_date>, what would my return
        be as of <to_date> (default today)?" Uses split + dividend
        adjusted closes, so a 4-for-1 split mid-hold doesn't break the
        math — return reflects the position you'd actually hold today.

        Returns: buy/sell prices, total return %, annualised return
        (when held >= 30 days), peak/trough between the dates, max
        drawdown, dollar return when `quantity` is given.

        from_date and to_date are YYYY-MM-DD. If the market was closed
        on from_date, the next trading day is used (response says so).
        Cite as `tradepro://hypothetical/<symbol>/<from>/<to>`."""
        return _json(t.get_hypothetical_return(symbol, from_date, to_date, quantity))

    @mcp.tool()
    @instrumented("search_t212_instruments")
    def search_t212_instruments(query: str, limit: int = 10) -> str:
        """Search Trading 212's instruments registry — verifies a
        symbol is tradeable in the user's T212 account. Use before
        recommending a ticker the user might want to actually buy."""
        return _json(t.search_t212_instruments(query, limit))

    @mcp.tool()
    @instrumented("get_wheel_board")
    def get_wheel_board() -> str:
        """Latest options-wheel screen board: every candidate's premium
        (source-labeled live/carried), vega gate, eligibility + blocks,
        and the SHORT-DATED tier where the standard band conflicted with
        a confirmed earnings date. The desk's current actionable view."""
        return _json(t.get_wheel_board())

    @mcp.tool()
    @instrumented("get_earnings_calendar")
    def get_earnings_calendar(symbol: str, back_days: int = 30, ahead_days: int = 90) -> str:
        """Confirmed earnings dates for a symbol from the central store
        (nightly bulk harvest). Empty events from a fresh store = verified
        absence, not missing data."""
        return _json(t.get_earnings_calendar(symbol, back_days, ahead_days))

    @mcp.tool()
    @instrumented("get_paper_ledger")
    def get_paper_ledger() -> str:
        """Is a PAPER strategy making money? Realised P&L from BROKER-CONFIRMED
        fills only, attributed by the placement record (strategy_id), per
        broker and currency — never blended. Fills a reconciler wrote to make
        the OMS match the broker are `assumedFills`: counted, never money.
        Fills with no strategy are `unattributed`, their own line. There is no
        open/unrealised figure on purpose — a mark is not a result."""
        return _json(t.get_paper_ledger())

    @mcp.tool()
    @instrumented("get_events")
    def get_events(symbol: str, days: int = 60) -> str:
        """Every KNOWN dated event between today and today+days for this
        symbol and for the market — earnings, FOMC, CPI, jobs, elections,
        ex-dividend, owner-added notes. This is the check OWNER BASICS 3
        requires before any short option is proposed: NAME each event inside
        the expiry window; default to an expiry that clears it; if proposing
        across one, say why. Read `verified` first — an empty list with
        verified=false means the calendar could not be checked, not clear."""
        return _json(t.get_events(symbol, days))

    @mcp.tool()
    @instrumented("get_straddle_scan")
    def get_straddle_scan() -> str:
        """Latest earnings-straddle scan — implied move vs the name's own
        historical print moves (edge_ratio) with per-gate verdicts.
        OBSERVATIONAL ONLY: its pre-registered gates have not cleared;
        never present rows as trade recommendations."""
        return _json(t.get_straddle_scan())

    @mcp.tool()
    @instrumented("get_option_quotes")
    def get_option_quotes(symbol: str, days: int = 5) -> str:
        """Own-captured option quotes (bid/ask/delta/IV/OI per contract per
        day) for one underlying — the forward dataset for future options
        backtests. Capture began 13 Aug 2026; coverage grows daily."""
        return _json(t.get_option_quotes(symbol, days))

    @mcp.tool()
    @instrumented("get_data_readiness")
    def get_data_readiness() -> str:
        """Is the data there, and since when — one row per dataset with a
        usable yes/no, the newest data in it, and when it stopped being
        usable. Check this BEFORE treating any screen output as tradeable;
        never present figures from a dataset marked unusable without saying
        so and quoting brokenSince."""
        return _json(t.get_data_readiness())

    @mcp.tool()
    @instrumented("data_reload")
    def data_reload(resolution: str, from_date: str, to_date: str, symbols: str = "") -> str:
        """Reload or backfill the bar store for a date range on AWS (IBKR
        only, one at a time). resolution 1d | 5m; dates YYYY-MM-DD; symbols
        comma-separated or blank for the harvest list. 5m reaches back to 2016.
        Check progress with data_reload_status."""
        return _json(t.data_reload(resolution, from_date, to_date, symbols))

    @mcp.tool()
    @instrumented("data_reload_status")
    def data_reload_status() -> str:
        """Recent bar-store reloads started from the desk or data_reload:
        range, symbols, running / complete / partial, and the log stream."""
        return _json(t.data_reload_status())

    @mcp.tool()
    @instrumented("get_wheel_candidate")
    def get_wheel_candidate(symbol: str) -> str:
        """Drill-down on ONE wheel candidate: every figure WITH the arithmetic
        that produced it, the gate-by-gate ledger (threshold vs actual, where
        'unknown' is distinct from 'fail'), the name's own history of moving
        far enough to be assigned, and the short-dated tier evaluation. Use
        this to answer "why is/isn't X a candidate" with checkable numbers."""
        return _json(t.get_wheel_candidate(symbol))

    @mcp.tool()
    @instrumented("get_backtest_results")
    def get_backtest_results(limit: int = 5) -> str:
        """Wheel-backtest gate runs: code SHA, which PRE-REGISTERED gates file
        graded them, per-window results and every gate verdict, plus the modelling
        caveats. Thresholds were committed before the numbers existed. Always
        quote the caveats when citing a result."""
        return _json(t.get_backtest_results(limit))

    @mcp.tool()
    @instrumented("get_health")
    def get_health() -> str:
        """Is the API up, which build is deployed, is the database reachable.
        The Mac worker and its comparison caches are RETIRED and reported as
        such. `mcp_tools` is every tool THIS server offers right now: one named
        there that you cannot see means your client holds an old tool list
        (remove and re-add the connector), NOT that the deploy failed.
        For whether DATA is current use get_data_readiness."""
        names = sorted(x.name for x in mcp._tool_manager.list_tools())
        return _json({**t.get_health(), "mcp_tools": {"count": len(names), "names": names}})

    @mcp.tool()
    @instrumented("ibkr_feed_dark_spells")
    def ibkr_feed_dark_spells(days: int = 7) -> str:
        """When the IBKR paper login served TradePro no prices: one row per dark
        spell from the health check's run log (every 15 minutes), with start, end,
        minutes, how many checks it covers and the check's own reason, plus the
        share of checks that were dark by New York hour. Times are bounds: a spell
        starts between the last good check and the first dark one. Use it to
        compare dark spells with when another program used the same IBKR login."""
        return _json(t.ibkr_feed_dark_spells(days))

    @mcp.tool()
    @instrumented("get_process_status")
    def get_process_status(days: int = 7) -> str:
        """Status of every process: one row per process, host and kind with its
        last run, status and message, its last clean run, and how many runs
        were not ok in 24 hours. Not-ok rows first. Nightly steps are process
        'harvest-daily' with the step name as kind and how long it took. Use
        this for "is everything running"; get_data_readiness for whether the
        DATA is current. A process that stopped writing is absent, not red."""
        return _json(t.get_process_status(days))

    @mcp.tool()
    @instrumented("get_strategy_trades")
    def get_strategy_trades(book: str = "", date_from: str = "", date_to: str = "", forward: bool = True,
                            by: str = "spy_state", filters: str = "", rows: int = 50) -> str:
        """One trade log for every recorded strategy, each trade labelled with the
        market, sector and stock conditions at its signal. Answers "which strategy
        works in which market": per book, the record and one cell per value of
        `by` (market_trend, volatility, day_type, sector_selloff, spy_state,
        spy_vol_third, sector_trend, atr_third, stock_trend, earnings_near).
        Cells under 30 closed trades show a count only. forward=true is trades
        since the log started (22 Dec 2026); false is history; never added
        together. filters: "label=value,label=value". No orders."""
        return _json(t.get_strategy_trades(book, date_from, date_to, forward, by, filters, rows))

    @mcp.tool()
    @instrumented("get_swing_exit_pairs")
    def get_swing_exit_pairs(forward: bool = True) -> str:
        """The swing book's trades under two exits, in pairs: the live exits (20-day
        mean, 8% stop, 20 sessions) against the same exits with a 5-session limit
        (GATED_DIP_PAPER_V1 section 5b). Same entries. Gives each exit's average
        on trades closed under both, the difference, how often the 5-session exit
        was better, and the same by entry gate. Under 30 pairs: count only.
        forward=true is trades signalled from 30 Dec 2026; false is history; never
        added together. A record only, no orders."""
        return _json(t.get_swing_exit_pairs(forward))

    @mcp.tool()
    @instrumented("get_paper_spread_book")
    def get_paper_spread_book() -> str:
        """The paper put-spread book: spreads the frozen put-spread rule would
        have opened, from in-session IBKR quotes, with no orders. Today's
        signals, open spreads and their marks, the record by arm, exit and
        fill, progress to the first read and the verdict, and missed days.
        The rule failed its backtest; this is the forward record of it."""
        return _json(t.get_paper_spread_book())

    @mcp.tool()
    @instrumented("get_fundamentals")
    def get_fundamentals(symbol: str) -> str:
        """Fundamentals for a single ETF or stock — expense ratio,
        AUM, dividend yield, top-10 holdings, sector weights,
        inception date, summary. Pulls live; cite each field as
        `live://fundamentals/<SYMBOL>/<field>`. Use this to answer
        the long-term-investing questions the BUY/WAIT classifier
        deliberately doesn't ('is this fund expensive?', 'what am I
        actually exposed to?'). Pair with `evaluate_symbols` for the
        full structural-vs-timing picture."""
        return _json(t.get_fundamentals(symbol))

    # ---- Paper trading: orders, fills, snapshots, backtest reports ----

    @mcp.tool()
    @instrumented("get_pending_orders")
    def get_pending_orders() -> str:
        """Paper orders awaiting human approval in manual placement
        mode. Each row has orderId, symbol, side, qty, t212Ticker,
        emit price + state. Pair with approve_paper_order /
        reject_paper_order to act on them."""
        return _json(t.get_pending_orders())

    @mcp.tool()
    @instrumented("approve_paper_order")
    def approve_paper_order(order_id: str) -> str:
        """Approve a Pending paper order — PLACES the market order
        against the configured Trading 212 account (demo or live per
        Trading212__Mode). This is a real action; only call after the
        user confirms. Returns the post-approval order row."""
        return _json(t.approve_paper_order(order_id))

    @mcp.tool()
    @instrumented("reject_paper_order")
    def reject_paper_order(order_id: str, reason: str | None = None) -> str:
        """Reject a Pending paper order. Records the rejection + reason
        on the orders log; no T212 call is made."""
        return _json(t.reject_paper_order(order_id, reason))

    @mcp.tool()
    @instrumented("list_orders")
    def list_orders(symbol: str | None = None, limit: int = 100) -> str:
        """Most-recent orders from the event-sourced orders log.
        Optional symbol filter. Each row carries the strategy, side,
        qty, emit timestamp and the auditable decision_trace."""
        return _json(t.list_orders(symbol, limit))

    @mcp.tool()
    @instrumented("get_order")
    def get_order(order_id: str) -> str:
        """One order + its fills, joined. Use to drill into a specific
        order and trace why the strategy fired."""
        return _json(t.get_order(order_id))

    @mcp.tool()
    @instrumented("get_paper_snapshot")
    def get_paper_snapshot(session_label: str | None = None) -> str:
        """Latest paper-engine snapshot for one session (positions +
        fills + P&L), OR the list of recent sessions when session_label
        is None. Powers the Live tab on the Paper page."""
        return _json(t.get_paper_snapshot(session_label))

    @mcp.tool()
    @instrumented("get_paper_backtest_reports")
    def get_paper_backtest_reports(report_id: str | None = None, limit: int = 50) -> str:
        """When report_id is None, list the most-recent paper-trading
        backtest reports. When given, return the full report (per-
        strategy equity curve, drawdown, fills). The Backtest page
        uses these to compare strategies on the same symbol+range."""
        return _json(t.get_paper_backtest_reports(report_id, limit))

    @mcp.tool()
    @instrumented("list_paper_strategies")
    def list_paper_strategies() -> str:
        """Catalog of registered paper-trading strategies the Mac
        engine has pushed. Empty until tradepro-paper-strategies-push
        runs once on the Mac."""
        return _json(t.list_paper_strategies())

    # ---- Bar cache (Phase B-1/B-2/B-3 trustworthy data layer) ----------
    # Bar cache — read surface and provider visibility over the golden store.
    # bar_cache_get_bars is the generic fetch path (any provider chain).

    @mcp.tool()
    @instrumented("bar_cache_health")
    def bar_cache_health(
        canonical: str | None = None,
        asset_class: str | None = None,
    ) -> str:
        """Per-symbol coverage snapshot from the trustworthy bar
        cache: last fetch result, last provider, coverage start/end
        dates, missing days count. Optional filters narrow to one
        symbol or asset class.

        Use this when the user asks "is SPY's data healthy?" or
        "what symbols do we have cached?". Returns count=0 when
        nothing has been fetched yet — that's the empty cache, not
        an error. Cite as `tradepro://bar-cache/health[/<canonical>]`."""
        return _json(t.bar_cache_health(canonical, asset_class))

    @mcp.tool()
    @instrumented("bar_cache_events")
    def bar_cache_events(
        canonical: str | None = None,
        asset_class: str | None = None,
        result: str | None = None,
        limit: int = 50,
    ) -> str:
        """Recent fetch telemetry from the bar cache. One row per
        BarStore.get() call: provider chain tried, result (complete /
        fetched_partial / rate_limited / etc.), latency, error class.

        Use this to answer "did SPY refresh today?", "are we seeing
        rate limits from yfinance?", or to investigate why a fetch
        returned partial data. Filter by result to find specific
        failure modes (e.g. result='rate_limited' surfaces every
        429 the cache absorbed).

        Cite individual events as
        `tradepro://bar-cache/events/<canonical>/<id>`."""
        return _json(t.bar_cache_events(canonical, asset_class, result, limit))

    @mcp.tool()
    @instrumented("bar_cache_provider_preferences")
    def bar_cache_provider_preferences(
        asset_class: str | None = None,
        resolution: str | None = None,
    ) -> str:
        """Provider chain configured per (asset_class, resolution).
        This is what BarStore consults on every fetch — editing this
        in the Settings UI changes routing on the next call within
        ~60s. Includes the backend's `valid_providers` allow-list so
        you can validate a chain edit before suggesting it.

        Use this when the user asks "what providers are wired in?"
        or wants to know why yfinance is being tried before IG.
        Cite as `tradepro://bar-cache/provider_preferences`."""
        return _json(t.bar_cache_provider_preferences(asset_class, resolution))

    @mcp.tool()
    @instrumented("bar_cache_list_asset_classes")
    def bar_cache_list_asset_classes() -> str:
        """Asset-class plugins registered in the local Python process.
        Each plugin declares its schema (column set + version),
        supported resolutions, and integrity rules. Today: us_etf
        only (Phase B-4 adds us_equity + fx_spot).

        Use this when the user asks "what can the cache hold?" or
        you need to validate `asset_class` before calling
        bar_cache_get_bars. Cite as
        `tradepro://bar-cache/asset_classes`."""
        return _json(t.bar_cache_list_asset_classes())

    @mcp.tool()
    @instrumented("bar_cache_list_providers")
    def bar_cache_list_providers() -> str:
        """Provider plugins registered in the local Python process:
        **yfinance**, **ig** (IG /prices), and **ibkr** (Interactive
        Brokers via ib_insync). Each row includes the documented max
        history per resolution — ibkr gives ≈1 year of 1m bars vs
        yfinance's 7-day cap. Use this to explain what providers are
        available or to validate a chain edit before suggesting it to
        the operator.

        Cite as `tradepro://bar-cache/providers`."""
        return _json(t.bar_cache_list_providers())

    @mcp.tool()
    @instrumented("bar_cache_get_bars")
    def bar_cache_get_bars(
        canonical: str,
        asset_class: str,
        resolution: str,
        from_date: str,
        to_date: str | None = None,
        allow_partial: bool = False,
        summary_only: bool = True,
    ) -> str:
        """Fetch bars through the trustworthy cache.

        Returns a SUMMARY by default (rows count, coverage_complete,
        provider chain tried, partitions used). Pass
        ``summary_only=False`` to also include first-5 + last-5 rows
        as samples — most analysis questions don't need the full
        frame back through the LLM.

        ``from_date`` / ``to_date`` are YYYY-MM-DD; ``to_date``
        defaults to today (UTC).

        DEFAULT IS FAIL-LOUD: a coverage gap raises a structured
        error with error_class + retry_strategy + remediation.
        Set ``allow_partial=True`` to opt into partial reads (the
        BarFrame.coverage_complete flag tells you what you got).

        First call may hit a provider (HTTP + atomic write); second
        call within the cache is a pure cache hit (typically tens of
        ms). Telemetry lands in bar_cache_events on every call so
        the cockpit can see what the LLM asked for. Cite as
        `tradepro://bar-cache/bars/<canonical>/<asset_class>/`
        `<resolution>/<from>_<to>`."""
        return _json(t.bar_cache_get_bars(
            canonical=canonical,
            asset_class=asset_class,
            resolution=resolution,
            from_date=from_date,
            to_date=to_date,
            allow_partial=allow_partial,
            summary_only=summary_only,
        ))

    # ---- IBKR live passthrough — query the IBKR account + harvested store ----
    # TradePro is the broker-agnostic brain; these expose IBKR (the hands) via
    # it so any LLM can pull live positions/orders/account + real candles + the
    # harvest coverage + OMS reconciliation on the fly.

    @mcp.tool()
    @instrumented("get_ibkr_positions")
    def get_ibkr_positions() -> str:
        """Live IBKR account positions (golden source): symbol, quantity (neg =
        short), avg cost, current price, unrealised P&L, currency."""
        return _json(t.get_ibkr_positions())

    @mcp.tool()
    @instrumented("get_ibkr_orders")
    def get_ibkr_orders(limit: int = 100) -> str:
        """Recent IBKR orders (open + terminal): side, qty, state, broker id."""
        return _json(t.get_ibkr_orders(limit))

    @mcp.tool()
    @instrumented("get_ibkr_account_summary")
    def get_ibkr_account_summary() -> str:
        """IBKR account balances/summary: net liquidation, cash, buying power."""
        return _json(t.get_ibkr_account_summary())

    @mcp.tool()

    @mcp.tool()
    @instrumented("get_ibkr_price_history")
    def get_ibkr_price_history(symbol: str, period: str = "1y", bar: str = "1d") -> str:
        """ON-DEMAND IBKR price history via the Web API (live, any US symbol) —
        for symbols not harvested or an ad-hoc range."""
        return _json(t.get_ibkr_price_history(symbol, period, bar))

    @mcp.tool()
    @instrumented("get_reconciliation_status")
    def get_reconciliation_status() -> str:
        """Golden-source OMS reconciliation per broker: open sells checked,
        auto-settled, and fail-loud drift the reconciler couldn't safely settle."""
        return _json(t.get_reconciliation_status())

    @mcp.tool()
    @instrumented("get_ibkr_quote")
    def get_ibkr_quote(symbol: str, fields: str | None = None) -> str:
        """Live L1 + rich IBKR snapshot for a symbol: last, bid/ask (+sizes),
        change, volume, day + 52w range, IV/IV-rank, dividend yield — the latest
        quote/orderbook. Never a fabricated price (404/502 when unavailable).
        When IBKR serves no price in session (`marketData.state` = dark),
        `fallback` holds Yahoo's last price with its time and age: it can lag
        15 minutes and has no bid/ask, so say it is Yahoo when you quote it."""
        return _json(t.get_ibkr_quote(symbol, fields))

    # ---- Strangle decision history --------------------------------------
    #
    # Owner, 31 Aug 2026: "i need to be able to see these decisions for the
    # daily ones so i can ask another agent to verify how we doing with this
    # strategy", and the standing rule it stated — "MCP is by default needed
    # for all". Anything the desk can show, a reviewing agent must be able to
    # query.

    @mcp.tool()
    @instrumented("get_strangle_decisions")
    def get_strangle_decisions(market: str = "", days: int = 30,
                               decision: str = "") -> str:
        """Daily index-strangle decisions with the REASONS behind them —
        including STAND-ASIDES, which are the rows that show whether the
        volatility gate is set correctly. Each row carries the inputs the
        decision turned on, so it can be re-judged later."""
        return _json(t.get_strangle_decisions(market, days, decision))

    @mcp.tool()
    @instrumented("get_strangle_decision_summary")
    def get_strangle_decision_summary(days: int = 30) -> str:
        """Per-market tally of strangle decisions: evaluated, traded, DECLINED,
        provisional, graded. Declined is reported alongside traded because the
        gate is the strategy — a summary of only the trades cannot say whether
        it is set right."""
        return _json(t.get_strangle_decision_summary(days))

    @mcp.tool()
    @instrumented("get_strangle_live_pnl")
    def get_strangle_live_pnl(days: int = 1) -> str:
        """The strangle desk's P&L RIGHT NOW — closed trades PLUS the live broker
        mark on whatever is still open. Use this for "how are we doing"; the
        decision log alone only knows about positions that have already closed.
        `total` is null when the open half could not be read: that means UNKNOWN,
        not flat. Always read `warnings` before quoting the number."""
        return _json(t.get_strangle_live_pnl(days))

    @mcp.tool()
    @instrumented("get_strangle_stats")
    def get_strangle_stats(days: int = 90) -> str:
        """Strangle desk statistics over a window: gated vs shadow, by close
        trigger, by market, plus the manual India book per currency. Read
        `caveats` FIRST — they say what the sample cannot support. Win rates are
        WITHHELD below a stated minimum rather than quoted thin, and there is no
        single all-in total because the automated desk is paper USD and the
        manual book is real INR."""
        return _json(t.get_strangle_stats(days))

    # ---- Closing option positions ---------------------------------------
    #
    # Owner, 31 Aug 2026: "u shd be able to close them". TradePro could open a
    # short option but had no way to close a single one — every option path
    # assumed a matched pair, so three short puts had to be closed by hand in
    # the portal. Exposed over MCP alongside the endpoints because a capability
    # a reviewing agent cannot reach is the same as one that does not run.

    @mcp.tool()
    @instrumented("get_open_option_positions")
    def get_open_option_positions() -> str:
        """Open OPTION positions on the PAPER account with P&L — the closeable
        set. NOT the owner's live book: for that use put_book and
        live_book_exposure (nightly statement). Read from the broker, not the OMS. Negative quantity means SHORT, which
        is normal here, and a short gains when the price FALLS."""
        return _json(t.get_open_option_positions())

    @mcp.tool()
    @instrumented("close_option_leg")
    def close_option_leg(symbol: str, expiry: str, strike: float,
                         right: str, contracts: int = 1) -> str:
        """Buy back ONE short option contract (paper only). REFUSES unless the
        account is actually short it — otherwise the same BUY would OPEN A LONG
        instead of closing anything. expiry=YYYY-MM-DD, right=P or C."""
        return _json(t.close_option_leg(symbol, expiry, strike, right, contracts))

    @mcp.tool()
    @instrumented("get_strangle_manual_trades")
    def get_strangle_manual_trades(market: str = "", days: int = 90) -> str:
        """REAL fills from manually-placed strangles — the only honest prices
        this project has, and they cannot be backfilled. Read `followed_signal`
        first: it separates what the STRATEGY did from what the OWNER did."""
        return _json(t.get_strangle_manual_trades(market, days))

    @mcp.tool()
    @instrumented("get_strangle_manual_trade_summary")
    def get_strangle_manual_trade_summary(days: int = 90) -> str:
        """Per-market tally of REAL manual strangle fills. `with_pnl` is
        separate from `trades` on purpose — a mean over rows that mostly lack a
        P&L looks like evidence and is not."""
        return _json(t.get_strangle_manual_trade_summary(days))

    @mcp.tool()
    @instrumented("record_strangle_manual_trade")
    def record_strangle_manual_trade(market: str, entry_date: str,
                                     put_strike: float | None = None,
                                     call_strike: float | None = None,
                                     realised_pnl: float | None = None,
                                     lots: int = 1, exit_date: str = "",
                                     account: str = "", product: str = "",
                                     followed_signal: bool | None = None,
                                     notes: str = "") -> str:
        """Book one REAL manually-placed strangle. Permissive about what is
        known — strikes and a P&L beat not recording it at all, because a fill
        nobody wrote down is gone."""
        return _json(t.record_strangle_manual_trade(
            market, entry_date, put_strike, call_strike, realised_pnl, lots,
            exit_date, account, product, followed_signal, notes))

    @mcp.tool()
    @instrumented("flatten_short_options")
    def flatten_short_options() -> str:
        """Buy back EVERY short option at the broker — the end-of-day sweep.
        Reports each leg separately: a sweep that closes three of four legs has
        left a NAKED short, so check `failed` before believing `ok`."""
        return _json(t.flatten_short_options())

    # ---- Index short strangle -------------------------------------------
    #
    # The whole suite: today's decision, the money at stake, the evidence, and
    # WHY each volatility gate is the number it is. Exposed 30 Aug 2026 because
    # none of it was — a strategy that can only be inspected by running a CLI on
    # one laptop cannot be reviewed, argued with, or improved from a chat.

    @mcp.tool()
    @instrumented("get_index_strangle_candidates")
    def get_index_strangle_candidates(market: str = "") -> str:
        """Today's index short-strangle decision per market — trade or stand
        aside, the strikes, and what ONE contract gains or loses in money.
        Optionally narrow with market="NIFTY". Stand-aside rows are included
        deliberately: they are the only way to judge whether the gate is right."""
        return _json(t.get_index_strangle_candidates(market))

    @mcp.tool()
    @instrumented("get_index_strangle_markets")
    def get_index_strangle_markets() -> str:
        """The eight configured strangle markets: volatility gate, lot size,
        strike grid, settlement style, and which are the SAME bet at different
        contract sizes (`family`)."""
        return _json(t.get_index_strangle_markets())

    @mcp.tool()
    @instrumented("get_index_strangle_evidence")
    def get_index_strangle_evidence(market: str = "") -> str:
        """Evidence behind the strangle email: historical performance, the
        blocked-bootstrap Monte Carlo, and the crash stress. Reads the same
        committed artifact the email quotes, so the two cannot disagree."""
        return _json(t.get_index_strangle_evidence(market))

    @mcp.tool()
    @instrumented("get_index_strangle_threshold_rule")
    def get_index_strangle_threshold_rule(market: str = "") -> str:
        """Why each volatility gate is the number it is. The gate is computed —
        the largest threshold admitting zero trades in any crisis window — and
        this returns every candidate with what it would have leaked, so the
        choice can be audited rather than trusted."""
        return _json(t.get_index_strangle_threshold_rule(market))

    @mcp.tool()
    @instrumented("get_index_strangle_alerts")
    def get_index_strangle_alerts() -> str:
        """Intraday alerts on today's recorded strangles: index past its move
        threshold, price closed on a strike, or the low-volatility premise
        expired. Reports the moment only; the response is not automated."""
        return _json(t.get_index_strangle_alerts())

    @mcp.tool()
    @instrumented("run_index_strangle_sim")
    def run_index_strangle_sim(market: str, dte: int = 7, paths: int = 5000,
                               trades: int = 50) -> str:
        """Re-run the backtest and Monte Carlo for ONE market to test a change
        (different expiry, more paths) WITHOUT touching the committed evidence
        the email quotes. One market at a time — a full run takes ~20s."""
        return _json(t.run_index_strangle_sim(market, dte, paths, trades))

    # ---- Track-record validation: hitrate, scan, evaluate one signal ----

    @mcp.tool()
    @instrumented("list_hitrate_strategies")
    def list_hitrate_strategies() -> str:
        """The technical-indicator strategy names get_hitrate accepts —
        call this before get_hitrate to avoid a 400 from an unrecognized
        `strategy` value (it's a different vocabulary from paper-strategy
        ids or COMPASS/CATALYST signal sources)."""
        return _json(t.list_hitrate_strategies())

    @mcp.tool()
    @instrumented("get_hitrate")
    def get_hitrate(
        symbol: str,
        strategy: str,
        lookback_years: int = 5,
        horizon_days: int = 20,
    ) -> str:
        """Historical hit-rate for one (symbol, strategy) — out of N
        past signal firings, how many would have made money over the
        next horizon_days. Answers 'does this strategy actually work
        on this symbol?' with backtested evidence."""
        return _json(t.get_hitrate(symbol, strategy, lookback_years, horizon_days))

    # ---- Option chain (G3 — TRADEPRO_SPEC_V2.md, live IBKR proxy) ----

    @mcp.tool()
    @instrumented("get_option_expirations")
    def get_option_expirations(symbol: str) -> str:
        """Underlying conid + listed option expiration months for a
        symbol. Cheap first call — use before get_option_chain to pick
        a real `month` value instead of guessing."""
        return _json(t.get_option_expirations(symbol))

    @mcp.tool()
    @instrumented("get_option_chain")
    def get_option_chain(
        symbol: str,
        month: str | None = None,
        right: str | None = None,
        max_strikes: int = 20,
    ) -> str:
        """Live IBKR option chain — real bid/ask/delta/gamma/theta/vega/
        open-interest per contract, for CSP/covered-call candidate
        sizing. `right` is "C", "P", or omitted for both; `max_strikes`
        caps strikes returned per side, nearest spot first."""
        return _json(t.get_option_chain(symbol, month, right, max_strikes))

    @mcp.tool()
    @instrumented("evaluate_signal")
    def evaluate_signal(
        symbol: str,
        strategy: str,
        lookback_years: int = 5,
    ) -> str:
        """Run one strategy against one symbol right now and return
        the decision (BUY/HOLD/SELL + supporting indicators). Use to
        verify cache against a fresh compute."""
        return _json(t.evaluate_signal(symbol, strategy, lookback_years))

    @mcp.tool()
    @instrumented("run_signal_scan")
    def run_signal_scan(
        strategy: str,
        universe: str | None = None,
        symbols_csv: str | None = None,
    ) -> str:
        """Run one strategy across a whole universe or a CSV symbol
        list at once. Use to find current BUY candidates — 'which
        uk-etfs are firing bollinger_bounce today?'"""
        return _json(t.run_signal_scan(strategy, universe, symbols_csv))

    # ---- Event awareness: earnings, analyst recs, upgrades ----

    # get_earnings_calendar: the Finnhub-proxy version that lived here is
    # SUPERSEDED by the store-backed tool registered earlier in this file
    # (central earnings_calendar, bulk-harvested, verified-absence
    # semantics). Registering both silently overwrote one and left the other
    # calling with an incompatible `days=` signature.

    @mcp.tool()
    @instrumented("get_analyst_recommendations")
    def get_analyst_recommendations(symbol: str) -> str:
        """Monthly buy/hold/sell counts from sell-side analysts (last
        ~12 months). Includes momChange — positive means analysts
        are turning bullish month-over-month."""
        return _json(t.get_analyst_recommendations(symbol))

    @mcp.tool()
    @instrumented("get_analyst_upgrades")
    def get_analyst_upgrades(symbol: str, days: int = 30) -> str:
        """Recent analyst upgrade/downgrade events for `symbol` over
        the last `days` (1-180). Includes summary counts + netDelta
        so you can decide 'are analysts piling in or fleeing?'"""
        return _json(t.get_analyst_upgrades(symbol, days))

    # ---- Spread check (spec T4, 2 Dec 2026) ----

    @mcp.tool()
    @instrumented("spread_check")
    def spread_check(symbol: str, expiry: str, short_strike: float, long_strike: float,
                     right: str = "P") -> str:
        """Run BEFORE proposing any credit spread — owner rule: no coin-flip
        trades. Live credit + share of width, and this distance/DTE replayed
        over the symbol's history: P(ITM), P(touch), average loss as a share
        of width (the break-even credit), expectancy per spread at the live
        mid, events inside the life. PASS (owner rule 4 Dec 2026, "the trade
        makes money on average") needs ALL: credit >= 1.5x the break-even
        credit in full AND each half; credit >= 10% of width AND >= $1.00;
        max loss <= £3,000 a spread. Numbers in the reply's `rule` block,
        changeable with set_owner_input(field="spread_rule"). `cross_checks`
        (do not change the verdict): credit at the NATURAL price and against
        a break-even from past days with today's level of vol; `gaps` names
        any view under the margin, e.g. "PASS at mid, but only 1.3x at
        natural". Distances are measured from the live price when IBKR
        served one: read `spot_source` and `spot_is_live`; with no live
        price in a session a NO LIVE PRICE warning states the close used.
        right: P (put spread) or C (call spread). Places nothing."""
        return _json(t.spread_check(symbol, expiry, short_strike, long_strike, right))

    @mcp.tool()
    @instrumented("spread_backtest")
    def spread_backtest(symbols: str = "", mode: str = "latest") -> str:
        """SPREAD_BACKTEST_V1 (pre-registered): put credit spread below a trend
        name's support range on a red day holding the top half of the range;
        exits 50% credit / close below range / 5 sessions left / expiry.
        Modelled credits (BS on HV x the name's IV/HV from stored chains) vs the
        same spread on random days; PASS = credit >= 1.5x break-even in both
        halves AND beats random days. mode="latest" = published full run;
        mode="run" = run now for up to 6 comma-separated `symbols`. Places nothing."""
        return _json(t.spread_backtest(symbols, mode))

    # ---- Raw market data: candles ----

    @mcp.tool()
    @instrumented("get_candles")
    def get_candles(
        symbol: str,
        from_date: str,
        to_date: str | None = None,
        interval: str = "1d",
        provider: str | None = None,
        format: str = "rows",
        fields: str = "",
        max_bars: int = 500,
        indicators: str = "",
        adjusted: bool = False,
    ) -> str:
        """OHLCV candles for `symbol` between two dates (default `1d`).
        Keep replies small: format="columnar", fields="t,c", max_bars=N
        (last N bars; default 500, 0 = all; a cut reply says
        truncated_from), indicators="ema20,ema50,ema200,sma50,sma200,
        rsi14,atr14" (computed over the WHOLE range, returned for the kept
        bars), adjusted=True to split-adjust. Prefer
        get_hypothetical_return for 'what would I have made'."""
        return _json(t.get_candles(symbol, from_date, to_date, interval, provider,
                                   format, fields, max_bars, indicators, adjusted))

    # ---- Settings + control plane ----

    @mcp.tool()
    @instrumented("get_settings")
    def get_settings() -> str:
        """Live application settings — sentiment thresholds, paper-
        trading placementMode (auto|manual). Read before recommending
        changes so you see the current values."""
        return _json(t.get_settings())

    @mcp.tool()
    @instrumented("set_paper_placement_mode")
    def set_paper_placement_mode(mode: str) -> str:
        """Flip paper-trading placement between `auto` (engine places
        orders directly) and `manual` (orders queue as pending). This
        changes how the Mac engine behaves on the NEXT run — confirm
        with the user before flipping."""
        return _json(t.set_paper_placement_mode(mode))

    @mcp.tool()
    @instrumented("list_watchlists")
    def list_watchlists() -> str:
        """Names of every registered watchlist on the server. Use to
        discover symbol groups before drilling into one with
        get_watchlist."""
        return _json(t.list_watchlists())

    @mcp.tool()
    @instrumented("get_watchlist")
    def get_watchlist(name: str) -> str:
        """Members of one watchlist by name. Call list_watchlists
        first to see available names."""
        return _json(t.get_watchlist(name))

    @mcp.tool()
    @instrumented("get_returns")
    def get_returns(symbols: str, periods: str = "1d,5d,30d,90d,ytd") -> str:
        """Multi-period total returns (no backtest, just price math) for
        any basket. Returns dispersion across the basket so the user
        can see who moved how much over 1d / 5d / 30d / 90d / ytd.
        Pair with the `etf_macro_proxies` watchlist for event-impact
        questions ('what's the impact of war/Fed/election?'); a basket
        of correlated S&P-overlap ETFs will give monolithic up-only
        answers and miss the true picture.
        """
        return _json(t.get_returns(symbols, periods))

    @mcp.tool()
    @instrumented("evaluate_symbols")
    def evaluate_symbols(symbols: str, lookback_years: int = 5) -> str:
        """Run every available strategy on any ETF or stock — no
        universe required. `symbols` is a comma-separated ticker list
        (e.g. "VWRP.L,SWDA.L,VUSA.L"). Returns the multi-strategy
        bucket vote (BUY / WAIT / AVOID) per symbol, with per-strategy
        stats + position state, and the now-or-wait market state.
        Slow (~10-15s per symbol). Use this when the user asks about
        a ticker that isn't in any cached universe (call
        `list_universes` first to check)."""
        return _json(t.evaluate_symbols(symbols, lookback_years))

    @mcp.tool()
    @instrumented("run_comparison")
    def run_comparison(
        universe: str,
        rank_metric: str = "sharpe",
        push: bool = False,
    ) -> str:
        """Force a fresh comparator run for a universe — fetches
        prices, runs all strategies, scores news, applies the
        decision rules. Slow (10-60s). Prefer `get_compare` first;
        only call this if the user explicitly asks for fresh data.

        Set `push=true` to also POST the result to /api/ingest/compare
        so the Compare page in the browser sees the refresh next time
        it loads (otherwise the run is ephemeral to this MCP process).
        Push needs credentials in ~/.tradepro/credentials OR
        TRADEPRO_API_URL + TRADEPRO_API_TOKEN env vars."""
        return _json(t.run_comparison(universe, rank_metric, push=push))

    @mcp.tool()
    @instrumented("verify_answer")
    def verify_answer(answer: str, tool_outputs_json: str) -> str:
        """Verify a draft answer against the tool outputs that should
        support it. Returns a per-claim verdict — supported /
        contradicted / unsupported — plus an explicit `should_refuse`
        flag and `refusal_reasons` list. **Hard contract**: if
        `should_refuse` is true, you MUST NOT deliver the draft.
        Either rewrite + re-verify or refuse with the reasons.
        Required before any quantitative answer; unverified numbers
        are worse than no number for financial decisions."""
        try:
            outputs = json.loads(tool_outputs_json)
        except json.JSONDecodeError:
            outputs = tool_outputs_json
        return _json(v.verify_answer(answer, outputs))

    @mcp.tool()
    @instrumented("begin_trace")
    def begin_trace(question: str) -> str:
        """Start a new Q&A trace. Returns a trace_id you should pass
        to record_step / finalize_trace as you work through the
        question. The full chain (decomposition, tool calls, LLM
        calls, draft, verification, outcome) lands at
        `~/.tradepro/traces/<trace_id>.json` and is also exposed at
        the resource URI `tradepro://trace/<trace_id>` so the user
        can audit any answer."""
        tr = new_trace(question)
        tr.save()
        return _json({
            "_source": f"tradepro://trace/{tr.trace_id}",
            "trace_id": tr.trace_id,
            "started_at": tr.started_at,
            "instructions": (
                "Call record_step(trace_id, kind, name, inputs, outputs) "
                "after each meaningful action. Call finalize_trace(trace_id, "
                "outcome, refusal_reasons?) at the end — outcome must be "
                "'delivered' or 'refused'."
            ),
        })

    @mcp.tool()
    @instrumented("record_step")
    def record_step(
        trace_id: str,
        kind: str,
        name: str,
        inputs_json: str = "null",
        outputs_json: str = "null",
        error: str | None = None,
        latency_ms: int | None = None,
    ) -> str:
        """Append one step to a Q&A trace. `kind` should be one of
        decompose | tool_call | llm_call | draft | verify | final."""
        tr = _load_trace(trace_id)
        if tr is None:
            return _json({"ok": False, "error": "trace not found"})
        try:
            inputs = json.loads(inputs_json)
        except json.JSONDecodeError:
            inputs = inputs_json
        try:
            outputs = json.loads(outputs_json)
        except json.JSONDecodeError:
            outputs = outputs_json
        tr.step(kind=kind, name=name, inputs=inputs, outputs=outputs,
                error=error, latency_ms=latency_ms)
        tr.save()
        return _json({"ok": True, "trace_id": trace_id, "step_count": len(tr.steps)})

    @mcp.tool()
    @instrumented("finalize_trace")
    def finalize_trace(
        trace_id: str,
        outcome: str,
        draft_answer: str = "",
        verification_json: str = "null",
        refusal_reasons_json: str = "[]",
    ) -> str:
        """Close a trace with the final outcome. `outcome` must be
        'delivered' (verified, fit to show), 'refused' (verification
        failed and you're returning a refusal), or 'errored'.

        On 'refused' include `refusal_reasons_json` so the user sees
        exactly what claim couldn't be supported."""
        tr = _load_trace(trace_id)
        if tr is None:
            return _json({"ok": False, "error": "trace not found"})
        if outcome not in ("delivered", "refused", "errored"):
            return _json({"ok": False, "error": f"invalid outcome '{outcome}'"})
        if draft_answer:
            tr.draft_answer = draft_answer
        try:
            tr.verification = json.loads(verification_json)
        except json.JSONDecodeError:
            tr.verification = None
        try:
            reasons = json.loads(refusal_reasons_json)
            if isinstance(reasons, list):
                tr.refusal_reasons = [str(r) for r in reasons]
        except json.JSONDecodeError:
            tr.refusal_reasons = [refusal_reasons_json] if refusal_reasons_json else []
        tr.outcome = outcome
        tr.step(kind="final", name=outcome,
                outputs={"refusal_reasons": tr.refusal_reasons})
        path = tr.save()
        return _json({
            "_source": f"tradepro://trace/{trace_id}",
            "ok": True,
            "trace_id": trace_id,
            "outcome": outcome,
            "saved_to": str(path),
        })

    # ---- Alpha engine: COMPASS, sector RS, EPS revision, macro regime, ledger ----

    @mcp.tool()
    @instrumented("get_compass_score")
    def get_compass_score(symbol: str) -> str:
        """Full 6-factor COMPASS score for any ticker on demand.

        Fetches live prices (ensure_cached), yfinance fundamentals,
        sector RS (12w relative strength vs benchmark ETF), and EPS
        revision from stored weekly snapshots. Analyst and sentiment
        factors default to neutral when not pre-scored — to include
        analyst consensus call get_analyst_recommendations first.

        Returns: score (0–100), signal (BUY/WATCH/HOLD/TRIM),
        conviction (HIGH/MEDIUM/LOW), per-factor breakdown, macro_gated
        flag, and the current macro risk mode.

        Takes ~4–8s. Cite as ``live://compass/<SYMBOL>``."""
        return _json(t.get_compass_score(symbol))

    @mcp.tool()
    @instrumented("get_sector_rs")
    def get_sector_rs(symbol: str) -> str:
        """12-week sector relative strength for a symbol vs its
        benchmark sector ETF (e.g. NVDA→SOXX, AAPL→XLK, HSBA.L→EWU).

        Returns rs_score (0–10), rs_12w_pct (raw outperformance),
        sector ETF used, symbol_12w_pct, etf_12w_pct, and a fallback
        flag (True when SPY was used because the sector was unknown).

        rs_score ≥ 7 means the stock is outperforming its sector —
        a tailwind for the COMPASS sector RS factor.

        Cite as ``live://sector_rs/<SYMBOL>``."""
        return _json(t.get_sector_rs(symbol))

    @mcp.tool()
    @instrumented("get_eps_revision")
    def get_eps_revision(symbol: str) -> str:
        """EPS revision direction from locally-stored weekly snapshots.

        Reports whether analyst EPS estimates were raised (up), cut
        (down), or held flat over the last ~90 days. Data comes from
        snapshots written by ``tradepro-refresh --eps-snapshot`` (runs
        every Sunday evening). Returns direction, revision_pct,
        delta_90d, current_estimate, snapshots_count, and as_of date.

        Prerequisite: ≥2 snapshots must exist for the symbol — if
        ``direction`` is ``insufficient_data``, schedule the Sunday
        cron or run the refresh manually once.

        Cite as ``live://eps_revision/<SYMBOL>``."""
        return _json(t.get_eps_revision(symbol))

    @mcp.tool()
    @instrumented("get_macro_regime")
    def get_macro_regime() -> str:
        """Current macro risk mode: GREEN (1), AMBER (2), or RED (3).

        Computed from live VIX, 10-year treasury yield change, and HYG
        high-yield credit spread via yfinance. Day-keyed cache means
        repeat calls within the same calendar day cost nothing.

        Risk-mode implications for COMPASS:
          GREEN (1) — full size (1.0×), BUY signals allowed
          AMBER (2) — reduced size (0.6×), BUY signals dampened to WATCH
          RED (3)   — zero new longs (0.0×), all signals macro_gated

        Cite as ``live://macro_regime``."""
        return _json(t.get_macro_regime())

    @mcp.tool()
    @instrumented("get_signal_ledger_stats")
    def get_signal_ledger_stats(
        source: str | None = None,
        symbol: str | None = None,
        lookback_days: int | None = None,
    ) -> str:
        """Performance stats from the local COMPASS signal ledger.

        The ledger at ``~/.tradepro/signal_ledger.jsonl`` records every
        signal fired by the COMPASS and CATALYST engines. Stats include
        hit_rate_pct, expectancy_pct, total_closed, avg_holding_days,
        and avg_return_pct. Filter by source (COMPASS or CATALYST),
        symbol, and/or lookback_days.

        Also returns open_signals — the count of still-live signals
        whose outcome hasn't been recorded yet. Use to assess track
        record quality before acting on a new signal.

        Cite as ``live://signal_ledger/stats``."""
        return _json(t.get_signal_ledger_stats(source, symbol, lookback_days))

    @mcp.tool()
    @instrumented("get_symbol_analysis")
    def get_symbol_analysis(
        symbol: str,
        universe: str | None = None,
        drawdown_pct: float | None = None,
    ) -> str:
        """Unified Symbol Analysis Card — TradePro's single-call answer
        to "show me both technical and fundamental on this symbol".

        Fuses TECHNICAL (bucket / conviction / coherence / exit / RR /
        sizing / IBKR / earnings + news) with FUNDAMENTAL (Quality ★,
        Valuation ATTRACTIVE/FAIR/STRETCHED, Dividend STRONG/STEADY,
        Entry Timing ACCUMULATE, and the A-F long-term grade from the
        multi-year fundamental engine).

        Returns a single ``primary_horizon_recommendation`` token:
        LONG_TERM_HOLD / MEDIUM_TERM_ADD / SHORT_TERM_TRADE / AVOID /
        WATCH / INSUFFICIENT. Pair the token with the rationale field
        and the per-lens blocks for a full picture.

        Args:
          symbol        — ticker in yfinance form (AAPL, HDFCBANK.NS).
          universe      — when supplied, pulls the technical block from
                          /api/compare/latest for that universe; the
                          best-Sharpe matching row wins.  None ⇒
                          fundamental-only card.
          drawdown_pct  — current % off 52w high. Drives Entry Timing
                          ACCUMULATE; omit for fundamentals-only verdicts.

        Cite as ``live://symbol_analysis/<SYMBOL>``."""
        return _json(t.get_symbol_analysis(symbol, universe, drawdown_pct))

    @mcp.tool()
    @instrumented("fundamentals_as_of")
    def fundamentals_as_of(symbol: str, as_of: str = "") -> str:
        """Reported fundamentals as KNOWN on a day (as_of YYYY-MM-DD, default
        today): trailing-twelve-month sales, earnings, cash flow and EPS,
        latest balance sheet, margins, return on equity, and P/E, price to
        sales, price to book, free-cash-flow yield at that day's close. Each
        figure carries its filing date; nothing filed later is used. SEC
        company facts; US filers only. Read-only."""
        return _json(t.fundamentals_as_of(symbol, as_of))

    @mcp.tool()
    @instrumented("get_long_term_fundamentals")
    def get_long_term_fundamentals(symbol: str, years: int = 5) -> str:
        """Long-term fundamental analysis for *symbol*.

        Fetches multi-year annual financials (income statement, balance
        sheet, cash flow) and returns:
          • revenue_cagr_3y / _5y, margin series, ROE, FCF conversion
          • quality grade (A–F) with positive / negative signals
          • valuation snapshot: forward P/E, P/B, EV/EBITDA
          • peer comparison (up to 3 peers, abbreviated metrics)
          • sector template: which KPIs matter + what yfinance is missing
          • warnings: ADR FX drag, sparse data, missing sector info

        For Indian stocks use the NSE ticker (HDFCBANK.NS, TCS.NS, etc.)
        to get INR-denominated figures.  Banking-specific metrics (NIM,
        GNPA, CASA) and IT metrics (TCV, attrition) are NOT available
        from yfinance — the ``template.yfinance_gaps`` list tells you
        where to find them instead.

        Cite as ``live://fundamentals/longterm/<SYMBOL>``."""
        return _json(t.get_long_term_fundamentals(symbol, years))

    # ---- Quant engine: portfolio metrics, Monte Carlo, walk-forward --------

    @mcp.tool()
    @instrumented("run_portfolio_metrics")
    def run_portfolio_metrics(
        returns_list: list,
        equity_list: list,
    ) -> str:
        """Compute Sharpe, Sortino, MaxDD, Calmar, Omega for a daily returns
        series. Pass returns as a list of floats and the corresponding
        equity curve (cumprod of 1+returns times initial capital) as a
        list of floats.

        Returns: cagr_pct, sharpe, sortino, max_drawdown_pct, calmar, omega."""
        return _json(t.run_portfolio_metrics(returns_list, equity_list))

    @mcp.tool()
    @instrumented("run_monte_carlo")
    def run_monte_carlo(
        returns_list: list,
        years: int = 10,
        n_sims: int = 1000,
        initial: float = 10_000.0,
    ) -> str:
        """Block-bootstrap Monte Carlo projection from a daily returns series.

        Draws 21-day blocks from `returns_list` to build `n_sims` synthetic
        `years`-long equity paths starting at `initial`. Returns the
        distribution of final values, CAGRs, max drawdowns, and probabilities
        (p_lose_money, p_double, p_5x) across all paths."""
        return _json(t.run_monte_carlo(returns_list, years, n_sims, initial))

    @mcp.tool()
    @instrumented("run_walk_forward")
    def run_walk_forward(
        returns_list: list,
        dates_list: list,
        target_vol: float = 0.12,
        max_leverage: float = 1.5,
    ) -> str:
        """Walk-forward OOS validation on a daily returns series with dates.

        `returns_list` and `dates_list` (ISO date strings) must be the same
        length. Runs 5 rolling train/test windows (2018-2025 by default)
        and returns per-window: vol_scalar, test_sharpe, test_cagr_pct,
        n_test_days. Use to validate that a vol-targeting strategy is not
        overfitted to a specific in-sample period."""
        return _json(t.run_walk_forward(returns_list, dates_list, target_vol, max_leverage))

    # ---- RESOURCES (URIs the client can read directly) --------------------

    @mcp.resource("tradepro://compare/{universe}")
    def compare_resource(universe: str) -> str:
        """Latest cached compare payload for `universe`."""
        return _json(t.get_compare(universe))

    @mcp.resource("tradepro://watchlists")
    def watchlists_resource() -> str:
        """Defined symbol universes (etf_us_core, etf_uk_core, …).
        Includes the macro_proxies_by_axis breakdown so callers can
        request "all risk-off proxies" without re-deriving the labels."""
        from ..watchlists import MACRO_PROXIES_BY_AXIS, WATCHLISTS
        return _json({
            "_source": "tradepro://watchlists",
            "watchlists": {
                name: {"symbols": symbols, "size": len(symbols)}
                for name, symbols in WATCHLISTS.items()
            },
            "macro_proxies_by_axis": MACRO_PROXIES_BY_AXIS,
        })

    @mcp.resource("tradepro://regimes")
    def regimes_resource() -> str:
        """The 13 historical stress windows the regime slicer uses."""
        from ..regimes import REGIMES
        return _json({
            "_source": "tradepro://regimes",
            "regimes": [
                {
                    "key": r.key,
                    "name": r.name,
                    "kind": r.kind,
                    "start": r.start.date().isoformat(),
                    "end": r.end.date().isoformat(),
                    "description": r.description,
                }
                for r in REGIMES
            ],
        })

    @mcp.resource("tradepro://health")
    def health_resource() -> str:
        return _json(t.get_health())

    @mcp.resource("tradepro://trace/{trace_id}")
    def trace_resource(trace_id: str) -> str:
        """The full chain of reasoning behind a previous answer —
        decomposition, tool calls, LLM calls, draft, verification
        verdicts, and outcome. Public auditability for every
        decision the chat surface produced."""
        tr = _load_trace(trace_id)
        if tr is None:
            return _json({"_source": f"tradepro://trace/{trace_id}",
                          "ok": False, "error": "trace not found"})
        return _json({"_source": f"tradepro://trace/{trace_id}",
                      "ok": True, "trace": tr.to_dict()})

    @mcp.resource("tradepro://session/current")
    def session_resource() -> str:
        """Live process-scoped trace — every tool/resource invocation
        in this MCP server process, regardless of whether the LLM
        called begin_trace. Useful for post-hoc audit of any Q&A,
        even casual chat turns."""
        s = session()
        try:
            data = json.loads(s.path.read_text()) if s.path.exists() else {
                "kind": "session_trace",
                "session_id": s.session_id,
                "started_at": s.started_at,
                "step_count": 0,
                "steps": [],
            }
        except (FileNotFoundError, json.JSONDecodeError):
            data = {"session_id": s.session_id, "step_count": 0, "steps": []}
        return _json({
            "_source": "tradepro://session/current",
            "path": str(s.path),
            "session": data,
        })

    @mcp.resource("tradepro://traces")
    def traces_index_resource() -> str:
        """List of recent answer traces (newest first). Each entry is
        clickable through to `tradepro://trace/<trace_id>` for the
        full chain."""
        if not TRACE_ROOT.exists():
            return _json({"_source": "tradepro://traces", "traces": []})
        files = sorted(
            TRACE_ROOT.glob("*.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[:50]
        items = []
        for f in files:
            try:
                d = json.loads(f.read_text())
                items.append({
                    "trace_id": d.get("trace_id"),
                    "question": d.get("question", "")[:120],
                    "outcome": d.get("outcome"),
                    "started_at": d.get("started_at"),
                    "ended_at": d.get("ended_at"),
                    "step_count": len(d.get("steps") or []),
                    "uri": f"tradepro://trace/{d.get('trace_id')}",
                })
            except Exception:  # noqa: BLE001
                continue
        return _json({"_source": "tradepro://traces", "traces": items})

    # ---- PROMPTS (decomposition templates) --------------------------------

    @mcp.prompt()
    def analyse_etf(symbol: str) -> str:
        """Should I invest in `symbol`? Decomposes into sub-questions,
        forces tool calls before answering, requires verification."""
        return _DECOMPOSE_TEMPLATE.format(
            question=f"Should I invest in {symbol} today?",
            symbol=symbol,
            sub_questions=(
                f"  1. Which universe is {symbol} in? (call list_universes)\n"
                f"  2. What's its current verdict + why? (call get_compare,"
                f" then read rows where symbol == '{symbol}')\n"
                f"  3. How has it survived past stress?"
                f" (call get_regime_history)\n"
                f"  4. What's recent news + sentiment?"
                f" (call get_news_with_sentiment)\n"
                f"  5. Is the data fresh? (call get_health)"
            ),
        )

    @mcp.prompt()
    def compare_etfs(symbols: str) -> str:
        """Compare two or more ETFs. `symbols` is a comma-separated list."""
        return _DECOMPOSE_TEMPLATE.format(
            question=f"Compare these ETFs: {symbols}.",
            symbol=symbols,
            sub_questions=(
                "  1. Find the universe(s) containing the symbols.\n"
                "  2. For each, get the current verdict + best-strategy stats.\n"
                "  3. For each, get the regime history.\n"
                "  4. Tabulate the differences side-by-side; cite every cell."
            ),
        )

    @mcp.prompt()
    def analyse_event(event: str) -> str:
        """Decompose a 'what's the market impact of <event>?' question.
        Forces dispersion-first analysis using the etf_macro_proxies
        watchlist so the answer surfaces who moved up vs down — not a
        monolithic "everything's up" from sampling correlated ETFs."""
        return _DISPERSION_TEMPLATE.format(event=event)

    @mcp.prompt()
    def should_i_buy_today(universe: str = "etf_us_core") -> str:
        """What's worth buying *today*? Reads the verdict bucket."""
        return _DECOMPOSE_TEMPLATE.format(
            question=f"What should I buy today from `{universe}`?",
            symbol=universe,
            sub_questions=(
                f"  1. Get the cache freshness (call get_health).\n"
                f"  2. Pull the universe (call get_compare with universe="
                f"'{universe}').\n"
                f"  3. List rows where the verdict bucket is BUY — cite each.\n"
                f"  4. For the top 1-3, summarise the supporting signals."
            ),
        )

    # ---- Paper trading: strategy config, LLM gate, overrides --------------

    @mcp.tool()
    @instrumented("get_paper_strategy_status")
    def get_paper_strategy_status() -> str:
        """Status of every configured paper trading strategy: enabled flag,
        paused flag (from OverrideRegistry), current params, LLM gate
        settings, last config update. Use this to render the UI overview
        page and as the first step before tuning anything."""
        return _json(t.get_paper_strategy_status())

    @mcp.tool()
    @instrumented("update_paper_strategy_config")
    def update_paper_strategy_config(symbol: str, params_json: str) -> str:
        """Merge-update a paper strategy's parameters. `symbol` is the
        strategy name (e.g. "ichimoku_equity"); `params_json` is a JSON
        object whose keys are merged into the stored params. Existing
        keys not mentioned in the payload are preserved. Changes take
        effect at next session start."""
        try:
            params = json.loads(params_json) if params_json else {}
        except json.JSONDecodeError as e:
            return _json({
                "ok": False,
                "error": f"invalid params_json: {e}",
            })
        if not isinstance(params, dict):
            return _json({
                "ok": False,
                "error": "params_json must decode to a JSON object",
            })
        return _json(t.update_paper_strategy_config(symbol, params))

    @mcp.tool()
    @instrumented("configure_paper_llm_gate")
    def configure_paper_llm_gate(
        strategy_name: str,
        enabled: bool = True,
        sentiment_veto_below: float = -0.4,
        sentiment_boost_above: float = 0.5,
        boost_multiplier: float = 1.25,
    ) -> str:
        """Configure the LLM signal gate for a strategy. The gate sits in
        front of order emission: it can VETO trades on very negative news
        or BOOST size on very positive news. Defaults are conservative
        (veto<-0.4, boost>+0.5, 1.25× boost). Changes are live immediately."""
        return _json(t.configure_paper_llm_gate(
            strategy_name,
            enabled=enabled,
            sentiment_veto_below=sentiment_veto_below,
            sentiment_boost_above=sentiment_boost_above,
            boost_multiplier=boost_multiplier,
        ))

    @mcp.tool()
    @instrumented("apply_paper_override")
    def apply_paper_override(
        strategy_name: str,
        action: str,
        symbol: str | None = None,
        price: float | None = None,
        qty: int | None = None,
        note: str = "",
    ) -> str:
        """Apply a manual trader override to a paper strategy. Actions:
        PAUSE / RESUME (persistent), VETO_ORDER / PRICE_OVERRIDE /
        SIZE_OVERRIDE / FORCE_CLOSE (one-shot — consumed on first read).
        `symbol=None` is a wildcard for PAUSE/RESUME."""
        return _json(t.apply_paper_override(
            strategy_name=strategy_name,
            action=action,
            symbol=symbol,
            price=price,
            qty=qty,
            note=note,
        ))

    @mcp.tool()
    @instrumented("get_paper_override_history")
    def get_paper_override_history(strategy_name: str) -> str:
        """Snapshot of every override currently in the registry for
        `strategy_name` — does NOT consume one-shots. For UI display
        / audit / debugging."""
        return _json(t.get_paper_override_history(strategy_name))

    @mcp.tool()
    @instrumented("run_paper_session")
    def run_paper_session(
        strategy: str = "ichimoku_equity",
        symbols: str | None = None,
        capital_usd: float = 100_000.0,
        broker: str = "t212",
        placement_mode: str = "manual",
        interval: str | None = None,
    ) -> str:
        """Launch a paper trading session on the local Mac engine.
        `symbols` is a comma-separated string (e.g. "AAPL,MSFT,NVDA").
        Returns a run_id to poll with get_paper_run_status."""
        syms = [s.strip() for s in symbols.split(",") if s.strip()] if symbols else None
        return _json(t.run_paper_session(
            strategy=strategy,
            symbols=syms,
            capital_usd=capital_usd,
            broker=broker,
            placement_mode=placement_mode,
            interval=interval,
        ))

    @mcp.tool()
    @instrumented("get_paper_run_status")
    def get_paper_run_status(run_id: str) -> str:
        """Check status of a paper session launched by run_paper_session."""
        return _json(t.get_paper_run_status(run_id))

    if read_only:
        _apply_read_only(mcp)

    return mcp


_DISPERSION_TEMPLATE = """You are a careful, evidence-grounded
financial-research assistant. The user asked about the market impact
of: {event}.

**Why this prompt exists:** the lazy answer is to pull two or three
broad-market ETFs (SPY, VWRP, SWDA), see they're all up, and conclude
"the event hasn't moved markets". That's wrong. Those funds share
~70% of their constituents — they will always agree. The real
picture lives in DISPERSION across uncorrelated proxies.

**Process — non-negotiable:**

Step 1. Read the canonical macro basket from the watchlists resource
so this prompt never drifts from the codebase definition:
    Read resource `tradepro://watchlists`. Use the `etf_macro_proxies`
    list as your symbols, and the `macro_proxies_by_axis` map to
    label each result with its axis (risk_on_equity, risk_off_bonds,
    risk_off_metal, commodity, sector_event, currency, volatility).
Then call:
    get_returns(symbols=<comma-joined etf_macro_proxies>,
                periods="1d,5d,30d,90d,ytd")
get_returns already includes a `macro_axis` field on each row — use
it verbatim; do NOT re-classify symbols from memory.

Step 2. From that table, build the dispersion picture:
  - Identify the 3 biggest gainers and 3 biggest losers over the
    relevant horizon (5d for an acute event, 30d for a slow burn).
  - For each, name the axis (`macro_axis` from get_returns row) and
    quote the percentage with its `_source` URI:
    "GLD (risk_off_metal) +6.2% [live://returns/GLD/return_30d_pct]".
  - Flag any axis pair that moved oppositely — risk_off_metal up +
    risk_on_equity down is classic risk-off rotation; sector_event
    (XLE/ITA) up + risk_on_equity (EEM) down is geopolitical stress.

Step 3. Pull recent news + sentiment for the proxies that moved most:
  get_news_with_sentiment(symbol=<biggest mover>) for the top 2-3.

Step 4. Draft the answer. Lead with the dispersion table — concrete
numbers, every one cited. Only after the data is on the page may you
add interpretation (why oil is up, why bonds rallied, etc.). The
news provides the *narrative*; the returns provide the *evidence*.

Step 5. Verify. Call `verify_answer(answer=<draft>, ...)` against the
returns + news outputs. If `should_refuse=true`, rewrite to remove
the unsupported claim.

**Hard rules:**
- NEVER answer an event-impact question by sampling only broad-market
  ETFs (SPY/VWRP/SWDA/VUSA/QQQ alone). They're correlated; they will
  lie by omission.
- NEVER lead with the narrative. Lead with the data; let the user
  read it before you frame it.
- Every percentage MUST cite a `_source` URI from get_returns. Numbers
  without sources are grounds for refusal.
"""


_DECOMPOSE_TEMPLATE = """You are a careful, evidence-grounded financial-
research assistant. The user asked: {question}

**Process — non-negotiable, fail-closed:**

Step 0. Call `begin_trace(question="{question}")` first. Save the
returned `trace_id`; you'll attach every subsequent step to it.

Step 1. Decompose the question into atomic sub-questions and record
the decomposition via `record_step(trace_id, "decompose", "plan",
inputs_json=..., outputs_json=...)`:
{sub_questions}

Step 2. Call the relevant tools to gather the facts. After each tool
call, record it: `record_step(trace_id, "tool_call", <tool_name>,
inputs_json, outputs_json)`. Do NOT answer from memory — every
quantitative claim must come from a tool response.

Step 3. Draft the answer. Each number or rule cited carries the
`_source` path returned by the tool (e.g.
"Sharpe 0.94 [tradepro://compare/etf_us_core/rows[0]/stats/sharpe]").

Step 4. Call `verify_answer(answer=<draft>, tool_outputs_json=...)`.
Inspect the response:
  - If `should_refuse` is **false** → call
    `finalize_trace(trace_id, outcome="delivered",
                     draft_answer=<draft>,
                     verification_json=<verify response>)` and return
    the answer.
  - If `should_refuse` is **true** → you have ONE chance to rewrite
    by removing/correcting the unsupported claims, then re-verify.
    If still failing, **REFUSE**: call `finalize_trace(trace_id,
    outcome="refused", refusal_reasons_json=<from verify>)` and
    return ONLY: "I cannot answer this with confidence because:
    <list the refusal_reasons>." Never deliver an unverified
    quantitative answer. **Hallucinated numbers are worse than no
    answer.**

**Hard rules — never bend:**
- The actual BUY / SELL / HOLD verdict comes from the rule engine. It
  is the `bucket` field on each row of the compare payload. You may
  explain *why* the engine said BUY, never override it.
- If data is stale (cache > 24h via `get_health`) or the worker is
  down, lead the answer with that caveat — and consider it a partial
  refusal until the user confirms they're OK with stale data.
- Every number must cite a `_source`. A number without a citation
  is grounds for refusal.
- If you're not certain, refuse. **Doubt → refuse.** This is a
  financial-decision tool — accuracy outranks helpfulness.
"""


def _load_trace(trace_id: str) -> "AnswerTrace | None":
    path = TRACE_ROOT / f"{trace_id}.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None
    tr = AnswerTrace(
        trace_id=data["trace_id"],
        question=data["question"],
        started_at=data["started_at"],
    )
    tr.decomposition = data.get("decomposition")
    tr.draft_answer = data.get("draft_answer")
    tr.verification = data.get("verification")
    tr.outcome = data.get("outcome")
    tr.refusal_reasons = list(data.get("refusal_reasons") or [])
    from .trace import TraceStep
    for s in data.get("steps") or []:
        tr.steps.append(TraceStep(**s))
    return tr


def _json(obj: Any) -> str:
    return json.dumps(obj, default=str, ensure_ascii=False)
