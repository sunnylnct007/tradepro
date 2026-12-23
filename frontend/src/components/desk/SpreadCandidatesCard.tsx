/**
 * SpreadCandidatesCard — put credit spreads that pass the owner's PRICE rule.
 *
 * Owner, 5 Dec 2026: "I still do not see any candidate list in tradepro". The
 * income scan gated on trend, a strike under the 30-day low and a delta band,
 * and published nothing for days, while the owner's agent found passing
 * spreads by hand with spread_check. This list runs spread_check's verdict
 * over every captured chain: the best passing spread per name. Trend,
 * earnings, held names and quote quality are WARNINGS on the row, not blocks.
 *
 * Quotes are the nightly capture, so the list exists with the market shut;
 * every row names its quote source. NO ORDERS.
 *
 * Source: today-setups/spread_candidates (tradepro-spread-candidates).
 */
import { Fragment, useEffect, useState } from "react";

import { api } from "../../api/client";
import { bsPrice, impliedVol } from "../../util/optionsMath";
import { SymbolChartCard } from "./SymbolChartCard";

type Trend = { label: "up" | "pullback" | "neutral" | "bounce" | "down" | "mixed" | null; name?: string; reason?: string;
  slope_50d_pct?: number; slope_200d_pct?: number; vs_20d_pct?: number; vs_50d_pct?: number; vs_200d_pct?: number;
  ret_20d_pct?: number; etf?: string; etf_source?: string; bars_as_of?: string };
type Shares = { n_days: number; n_independent: number; p_touch: number | null; p_close_beyond: number | null; thin: boolean };
type ReachGroup = { etf?: string; symbol?: string; state: "up" | "down" | "mixed" | null; state_as_of: string; same_state?: Shares;
  link: { sessions: number; corr: number; beta: number } | null;
  daily_range_pct: Record<"up" | "down" | "mixed", number | null> } | null;
/** The short strike's distance in daily moves: facts off daily bars, not a tested signal. */
type AtrReach = { atr_pct: number; atr_median_1y_pct: number; distance_pct: number; distance_atr: number; sessions: number;
  from: string | null; to: string; all_days: Shares; sector: ReachGroup; index: ReachGroup };
type Cand = {
  side?: "P" | "C"; timing?: string; atr_reach?: AtrReach | null; atr_reach_note?: string;
  pop_implied?: number | null; pop_historical?: number | null; pop_gap_pts?: number | null; breakeven_price?: number;
  trend?: Trend | null; sector?: Trend | null;
  short_mid?: number; long_mid?: number; short_iv?: number | null; long_iv?: number | null;
  symbol: string; expiry: string; dte: number; short_strike: number; long_strike: number; width: number;
  spot: number; short_distance_pct: number; credit_mid: number; credit_natural: number;
  credit_share_of_width: number; breakeven_share_of_width: number; required_share_of_width: number;
  margin_over_breakeven: number; p_short_finished_itm: number; p_full_loss: number; n_independent: number;
  max_loss_usd: number; max_loss_gbp: number; quote_source: string; capture_date: string;
  passing_spreads: number; warnings: string[]; history_from?: string;
  events?: { names?: string | null } | null;
  why_this_pair?: string; expiries_searched?: string[]; choices?: Choice[];
  alternatives?: Array<{ expiry: string; short_strike: number; long_strike: number; credit_mid: number;
    credit_share_of_width: number; margin_over_breakeven: number; max_loss_gbp: number }>;
};
/** The same name at a smaller max loss: a full pair, minus the name-level fields. */
type Choice = Omit<Cand, "symbol" | "spot" | "trend" | "sector" | "capture_date" | "passing_spreads" | "choices" | "alternatives">;
type Art = {
  as_of_utc: string; last_settled_session: string | null; chain_capture_dates: string[]; quote_sessions?: string[];
  rule: { default_max_loss_gbp?: number; expectancy_multiple: number; min_credit_share: number; min_credit_usd: number; max_loss_gbp: number };
  coverage: { names: number; candidates: number; put_candidates?: number; call_candidates?: number;
    not_shown: Record<string, number>; not_shown_calls?: Record<string, number>;
    owner_names?: { names: number; priced?: number; note?: string;
      not_priced?: Array<{ symbol: string; kind: string; reason: string }> } };
  not_shown_calls?: Array<{ symbol: string; kind: string; not_shown: string }>;
  market?: Trend | null;
  top?: Array<{ symbol: string; side?: "P" | "C"; expiry: string; short_strike: number; long_strike: number; credit_mid: number }>;
  top_note?: string;
  nearest_misses?: Array<{ symbol: string; expiry: string; short_strike: number; long_strike: number; credit_needed: number }>;
  candidates: Cand[]; not_shown: Array<{ symbol: string; kind: string; not_shown: string }>;
  placed_orders: number;
};

const WARN = "#d29922", OK = "#3fb950";
const BUDGET_KEY = "spreadCandidates.maxLossGbp";
const QUIET_MAX = 2;          // rows with more warnings than this start folded away
const KIND: Record<string, string> = {
  none_pass: "no spread passes the price rule", no_chain: "no option chain captured",
  stale_chain: "chain older than the last session", no_quotes: "no put quoted both sides",
  quotes_too_wide: "quotes too wide to trust", open_interest_too_low: "open interest under 100 on every short strike", no_expiry: "no expiry 14–60 days out",
  no_history: "under a year of bars", error: "error", call_timing: "not at resistance after a rally", stale_bars: "daily bars older than the last session",
};
const BAD = "#f85149";
const TREND_COL: Record<string, string> = { up: OK, pullback: OK, neutral: "var(--text-dim)", bounce: WARN, down: BAD, mixed: WARN };
const TREND_MARK: Record<string, string> = { up: "▲ Up", pullback: "▲ Pullback", neutral: "● Neutral", bounce: "▼ Bounce", down: "▼ Down", mixed: "◆ Mixed" };
const sgn = (v?: number) => (v == null ? "–" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`);

/** up / mixed / down, then the close against its 50-day and 200-day averages. */
function TrendCell({ t, name }: { t?: Trend | null; name?: string }) {
  if (!t || !t.label) return <span style={{ color: "var(--text-muted)" }}>{name ? `${name} · ` : ""}no bars</span>;
  return (
    <span title={`${t.reason ?? ""}. Close vs 20-day ${sgn(t.vs_20d_pct)}, vs 50-day ${sgn(t.vs_50d_pct)}, vs 200-day ${sgn(t.vs_200d_pct)}; last 20 sessions ${sgn(t.ret_20d_pct)}`}>
      {name && <span style={{ color: "var(--text-muted)" }}>{name} </span>}
      <b style={{ color: TREND_COL[t.label] }}>{TREND_MARK[t.label] ?? t.label}</b>{" "}
      <span style={{ color: "var(--text-muted)" }}>{sgn(t.vs_50d_pct)} / {sgn(t.vs_200d_pct)}</span>
    </span>
  );
}

/** What the spread would be worth if the stock moved — a MODEL (Black-Scholes at
 *  the stored quotes' implied volatility, held constant), not a quote. */
function WhatIf({ c }: { c: Cand }) {
  const t0 = c.dte / 365;
  const call = c.side === "C";
  const kind = call ? "call" : "put";
  const iv = (stored: number | null | undefined, mid: number | undefined, k: number) => {
    if (stored && stored > 0.03 && stored < 5) return stored;
    return mid ? impliedVol(kind, mid, c.spot, k, t0) : null;
  };
  const vs = iv(c.short_iv, c.short_mid, c.short_strike), vl = iv(c.long_iv, c.long_mid, c.long_strike);
  if (!vs || !vl) return <div style={{ color: "var(--text-muted)" }}>No implied volatility on the stored quotes — the what-if table cannot be modelled.</div>;
  const days = [...new Set([0, Math.min(7, c.dte), Math.round(c.dte / 2), c.dte])];
  const be = call ? c.short_strike + c.credit_mid : c.short_strike - c.credit_mid;
  const levels: Array<[string, number]> = [
    ...(call ? [["+10%", c.spot * 1.10], ["+5%", c.spot * 1.05], ["today's price", c.spot], ["−5%", c.spot * 0.95]] as Array<[string, number]>
             : [["+5%", c.spot * 1.05], ["today's price", c.spot], ["−5%", c.spot * 0.95], ["−10%", c.spot * 0.90]] as Array<[string, number]>),
    ["short strike", c.short_strike], ["break-even", be], ["long strike", c.long_strike],
  ];
  levels.sort((a, b) => b[1] - a[1]);
  const pnl = (s: number, d: number) => {
    const t = Math.max((c.dte - d) / 365, 0);
    const val = t <= 0
      ? (call ? Math.max(s - c.short_strike, 0) - Math.max(s - c.long_strike, 0)
              : Math.max(c.short_strike - s, 0) - Math.max(c.long_strike - s, 0))
      : bsPrice(kind, s, c.short_strike, t, vs) - bsPrice(kind, s, c.long_strike, t, vl);
    return (c.credit_mid - val) * 100;
  };
  const cell = { padding: "2px 10px", textAlign: "right" as const, fontVariantNumeric: "tabular-nums" as const };
  return (
    <div style={{ marginTop: 8 }}>
      <b>If the stock moves — profit or loss per contract, entered at the ${c.credit_mid.toFixed(2)} mid</b>
      <table style={{ borderCollapse: "collapse", marginTop: 4 }}>
        <thead><tr>
          <th style={{ ...cell, textAlign: "left", color: "var(--text-dim)" }}>Stock at</th>
          {days.map((d) => <th key={d} style={{ ...cell, color: "var(--text-dim)" }}>{d === 0 ? "now" : d === c.dte ? "at expiry" : `in ${d} days`}</th>)}
        </tr></thead>
        <tbody>
          {levels.map(([name, s]) => (
            <tr key={name}>
              <td style={{ ...cell, textAlign: "left" }}>{s.toFixed(2)} <span style={{ color: "var(--text-muted)" }}>{name}</span></td>
              {days.map((d) => { const v = pnl(s, d); return <td key={d} style={{ ...cell, color: v >= 0 ? OK : BAD }}>{v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(0)}</td>; })}
            </tr>
          ))}
        </tbody>
      </table>
      <div style={{ color: "var(--text-muted)" }}>
        Model estimate: Black-Scholes at the stored quotes' implied volatility ({pct(vs)} short, {pct(vl)} long), held constant.
        {call ? "Volatility can change on a sharp move, so values before expiry are estimates." : "In a real fall volatility rises, so losses before expiry would be larger than shown."} The expiry column is exact.
      </div>
    </div>
  );
}

/** The best-ranked pair for the name whose max loss fits the budget (the scan's
 *  pick_within, in the browser so the budget box answers at once). */
function pickWithin(c: Cand, budget: number): Cand | null {
  if (c.max_loss_gbp <= budget) return c;
  const ch = (c.choices ?? []).find((x) => x.max_loss_gbp <= budget);
  if (!ch) return null;
  return { ...c, ...ch,
    why_this_pair: `highest credit ÷ break-even of this name's passing pairs with max loss within £${budget.toLocaleString()} (the top-ranked pair risks £${c.max_loss_gbp.toLocaleString()})` };
}

const WARN_LABEL: Array<[string, string]> = [
  ["trend", "Trend"], ["earnings", "Earnings"], ["already held", "Already held"], ["quotes are", "Quote source"],
  ["wide market", "Wide quotes"], ["thin when", "Thin at today's volatility"], ["volatility is", "Unusual volatility"],
  ["open interest not", "Open interest unknown"], ["bars end", "Data dates"],
];
/** A warning sentence → [short label, the sentence without its own prefix]. */
function warnParts(w: string): [string, string] {
  const hit = WARN_LABEL.find(([k]) => w.startsWith(k));
  const i = w.indexOf(": ");
  const body = i > 0 && i < 40 ? w.slice(i + 2) : w;
  return [hit ? hit[1] : "Check", body.charAt(0).toUpperCase() + body.slice(1)];
}

/** Re-check ONE pair at live prices. The list is built once a night from stored
 *  closing quotes (owner, 7 Dec 2026: "a recheck repricing should be available").
 *  Shows the stored figure beside the live one, the verdict and its reasons. */
function Recheck({ c }: { c: Cand }) {
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [waiting, setWaiting] = useState<number | null>(null);
  // ONE MORE TRY, FROM HERE. When IBKR serves no live price the answer carries
  // retry_after_s; prices return about 20 seconds after the live account logs
  // out. The wait is in the browser because a second read inside the request
  // ran past its 60-second limit (8 Dec 2026).
  const ask = (again: boolean) => {
    setBusy(true); setErr(null); setWaiting(null);
    api.spreadRecheck({ symbol: c.symbol, side: c.side ?? "P", expiry: c.expiry, shortStrike: c.short_strike, longStrike: c.long_strike })
      .then((r) => {
        if (r?.ok === false) { setErr(String(r.error ?? "the re-check failed")); setBusy(false); return; }
        setRes(r);
        const wait = Number(r?.retry_after_s);
        if (again && wait > 0) {
          setWaiting(wait);
          window.setTimeout(() => ask(false), wait * 1000);
        } else setBusy(false);
      })
      .catch((e) => { setErr(String(e?.message ?? e).slice(0, 240)); setBusy(false); });
  };
  const run = () => ask(true);
  const tone = res?.verdict === "PASSES" ? "#3fb950" : res?.verdict === "DOES NOT PASS" ? "#f85149" : WARN;
  const live = res?.live ?? {};
  const pct = (v: any) => (v == null ? "—" : `${Math.round(Number(v) * 100)}%`);
  const num = (v: any, d = 2) => (v == null ? "—" : Number(v).toFixed(d));
  const rows: Array<[string, string, string]> = res ? [
    ["Stock price", String(c.spot), res.spot == null ? "—" : String(res.spot)],
    ["Credit at the mid", `$${num(c.credit_mid)}`, live.credit_mid == null ? "—" : `$${num(live.credit_mid)}`],
    ["Credit at the bid/ask", `$${num(c.credit_natural)}`, live.credit_natural == null ? "—" : `$${num(live.credit_natural)}`],
    ["Short strike from the price", `${c.short_distance_pct}%`, live.short_distance_pct == null ? "—" : `${live.short_distance_pct}%`],
    ["Credit ÷ break-even", `${num(c.margin_over_breakeven)}×`, live.margin_over_breakeven == null ? "—" : `${num(live.margin_over_breakeven)}×`],
    ["Max loss", `£${c.max_loss_gbp.toLocaleString()}`, live.max_loss_gbp == null ? "—" : `£${Number(live.max_loss_gbp).toLocaleString()}`],
    ["Chance of profit (market)", pct(c.pop_implied), pct(live.pop_implied)],
  ] : [];
  const th = { padding: "2px 14px 2px 0", color: "var(--text-muted)", fontWeight: 600 };
  return (
    <div style={{ marginTop: 8, padding: "8px 10px", border: "1px solid var(--border)", borderRadius: 6 }}>
      <button onClick={run} disabled={busy}
              style={{ padding: "4px 10px", borderRadius: 6, border: "1px solid var(--border)", background: "var(--surface-2)",
                       color: "var(--text)", cursor: busy ? "default" : "pointer", fontSize: 12.5 }}>
        {waiting ? `No live price yet — trying once more in ${waiting} seconds…`
          : busy ? "Reading IBKR's live chain… (up to a minute)" : res ? "Re-check again" : "Re-check at live prices"}
      </button>
      <span style={{ marginLeft: 8, fontSize: 11.5, color: "var(--text-muted)" }}>
        The list uses stored closing quotes. This re-prices this one pair from IBKR now and runs the same rule. Places nothing.
      </span>
      {err && <div style={{ color: WARN, marginTop: 6 }}>Not checked: {err}</div>}
      {res && (
        <div style={{ marginTop: 6 }}>
          <b style={{ color: tone }}>
            {res.verdict === "PASSES" ? "Still passes your rule" : res.verdict === "DOES NOT PASS" ? "No longer passes your rule" : "Could not be checked"}
          </b>
          <span style={{ color: "var(--text-muted)", fontSize: 11.5 }}> · checked {new Date(res.checked_at_utc).toLocaleTimeString()}</span>
          {(res.why ?? []).map((w: string, i: number) => <div key={i} style={{ color: "var(--text-dim)" }}>{w}</div>)}
          {res.note && <div style={{ color: WARN }}>{res.note}</div>}
          {res.verdict !== "NOT CHECKED" && (
            <table style={{ borderCollapse: "collapse", marginTop: 4, fontSize: 12.5 }}>
              <thead><tr>
                <th style={{ ...th, textAlign: "left" }}></th>
                <th style={{ ...th, textAlign: "right" }}>On the list</th>
                <th style={{ ...th, textAlign: "right" }}>Now</th>
              </tr></thead>
              <tbody>
                {rows.map(([k, a, b]) => (
                  <tr key={k}>
                    <td style={{ padding: "2px 14px 2px 0", color: "var(--text-dim)" }}>{k}</td>
                    <td style={{ padding: "2px 14px 2px 0", textAlign: "right", fontVariantNumeric: "tabular-nums" }}>{a}</td>
                    <td style={{ padding: "2px 0", textAlign: "right", fontVariantNumeric: "tabular-nums", fontWeight: 600 }}>{b}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  );
}

/** The strike's distance counted in the name's own daily moves, and how often a move that size happened:
 *  on all days, and on days when the sector fund / the index was in today's state. */
function DailyMoves({ c }: { c: Cand }) {
  const r = c.atr_reach;
  if (!r) return c.atr_reach_note ? <div style={{ color: "var(--text-muted)", marginTop: 6 }}>{c.atr_reach_note}</div> : null;
  const share = (v: number | null | undefined) => (v == null ? "—" : `${(v * 100).toFixed(0)}%`);
  const cell = { padding: "2px 12px 2px 0", fontVariantNumeric: "tabular-nums" as const };
  const STATE: Record<string, string> = { up: "uptrend", down: "downtrend", mixed: "mixed" };
  const rows: Array<[string, Shares | undefined]> = [["All days", r.all_days]];
  if (r.sector?.state) rows.push([`Sector ${r.sector.etf ?? ""} in ${STATE[r.sector.state]} (as now)`, r.sector.same_state]);
  if (r.index?.state) rows.push([`${r.index.symbol ?? "Index"} in ${STATE[r.index.state]} (as now)`, r.index.same_state]);
  const range = (g: ReachGroup, name: string) => g && (
    <div>
      Median daily range when {name} is in an uptrend {g.daily_range_pct.up ?? "—"}%, mixed {g.daily_range_pct.mixed ?? "—"}%, downtrend {g.daily_range_pct.down ?? "—"}%.
      {g.link && <> Follows {name}: correlation {g.link.corr.toFixed(2)}, moves {g.link.beta.toFixed(1)}% for each 1% ({g.link.sessions} sessions).</>}
    </div>
  );
  return (
    <div style={{ border: "1px solid var(--border)", borderRadius: 6, padding: "8px 10px", marginTop: 8 }}>
      <div style={{ fontSize: 11, textTransform: "uppercase", letterSpacing: 0.4, color: "var(--text-muted)", marginBottom: 3 }}>
        Distance in daily moves
      </div>
      <div>
        The short strike is {r.distance_pct}% away, which is <b>{r.distance_atr} daily moves</b>: the average daily range is {r.atr_pct}% of the price
        over the last 14 sessions (median over the past year {r.atr_median_1y_pct}%). {r.sessions} sessions to expiry.
      </div>
      <table style={{ borderCollapse: "collapse", marginTop: 4 }}>
        <thead>
          <tr style={{ color: "var(--text-muted)", textAlign: "left" }}>
            <th style={{ ...cell, fontWeight: 400 }}>Past days counted</th>
            <th style={{ ...cell, fontWeight: 400 }}>Traded through a strike this far</th>
            <th style={{ ...cell, fontWeight: 400 }}>Closed beyond it at expiry</th>
            <th style={{ ...cell, fontWeight: 400 }}>Separate windows</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([name, s]) => (
            <tr key={name}>
              <td style={cell}>{name}</td>
              <td style={cell}>{share(s?.p_touch)}</td>
              <td style={cell}>{share(s?.p_close_beyond)}</td>
              <td style={cell}>{s?.n_independent ?? "—"}{s?.thin ? <span style={{ color: WARN }}> (too few to rely on)</span> : null}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div style={{ color: "var(--text-dim)", marginTop: 4 }}>
        {range(r.sector, r.sector?.etf ?? "the sector fund")}
        {range(r.index, r.index?.symbol ?? "the index")}
      </div>
      <div style={{ color: "var(--text-muted)", marginTop: 4 }}>
        Daily bars {r.from} to {r.to}. Each past day uses its own daily range, so a calm day and a wild day are compared like for like. A fact, not a tested signal.
      </div>
    </div>
  );
}

/** The expanded row: the trade in one sentence, why this pair, the checks, the evidence. */
function Detail({ c, top, budget }: { c: Cand; top: Cand; budget: number }) {
  const usd = (v: number) => `$${v.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
  const box = { border: "1px solid var(--border)", borderRadius: 6, padding: "8px 10px", flex: "1 1 260px", minWidth: 240 };
  const head = { fontSize: 11, textTransform: "uppercase" as const, letterSpacing: 0.4, color: "var(--text-muted)", marginBottom: 3 };
  const cell = { padding: "2px 10px 2px 0", fontVariantNumeric: "tabular-nums" as const };
  const others = [top, ...(top.choices ?? []).map((x) => ({ ...top, ...x }))];
  return (
    <div>
      <div style={{ fontSize: 13.5 }}>
        <b>Sell the {c.short_strike} {c.side === "C" ? "call" : "put"}, buy the {c.long_strike} {c.side === "C" ? "call" : "put"}</b>, expiring {day(c.expiry)} ({c.dte} days).
        Collect about <b>${c.credit_mid.toFixed(2)}</b> a share ({usd(c.credit_mid * 100)} a contract) at the mid;
        the most it can lose is <b>{usd(c.max_loss_usd)}</b> (£{c.max_loss_gbp.toLocaleString()}).
        The stock is {c.spot}; the short strike is {c.short_distance_pct}% {c.side === "C" ? "above" : "below"} it.
        {c.timing && <> Timing: {c.timing} (a stated condition, not a tested signal).</>}
      </div>
      <Recheck key={`${c.symbol}-${c.side}-${c.expiry}-${c.short_strike}-${c.long_strike}`} c={c} />
      {(c.trend?.reason || c.sector?.reason) && (
        <div style={{ color: "var(--text-dim)", marginTop: 2 }}>
          {c.trend?.reason && <div>Stock trend — {c.trend.reason}.</div>}
          {c.sector?.reason && <div>Sector ({c.sector.etf}) — {c.sector.reason}.</div>}
        </div>
      )}
      {c.why_this_pair && (
        <div style={{ color: "var(--text-dim)", marginTop: 2 }}>
          Why this pair: {c.why_this_pair}.
          {c.expiries_searched && ` Expiries searched: ${c.expiries_searched.map(day).join(", ")} — the only ones the capture stored.`}
        </div>
      )}

      <DailyMoves c={c} />

      <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginTop: 8 }}>
        <div style={box}>
          <div style={head}>Price rule</div>
          <div>Pays <b>{pct(c.credit_share_of_width, 1)}</b> of the width; the rule needs {pct(c.required_share_of_width, 1)}.</div>
          <div>Break-even over the history: {pct(c.breakeven_share_of_width, 1)} of width, so the credit is <b>{c.margin_over_breakeven}×</b> that.</div>
          <div>At the bid and ask today the credit is ${c.credit_natural.toFixed(2)}, not ${c.credit_mid.toFixed(2)}.</div>
        </div>
        <div style={box}>
          <div style={head}>History{c.history_from ? ` since ${c.history_from.slice(0, 4)}` : ""}</div>
          <div>Short strike finished in the money: <b>{pct(c.p_short_finished_itm, 1)}</b> of the time.</div>
          <div>Spread lost its full width: <b>{pct(c.p_full_loss, 1)}</b>.</div>
          <div style={{ color: "var(--text-muted)" }}>About {c.n_independent} independent periods, held to expiry.</div>
        </div>
        <div style={box}>
          <div style={head}>Chance of profit{c.breakeven_price != null ? ` — break-even price ${c.breakeven_price}` : ""}</div>
          <div>Market-implied: <b>{c.pop_implied != null ? pct(c.pop_implied) : "not available"}</b>
            {c.pop_implied != null ? " (from the short strike's implied volatility)" : " (no usable implied volatility on the stored quote)"}.</div>
          <div>History: <b>{c.pop_historical != null ? pct(c.pop_historical) : "–"}</b> of past start days ended in profit at this distance.</div>
          {c.pop_gap_pts != null && (
            <div style={{ color: "var(--text-muted)" }}>
              History is {Math.abs(c.pop_gap_pts).toFixed(0)} points {c.pop_gap_pts >= 0 ? "above" : "below"} the market's figure.
              A fact, not a tested signal: when volatility is far above normal, history is mostly calmer days.
            </div>
          )}
        </div>
        <div style={box}>
          <div style={head}>Events before expiry</div>
          <div>{c.events?.names ?? "None on the calendar."}</div>
        </div>
      </div>

      <div style={{ marginTop: 10 }}>
        <div style={head}>{c.warnings.length === 0 ? "No warnings on this pair" : `Check before placing (${c.warnings.length})`}</div>
        {c.warnings.length > 0 && (
          <div style={{ display: "grid", gridTemplateColumns: "max-content 1fr", columnGap: 12, rowGap: 2 }}>
            {c.warnings.map((w) => { const [k, v] = warnParts(w); return (
              <Fragment key={w}><b style={{ color: WARN }}>{k}</b><span>{v}</span></Fragment>
            ); })}
          </div>
        )}
      </div>

      {others.length > 1 && (
        <div style={{ marginTop: 10 }}>
          <div style={head}>This name by loss budget — ranked by credit ÷ break-even ({top.passing_spreads} pairs pass in all)</div>
          <table style={{ borderCollapse: "collapse" }}>
            <thead><tr style={{ color: "var(--text-dim)", textAlign: "left" }}>
              <th style={cell}>Spread</th><th style={cell}>Expiry</th><th style={cell}>Credit</th><th style={cell}>Of width</th>
              <th style={cell}>Credit ÷ break-even</th><th style={cell}>Max loss</th><th style={cell}>Warnings</th><th style={cell} />
            </tr></thead>
            <tbody>
              {others.map((x) => { const on = x.short_strike === c.short_strike && x.long_strike === c.long_strike && x.expiry === c.expiry; return (
                <tr key={`${x.expiry}-${x.short_strike}-${x.long_strike}`} style={{ fontWeight: on ? 700 : 400 }}>
                  <td style={cell}>{x.short_strike}/{x.long_strike}{x.side ?? "P"}</td><td style={cell}>{day(x.expiry)}</td>
                  <td style={cell}>${x.credit_mid.toFixed(2)}</td><td style={cell}>{pct(x.credit_share_of_width)}</td>
                  <td style={cell}>{x.margin_over_breakeven}×</td><td style={cell}>£{x.max_loss_gbp.toLocaleString()}</td>
                  <td style={cell}>{x.warnings.length}</td>
                  <td style={{ ...cell, color: "var(--text-muted)" }}>{on ? `← shown (budget £${budget.toLocaleString()})` : ""}</td>
                </tr>
              ); })}
            </tbody>
          </table>
          <div style={{ color: "var(--text-muted)" }}>Each row is the best-ranked pair at or under its own max loss. Lower the "Max loss per trade" box above to switch the list to it.</div>
        </div>
      )}

      <WhatIf c={c} />
      <div style={{ marginTop: 10, maxWidth: 1100 }} onClick={(e) => e.stopPropagation()}>
        <SymbolChartCard symbol={c.symbol} height={340} />
      </div>
    </div>
  );
}

const pct = (v: number, d = 0) => `${(v * 100).toFixed(d)}%`;
const day = (iso: string) => new Date(`${iso}T12:00:00Z`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });

export function SpreadCandidatesCard() {
  const [a, setA] = useState<Art | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const [showOut, setShowOut] = useState(false);
  const [budgetIn, setBudgetIn] = useState<string>(() => localStorage.getItem(BUDGET_KEY) ?? "");
  useEffect(() => {
    const load = () => api.todaySetupsArtifact("spread_candidates")
      .then((r) => { setA(r.artifact as Art); setErr(null); })
      .catch(() => setErr("not published yet — it publishes each night after the option-chain capture"));
    void load();
    const t = setInterval(load, 300_000);
    return () => clearInterval(t);
  }, []);

  const frame = { border: "1px solid var(--border)", borderRadius: 8, padding: "12px 14px", marginBottom: 16 };
  const title = <b style={{ fontSize: 15 }}>Credit spread candidates, puts and calls — your price rule, every captured chain (no orders)</b>;
  if (!a) return <div style={frame}>{title}<div style={{ fontSize: 12.5, color: "var(--text-dim)", marginTop: 4 }}>{err ?? "Loading…"}</div></div>;

  const cap = a.chain_capture_dates.length ? a.chain_capture_dates[a.chain_capture_dates.length - 1] : null;
  // a chain read on a weekend holds Friday's closing quotes: name the session, then the day it was read
  const sess = a.quote_sessions?.length ? a.quote_sessions[a.quote_sessions.length - 1] : cap;
  const ageDays = sess ? Math.floor((Date.now() - new Date(`${sess}T21:00:00Z`).getTime()) / 86_400_000) : null;
  const stale = ageDays == null || ageDays > 3;
  // The list is built at the close. In the next session (or after it, before
  // the nightly rebuild) its prices are a session old: said at the top, in the
  // warning colour (10 Dec 2026 — on a −2.6% day the closes read as the price).
  const ny = new Date(new Date().toLocaleString("en-US", { timeZone: "America/New_York" }));
  const nyDay = `${ny.getFullYear()}-${String(ny.getMonth() + 1).padStart(2, "0")}-${String(ny.getDate()).padStart(2, "0")}`;
  const nyMin = ny.getHours() * 60 + ny.getMinutes();
  const weekday = ny.getDay() >= 1 && ny.getDay() <= 5;
  const sessionOpen = weekday && nyMin >= 570 && nyMin < 960;
  const behind = !!sess && weekday && ((sessionOpen) || (nyMin >= 960 && sess < nyDay));
  const capGbp = a.rule.max_loss_gbp;
  const typed = Number(budgetIn);
  const dflt = Math.min(a.rule.default_max_loss_gbp ?? capGbp, capGbp);
  const budget = budgetIn.trim() && Number.isFinite(typed) && typed > 0 ? Math.min(typed, capGbp) : dflt;
  const idOf = (c: Cand) => `${c.symbol}-${c.side ?? "P"}`;
  const tops = new Map(a.candidates.map((c) => [idOf(c), c]));
  const picked = a.candidates.map((c) => pickWithin(c, budget)).filter((c): c is Cand => c !== null);
  picked.sort((x, y) => x.warnings.length - y.warnings.length || y.margin_over_breakeven - x.margin_over_breakeven);
  const overBudget = a.candidates.length - picked.length;
  const quiet = picked.filter((c) => c.warnings.length <= QUIET_MAX);
  const rows = all ? picked : quiet;
  const th = { textAlign: "left" as const, fontWeight: 600, padding: "4px 8px", color: "var(--text-dim)", fontSize: 11.5, whiteSpace: "nowrap" as const };
  const td = { padding: "5px 8px", fontSize: 12.5, fontVariantNumeric: "tabular-nums" as const, verticalAlign: "top" as const };

  return (
    <div style={frame}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 12, flexWrap: "wrap", alignItems: "baseline" }}>
        {title}
        <span style={{ fontSize: 11.5, color: stale ? WARN : "var(--text-muted)" }}>
          {cap && sess ? `quotes from the ${day(sess)} close${sess !== cap ? ` (read ${day(cap)})` : ""}` : "no chain captured"}{stale ? " — STALE" : ""}
        </span>
      </div>
      {behind && sess && (
        <div style={{ fontSize: 12.5, color: WARN, marginTop: 6, fontWeight: 600 }}>
          {sessionOpen ? "The US session is open." : "Today's session has closed and this list has not been rebuilt yet."}{" "}
          Every price, distance, credit and break-even below is from the {day(sess)} close, not now. Re-check a row for the live price and verdict before acting.
        </div>
      )}
      {a.coverage.owner_names && (a.coverage.owner_names.names > 0 ? (
        <div style={{ fontSize: 12.5, marginTop: 6, lineHeight: 1.55 }}>
          <strong>Your names: {a.coverage.owner_names.priced} of {a.coverage.owner_names.names} priced.</strong>
          {(a.coverage.owner_names.not_priced?.length ?? 0) > 0 && (
            <span style={{ color: WARN }}>{" "}Not priced:{" "}
              {a.coverage.owner_names.not_priced!.map((r, i) => (
                <span key={r.symbol} title={r.reason}>{i ? ", " : ""}{r.symbol} ({r.kind.replace(/_/g, " ")})</span>
              ))}.
            </span>
          )}
        </div>
      ) : a.coverage.owner_names.note ? (
        <div style={{ fontSize: 12, color: "var(--text-dim)", marginTop: 6 }}>Your names: {a.coverage.owner_names.note}.</div>
      ) : null)}
      {a.top && (
        <div style={{ fontSize: 12.5, marginTop: 6, lineHeight: 1.55 }}
          title="The list's own order, leaving out a put near its 52-week high, in a daily downtrend, with earnings before expiry or with its short strike above the nearest swing low (calls: earnings, or a strike below the nearest swing high). Labels, not the price rule. Rows left out stay in the list below.">
          <strong>Top {a.top.length > 0 ? a.top.length : ""}:</strong>{" "}
          {a.top.length > 0
            ? a.top.map((t, i) => (
              <span key={`${t.symbol}${t.side}`}>{i ? " · " : ""}{t.symbol} {t.short_strike}/{t.long_strike}{t.side === "C" ? "C" : "P"} {day(t.expiry)} for {t.credit_mid.toFixed(2)}</span>
            ))
            : <span style={{ color: WARN }}>{a.top_note ?? "nothing passes today"}.
              {(a.nearest_misses?.length ?? 0) > 0 && <> Nearest: {a.nearest_misses!.map((m, i) => (
                <span key={m.symbol}>{i ? "; " : ""}{m.symbol} {m.short_strike}/{m.long_strike} {day(m.expiry)} needs {m.credit_needed.toFixed(2)}</span>
              ))}.</>}
            </span>}
        </div>
      )}
      <div style={{ fontSize: 12, color: "var(--text-dim)", marginTop: 4, lineHeight: 1.55 }}>
        One spread per name — the one with the highest credit ÷ break-even, not the largest credit — whose credit is at least {a.rule.expectancy_multiple}× what that distance has cost
        on that stock (full history and each half), at least {pct(a.rule.min_credit_share)} of width and ${a.rule.min_credit_usd.toFixed(2)},
        with max loss within £{a.rule.max_loss_gbp.toLocaleString()}. {a.coverage.put_candidates ?? a.coverage.candidates} of {a.coverage.names} names pass on the put side.
        Call spreads are listed only when the price has rallied to within 2% under its 20- or 50-day average
        ({a.coverage.call_candidates ?? 0} today{a.coverage.not_shown_calls?.call_timing != null ? `; ${a.coverage.not_shown_calls.call_timing} names are not at that point` : ""}) — your stated timing, not a tested signal.
        A pair is left out when its bid/ask credit is under half its mid or the short strike has open interest under 100.
        Warnings do not block — they are yours to judge. Stored quotes, not live: confirm a row in the session before placing.
        Click a row for its price chart, its sector, and what the spread would be worth if the stock moves.
      </div>
      <div style={{ fontSize: 12.5, marginTop: 6 }}>
        <label>
          Max loss per trade £{" "}
          <input type="number" min={100} max={capGbp} step={100} value={budgetIn} placeholder={String(dflt)}
                 onChange={(e) => { setBudgetIn(e.target.value); localStorage.setItem(BUDGET_KEY, e.target.value); }}
                 style={{ width: 80, background: "var(--bg-input, transparent)", color: "inherit", border: "1px solid var(--border)", borderRadius: 4, padding: "2px 6px" }} />
        </label>{" "}
        <span style={{ color: "var(--text-muted)" }}>
          {budget < capGbp
            ? `each name shows its best-ranked pair that risks £${budget.toLocaleString()} or less${overBudget ? `; ${overBudget} name${overBudget === 1 ? " has" : "s have"} no passing pair that small` : ""}`
            : `the rule's ceiling; each name shows its top-ranked pair`}
        </span>
      </div>
      {a.market && (
        <div style={{ fontSize: 12, marginTop: 4 }}>
          Market: <TrendCell t={a.market} name="SPY" /> <span style={{ color: "var(--text-muted)" }}>{a.market.reason ? `— ${a.market.reason}` : "(close vs its 50-day / 200-day average)"}</span>
        </div>
      )}

      {rows.length === 0 ? (
        <div style={{ fontSize: 12.5, marginTop: 10, color: "var(--text-dim)" }}>
          No name passes with {QUIET_MAX} warnings or fewer{budget < capGbp ? ` within £${budget.toLocaleString()}` : ""}.
        </div>
      ) : (
        <div style={{ overflowX: "auto", marginTop: 8 }}>
          <table style={{ borderCollapse: "collapse", width: "100%" }}>
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border)" }}>
                <th style={th}>Name</th><th style={th} title="P = put credit spread below the price; C = call credit spread above it">Side</th>
                <th style={th} title="Close vs its 50-day / 200-day average">Stock trend</th>
                <th style={th} title="The stock's sector ETF: close vs its 50-day / 200-day average">Sector trend</th>
                <th style={th}>Spread</th><th style={th} title="Puts: short strike below the price. Calls: above it.">From price</th>
                <th style={th}>Credit (mid / bid-ask)</th><th style={th}>Of width</th>
                <th style={th} title="Chance the spread ends in profit. Market: from today's implied volatility. History: the share of past start days this distance ended in profit.">Chance of profit (market / history)</th>
                <th style={th}>Break-even</th><th style={th} title="Credit as a share of width ÷ the average historical loss at this distance. The list and the pair per name are ranked by this.">Credit ÷ break-even</th><th style={th}>Max loss</th>
                <th style={th}>Quotes</th><th style={th}>Warnings</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((c) => (
                <Fragment key={idOf(c)}>
                  <tr style={{ borderBottom: "1px solid var(--border)", cursor: "pointer" }}
                      onClick={() => setOpen(open === idOf(c) ? null : idOf(c))}>
                    <td style={{ ...td, fontWeight: 700, color: "var(--accent, #58a6ff)" }} title="Open the price chart and the what-if table">{c.symbol}</td>
                    <td style={{ ...td, fontWeight: 700, color: c.side === "C" ? WARN : "inherit" }}>{c.side === "C" ? "Call" : "Put"}</td>
                    <td style={td}><TrendCell t={c.trend} /></td>
                    <td style={td}><TrendCell t={c.sector} name={c.sector?.etf} /></td>
                    <td style={td}>{c.short_strike}/{c.long_strike}{c.side ?? "P"} · {day(c.expiry)} ({c.dte}d)</td>
                    <td style={td}>{c.side === "C" ? "+" : "−"}{c.short_distance_pct}%{c.atr_reach ? ` · ${c.atr_reach.distance_atr} daily moves` : ""} <span style={{ color: "var(--text-muted)" }}>of {c.spot}{behind && sess ? ` at the ${day(sess)} close` : ""}</span></td>
                    <td style={td}>${c.credit_mid.toFixed(2)} / ${c.credit_natural.toFixed(2)}</td>
                    <td style={td}>{pct(c.credit_share_of_width)}</td>
                    <td style={td}>{c.pop_implied != null ? pct(c.pop_implied) : "–"} / {c.pop_historical != null ? pct(c.pop_historical) : "–"}</td>
                    <td style={td}>{pct(c.breakeven_share_of_width, 1)}</td>
                    <td style={{ ...td, fontWeight: 700 }}>{c.margin_over_breakeven}×</td>
                    <td style={td}>£{c.max_loss_gbp.toLocaleString()}</td>
                    <td style={{ ...td, color: c.quote_source === "IBKR" ? "inherit" : WARN }}>{c.quote_source}</td>
                    <td style={{ ...td, color: c.warnings.length ? WARN : OK }}>
                      {c.warnings.length === 0 ? "none" : `${c.warnings.length} ${open === idOf(c) ? "▾" : "▸"}`}
                    </td>
                  </tr>
                  {open === idOf(c) && (
                    <tr style={{ borderBottom: "1px solid var(--border)" }}>
                      <td colSpan={14} style={{ padding: "6px 10px 10px 24px", fontSize: 12, lineHeight: 1.6 }}>
                        <Detail c={c} top={tops.get(idOf(c)) ?? c} budget={budget} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div style={{ display: "flex", gap: 14, flexWrap: "wrap", marginTop: 8, fontSize: 12 }}>
        {picked.length > quiet.length && (
          <button type="button" onClick={() => setAll(!all)} style={{ background: "none", border: "none", color: "var(--accent, #58a6ff)", cursor: "pointer", padding: 0, fontSize: 12 }}>
            {all ? `Show only the ${quiet.length} with ${QUIET_MAX} warnings or fewer` : `Show the other ${picked.length - quiet.length} that pass with more warnings`}
          </button>
        )}
        <button type="button" onClick={() => setShowOut(!showOut)} style={{ background: "none", border: "none", color: "var(--accent, #58a6ff)", cursor: "pointer", padding: 0, fontSize: 12 }}>
          {showOut ? "Hide" : "Why"} {a.not_shown.length} names are not listed
        </button>
      </div>
      {showOut && (
        <div style={{ marginTop: 6, fontSize: 12, color: "var(--text-dim)", lineHeight: 1.6 }}>
          {Object.entries(a.coverage.not_shown).map(([k, n]) => (
            <div key={k}>
              <b>{n} — {KIND[k] ?? k}:</b>{" "}
              {k === "none_pass"
                ? a.not_shown.filter((r) => r.kind === k).map((r) => r.symbol).join(", ")
                : a.not_shown.filter((r) => r.kind === k).map((r) => `${r.symbol} (${r.not_shown})`).join("; ")}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
