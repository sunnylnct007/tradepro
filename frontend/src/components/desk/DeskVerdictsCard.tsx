/**
 * Desk verdicts (owner's spec, 19 Dec 2026): one BUY / WAIT / NO per
 * candidate with a level, a stop, a target and a one-line reason. The owner
 * reads the row, double-checks it and places any order himself. NO ORDERS.
 *
 * Judgement rules, NOT a tested edge: every row says "not proven" until the
 * forward record (graded 5 and 20 sessions later) says otherwise.
 *
 * Source: today-setups/desk_verdicts (tradepro-desk-verdicts, nightly after
 * the daily bar harvest). Rules: strategies/DESK_VERDICT_V1.md.
 */
import { Fragment, useEffect, useState } from "react";
import type React from "react";

import { api } from "../../api/client";
import { SymbolChartCard } from "./SymbolChartCard";

type Check = { check: string; status: string; why: string };
type Pt = { on?: string; at?: string; price: number };
type Row = {
  symbol: string; verdict: "BUY" | "WAIT" | "NO" | "CANNOT TELL"; label: string; step: string; reason: string; news_note?: string | null; book_note?: string | null;
  as_of: string | null; close: number | null; level: number | null; level_kind: string | null;
  stop: number | null; stop_rule: string | null; targets: number[]; sector_fund?: string | null;
  /** Facts beside the verdict, for the owner's own check (19 Dec 2026). None of them decides the verdict. */
  verify?: Verify;
  evidence: {
    sma50?: number; sma200?: number; pct_vs_50d?: number; range_3m?: { low: number; high: number };
    daily_swing_highs?: Pt[]; daily_swing_lows?: Pt[]; swing_highs_30m?: Pt[];
    earnings_check?: Check[];
    headlines?: Array<{ title: string; published_at: string | null; about: string; material: boolean | null; sentiment: number | null }>;
    news?: { scored: boolean; why?: string; since?: string };
    sector?: Record<string, number | string | null>;
    stop_note?: string | null;
    /** (target − close) ÷ (close − stop) for each target; a fact, decides nothing. */
    reward_to_risk?: number[] | null;
  };
};
type Verify = {
  lane?: string; swing_highs?: number[]; swing_lows?: number[]; trend?: string;
  pct_vs_50d?: number; pct_vs_200d?: number; rsi14?: number | null; move_5d_pct?: number | null;
  swing_low_below_close?: number | null; sector_fund?: string | null; fund_move_5d_pct?: number | null;
  earnings?: { held: boolean; last?: string | null; next?: string | null; next_estimated?: boolean; note?: string };
  news?: { read: boolean; since?: string; count?: number; at_least?: boolean; note?: string;
           /** The feed: "IBKR · Dow Jones" or "Finnhub". source_note says when IBKR failed and another feed filled in. */
           source?: string | null; source_note?: string | null;
           top?: { title: string; link: string | null; publisher: string | null; published_at: string | null } | null };
  semis_switch?: { on: boolean | null; size?: "half" | "full"; note: string };
  note?: string;
};
type Horizon = { graded: number; mean_return_pct: number | null; mean_vs_spy_pts: number | null; mean_vs_own_average_pts: number | null; won_pct: number | null };
type Block = { logged: number; sessions_5: Horizon; sessions_20: Horizon };
type Art = {
  as_of_utc: string; bars_as_of: string | null; headline: string; label: string; rows: Row[];
  counts: Record<string, number>; not_reached?: string[];
  forward_record?: { starts: string; note?: string; buy?: Block; wait_with_trigger?: Block; no?: Block; no_daily_downtrend?: Block; review?: { note: string } };
  paper_lane?: PaperBook;
};
type PaperTrade = { symbol: string; entry_date: string; entry_price: number; stop_close_at_or_below: number; target: number;
  sessions_held?: number; last_close?: number; exit_date?: string; exit_price?: number; exit_reason?: string; ret_pct?: number };
/** The paper book the nightly list keeps: BUY rows opened at the close, closed on the stop, the first target or session 20. */
type PaperBook = { signal_bar: string; open: PaperTrade[]; closed: PaperTrade[]; not_booked?: Record<string, string>;
  summary: { open: number; closed: number; mean_pct: number | null; up: number } };

function PaperBookNote({ b }: { b: PaperBook }) {
  const pctOf = (t: PaperTrade) => (t.last_close == null ? null : (t.last_close / t.entry_price - 1) * 100);
  const last = b.closed.slice(-5).reverse();
  return (
    <div style={{ fontSize: 12, marginTop: 6, lineHeight: 1.55, border: "1px solid var(--border)", borderRadius: 6, padding: "6px 10px" }}>
      <b>Paper account.</b> Each BUY is bought in the IBKR paper account at the next open, $2,000 a trade, 5 open at most, and sold on a close at or
      below the stop, a close at or above the last target, or session 20. Nothing is placed in the live account.
      <div>
        Open ({b.open.length}): {b.open.length === 0 ? "none" : b.open.map((t) => {
          const p = pctOf(t);
          return `${t.symbol} from ${t.entry_price} on ${day(t.entry_date)}${p == null || !t.sessions_held ? "" : ` (${p >= 0 ? "+" : ""}${p.toFixed(1)}%, ${t.sessions_held} sessions)`}`;
        }).join("; ")}.
      </div>
      <div>
        Closed ({b.summary.closed}){b.summary.closed > 0 && b.summary.mean_pct != null ? `: ${b.summary.up} up, mean ${b.summary.mean_pct >= 0 ? "+" : ""}${b.summary.mean_pct}% at the close` : ""}
        {last.length > 0 && <>. Latest: {last.map((t) => `${t.symbol} ${(t.ret_pct ?? 0) >= 0 ? "+" : ""}${t.ret_pct}% (${t.exit_reason})`).join("; ")}</>}.
        {b.summary.closed < 20 && " Under 20 closed trades this is a count, not a result."}
      </div>
      {b.not_booked && Object.keys(b.not_booked).length > 0 && (
        <div style={{ color: "var(--text-dim)" }}>Not booked: {Object.entries(b.not_booked).map(([k, v]) => `${k} (${v})`).join("; ")}.</div>
      )}
    </div>
  );
}

const WARN = "#d29922", OK = "#3fb950", BAD = "#f85149";
const TONE: Record<string, string> = { BUY: OK, WAIT: WARN, NO: BAD, "CANNOT TELL": "var(--text-dim)" };
const px = (v: number | null | undefined) => (v == null ? "—" : v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const pct = (v: unknown) => (typeof v === "number" ? `${v >= 0 ? "+" : ""}${v.toFixed(2)}%` : "not read");
const day = (iso: string) => new Date(`${iso.slice(0, 10)}T12:00:00Z`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
const pts = (list?: Pt[]) => (list?.length ? list.map((p) => `${px(p.price)} (${p.on ?? p.at})`).join(" → ") : "none in the window");

// ── the verify columns, as text: the table and the CSV export say the same thing ──
const laneText = (v?: Verify) => {
  const sw = v?.semis_switch;
  if (!v?.lane) return "";
  if (!sw) return v.lane;
  return `${v.lane} · semis switch ${sw.on == null ? "cannot tell" : sw.on ? "ON" : "OFF"}${sw.size === "half" ? " (half size)" : ""}`;
};
const arrow = (l?: number[]) => (l?.length ? l.map((x) => px(x)).join(" → ") : "none");
const sgn = (v: number | null | undefined, d = 1) => (v == null ? "not read" : `${v >= 0 ? "+" : ""}${v.toFixed(d)}%`);
const levelText = (r: Row) => (r.level == null ? "" : `${r.verdict === "WAIT" ? "close above " : "limit "}${px(r.level)}`);
const stopText = (r: Row) => (r.stop != null ? `close below ${px(r.stop)}`
  : r.verify?.swing_low_below_close != null ? `last swing low ${px(r.verify.swing_low_below_close)}` : "");
const earnText = (v?: Verify) => {
  const e = v?.earnings;
  if (!e) return "not read";
  if (!e.held) return e.note ?? "EARNINGS NOT HELD";
  return `last ${e.last ?? "unknown"} · next ${e.next ?? "unknown"}${e.next_estimated ? " (ESTIMATE, not on the calendar)" : ""}`;
};
const newsText = (v?: Verify) => {
  const n = v?.news;
  if (!n) return "not read";
  if (!n.read) return n.note ?? "NEWS NOT READ";
  return `${n.count}${n.at_least ? "+" : ""} since ${n.since}${n.top ? `: ${n.top.title}` : ""}${n.source ? ` [${n.source}]` : ""}`;
};

const CSV: Array<[string, (r: Row) => string | number | null | undefined]> = [
  ["Name", (r) => r.symbol], ["Lane", (r) => laneText(r.verify)], ["Semis switch", (r) => r.verify?.semis_switch?.note], ["Verdict", (r) => `${r.verdict} (${r.label ?? "not proven"})`],
  ["Level", levelText], ["Stop", stopText], ["Target 1", (r) => r.targets?.[0]], ["Target 2", (r) => r.targets?.[1]],
  ["Reason", (r) => r.reason], ["Decided at step", (r) => r.step], ["Close", (r) => r.close],
  ["Trend", (r) => r.verify?.trend], ["Last 2 daily swing highs", (r) => arrow(r.verify?.swing_highs)],
  ["Last 2 daily swing lows", (r) => arrow(r.verify?.swing_lows)],
  ["Close vs 50-day %", (r) => r.verify?.pct_vs_50d], ["Close vs 200-day %", (r) => r.verify?.pct_vs_200d],
  ["RSI(14)", (r) => r.verify?.rsi14], ["5-day move %", (r) => r.verify?.move_5d_pct],
  ["Sector fund", (r) => r.verify?.sector_fund], ["Sector fund 5-day %", (r) => r.verify?.fund_move_5d_pct],
  ["Earnings last", (r) => r.verify?.earnings?.last], ["Earnings next", (r) => r.verify?.earnings?.next],
  ["Earnings note", (r) => (r.verify?.earnings?.held ? (r.verify.earnings.next_estimated ? "next date is an ESTIMATE" : "") : earnText(r.verify))],
  ["News count", (r) => (r.verify?.news?.read ? `${r.verify.news.count}${r.verify.news.at_least ? "+" : ""}` : newsText(r.verify))],
  ["News source", (r) => r.verify?.news?.source], ["News source note", (r) => r.verify?.news?.source_note],
  ["Top headline", (r) => r.verify?.news?.top?.title], ["Headline link", (r) => r.verify?.news?.top?.link],
  ["As of", (r) => r.as_of],
];

function exportCsv(a: Art) {
  const cell = (v: unknown) => {
    let t = v == null ? "" : String(v);
    if (/^[=+\-@]/.test(t) && typeof v !== "number") t = `'${t}`; // a spreadsheet must not run a headline as a formula
    return /[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t;
  };
  const lines = [CSV.map(([h]) => cell(h)).join(","), ...a.rows.map((r) => CSV.map(([, f]) => cell(f(r))).join(","))];
  const url = URL.createObjectURL(new Blob([lines.join("\n") + "\n"], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `desk-verdicts-${a.bars_as_of ?? "undated"}.csv`;
  link.click();
  URL.revokeObjectURL(url);
}

function Evidence({ r }: { r: Row }) {
  const e = r.evidence ?? {};
  const s = e.sector ?? {};
  const line = { marginTop: 3 };
  return (
    <div>
      <div><b>Decided at step:</b> {r.step}. {r.level_kind && r.level != null ? `Level is a ${r.level_kind} ${px(r.level)}. ` : ""}{r.stop_rule ? `Stop: ${r.stop_rule}${e.stop_note ? ` (${e.stop_note})` : ""}.` : ""}
        {e.reward_to_risk?.length ? ` Reward against risk: ${e.reward_to_risk.map((x, i) => `${x} to 1 at target ${i + 1}`).join(", ")}.` : ""}</div>
      {e.sma50 != null && (
        <div style={line}><b>Averages:</b> close {px(r.close)} · 50-day {px(e.sma50)} ({pct(e.pct_vs_50d)}) · 200-day {px(e.sma200)} · 3-month range {px(e.range_3m?.low)} to {px(e.range_3m?.high)}</div>
      )}
      {e.daily_swing_highs && <div style={line}><b>Daily swing highs:</b> {pts(e.daily_swing_highs)}</div>}
      {e.daily_swing_lows && <div style={line}><b>Daily swing lows:</b> {pts(e.daily_swing_lows)}</div>}
      {e.swing_highs_30m && <div style={line}><b>30-minute swing highs (5 sessions):</b> {pts(e.swing_highs_30m)}</div>}
      <div style={line}>
        <b>Sector:</b> {s.fund ? `${s.fund} ${pct(s.fund_1d_pct)} on the day, ${pct(s.fund_5d_pct)} over 5 sessions` : "no sector fund mapped"} · SPY {pct(s.spy_1d_pct)} / {pct(s.spy_5d_pct)} · QQQ {pct(s.qqq_1d_pct)} / {pct(s.qqq_5d_pct)}
      </div>
      {e.earnings_check?.map((c) => (
        <div key={c.check + c.why} style={line}>
          <b>Earnings check:</b> <span style={{ color: c.status === "CLEAR" ? OK : c.status === "STOP" ? BAD : WARN, fontWeight: 600 }}>{c.status}</span> {c.why}
        </div>
      ))}
      <div style={{ ...line, color: "var(--text-dim)" }}>Your live book is not read by this list: holdings and group exposure are yours to check.</div>
      {e.news && (
        <div style={line}>
          <b>News:</b> {e.news.scored ? `scored; headlines since ${e.news.since}` : <span style={{ color: WARN }}>not scored ({e.news.why}). Read the headlines yourself.</span>}
          {(e.headlines ?? []).map((h) => (
            <div key={h.title + h.published_at} style={{ paddingLeft: 12 }}>
              {h.material ? <b style={{ color: WARN }}>material </b> : null}{h.title} <span style={{ color: "var(--text-dim)" }}>({h.about}{h.published_at ? `, ${h.published_at.slice(0, 10)}` : ""})</span>
            </div>
          ))}
        </div>
      )}
      {!e.earnings_check && r.verdict !== "CANNOT TELL" && r.step.startsWith("1") && (
        <div style={{ ...line, color: "var(--text-dim)" }}>Earnings, 30-minute bars and news were not read: the row was decided at step 1.</div>
      )}
      <div style={{ marginTop: 10, maxWidth: 1100 }} onClick={(ev) => ev.stopPropagation()}>
        <SymbolChartCard symbol={r.symbol} height={340} />
      </div>
    </div>
  );
}

const COLS = ["Name", "Lane", "Verdict", "Level", "Stop", "Target", "Reason", "Trend (swing highs / lows)", "vs 50d / 200d", "RSI 14",
  "5 days vs sector fund", "Earnings", "News (2 sessions)", "As of"];

function Facts({ r, td }: { r: Row; td: React.CSSProperties }) {
  const v = r.verify;
  const nw = { ...td, whiteSpace: "nowrap" as const };
  if (!v || v.trend == null) {
    return <td colSpan={6} style={{ ...td, color: "var(--text-dim)" }}>{v?.note ?? (v && Object.keys(v).length ? "not computed: no daily bars for this row"
      : "this list was built before these columns existed; they arrive with the next nightly list")}</td>;
  }
  const e = v.earnings, n = v.news;
  const tone = v.trend === "Up" ? OK : v.trend === "Down" ? BAD : WARN;
  return (
    <>
      <td style={nw}><b style={{ color: tone }}>{v.trend}</b> · highs {arrow(v.swing_highs)} · lows {arrow(v.swing_lows)}</td>
      <td style={nw}>{sgn(v.pct_vs_50d)} / {sgn(v.pct_vs_200d)}</td>
      <td style={nw}>{v.rsi14 ?? "—"}</td>
      <td style={nw}>{sgn(v.move_5d_pct)} vs {v.sector_fund ? `${v.sector_fund} ${sgn(v.fund_move_5d_pct)}` : "no sector fund"}</td>
      <td style={{ ...nw, color: !e?.held || e.next_estimated ? WARN : undefined, fontWeight: e && !e.held ? 700 : undefined }}>{earnText(v)}</td>
      <td style={{ ...td, minWidth: 220, color: n && !n.read ? WARN : undefined }} onClick={(ev) => ev.stopPropagation()}>
        {!n ? "not read" : !n.read ? <b>{n.note}</b> : (
          <>
            {n.count}{n.at_least ? "+" : ""} headline{n.count === 1 ? "" : "s"}
            {n.top && <>: {n.top.link ? <a href={n.top.link} target="_blank" rel="noopener noreferrer">{n.top.title}</a> : n.top.title}</>}
            {n.source && <div style={{ fontSize: 11, color: "var(--text-muted)" }}>{n.source}</div>}
            {n.source_note && <div style={{ fontSize: 11, color: WARN }}>{n.source_note}</div>}
          </>
        )}
      </td>
    </>
  );
}

// ── the candidate lists, held in TradePro and edited here (19 Dec 2026) ──
// The desk does not read the owner's IBKR watchlists: they sit under his live
// login. The names are stored in settings (desk_verdict_lists) instead.
const LISTS_KEY = "desk_verdict_lists";
type CandList = { name: string; lane: string; symbols: string[] };
const tickers = (text: string) => Array.from(new Set(text.toUpperCase().split(/[\s,;]+/).filter((t) => /^[A-Z][A-Z0-9.-]{0,9}$/.test(t))));

function ListsEditor() {
  const [lists, setLists] = useState<CandList[] | null>(null);
  const [text, setText] = useState<string[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.settingsKv()
      .then((r) => {
        const row = r.settings.find((x) => x.key === LISTS_KEY);
        const v = row?.value as { lists?: CandList[] } | undefined;
        const got = Array.isArray(v?.lists) ? v!.lists! : [];
        setLists(got);
        setText(got.map((l) => (l.symbols ?? []).join(", ")));
        if (!row) setMsg("No lists are stored yet.");
      })
      .catch(() => setMsg("The lists could not be read."));
  }, []);

  if (!lists) return <div style={{ fontSize: 12, color: "var(--text-dim)", marginTop: 8 }}>{msg ?? "Loading the candidate lists…"}</div>;

  const save = async () => {
    setBusy(true);
    const next = lists.map((l, i) => ({ ...l, symbols: tickers(text[i] ?? "") }));
    try {
      await api.updateSettingKv(LISTS_KEY, { lists: next });
      setLists(next);
      setText(next.map((l) => l.symbols.join(", ")));
      setMsg(`Saved ${next.map((l) => `${l.name}: ${l.symbols.length}`).join(", ")}. The table changes with the next nightly list.`);
    } catch (e) {
      setMsg(`NOT SAVED: ${e instanceof Error ? e.message.slice(0, 160) : "the request failed"}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ marginTop: 8, fontSize: 12, lineHeight: 1.5 }}>
      <div style={{ color: "var(--text-dim)" }}>
        These lists are held in TradePro, not read from IBKR. Type tickers separated by commas or spaces. Names you add are harvested and
        judged from the next nightly run.
      </div>
      {lists.map((l, i) => (
        <div key={l.name} style={{ marginTop: 6 }}>
          <b>{l.name}</b> <span style={{ color: "var(--text-dim)" }}>— lane {l.lane}, {tickers(text[i] ?? "").length} names</span>
          <textarea value={text[i] ?? ""} onChange={(e) => setText(text.map((t, j) => (j === i ? e.target.value : t)))} rows={3}
            style={{ display: "block", width: "100%", boxSizing: "border-box", marginTop: 3, background: "transparent", color: "var(--text)",
                     border: "1px solid var(--border)", borderRadius: 4, padding: 6, fontSize: 12, fontFamily: "inherit" }} />
        </div>
      ))}
      <div style={{ marginTop: 6, display: "flex", gap: 10, alignItems: "center" }}>
        {lists.length > 0 && (
          <button onClick={() => void save()} disabled={busy}
            style={{ background: "transparent", color: "var(--text)", border: "1px solid var(--border)", borderRadius: 4, padding: "3px 10px", fontSize: 12, cursor: "pointer" }}>
            {busy ? "Saving…" : "Save lists"}
          </button>
        )}
        {msg && <span style={{ color: msg.startsWith("NOT SAVED") ? BAD : "var(--text-dim)" }}>{msg}</span>}
      </div>
    </div>
  );
}

const rec = (name: string, b?: Block) => {
  if (!b) return null;
  const h = (n: number, x: Horizon) => `${n} sessions: ${x.graded} graded${x.graded ? `, mean ${pct(x.mean_return_pct)}, ${x.mean_vs_spy_pts ?? "—"} pts against SPY, ${x.mean_vs_own_average_pts ?? "—"} pts against the stock's own average, ${x.won_pct}% up` : ""}`;
  return <div>{name}: {b.logged} logged · {h(5, b.sessions_5)} · {h(20, b.sessions_20)}</div>;
};

export function DeskVerdictsCard() {
  const [a, setA] = useState<Art | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);

  useEffect(() => {
    const load = () => api.todaySetupsArtifact("desk_verdicts")
      .then((r) => { setA(r.artifact as Art); setErr(null); })
      .catch(() => setErr("not published yet — it publishes each night after the daily bar harvest"));
    void load();
    const t = setInterval(load, 300_000);
    return () => clearInterval(t);
  }, []);

  const frame = { border: "1px solid var(--border)", borderRadius: 8, padding: "12px 14px", marginBottom: 16 };
  const title = <b style={{ fontSize: 15 }}>Desk verdicts — BUY / WAIT / NO per candidate (not proven, no orders)</b>;
  if (!a) return <div style={frame}>{title}<div style={{ fontSize: 12.5, color: "var(--text-dim)", marginTop: 4 }}>{err ?? "Loading…"}</div></div>;

  const sess = a.bars_as_of;
  const ageDays = sess ? Math.floor((Date.now() - new Date(`${sess}T21:00:00Z`).getTime()) / 86_400_000) : null;
  const stale = ageDays == null || ageDays > 3;
  const ny = new Date(new Date().toLocaleString("en-US", { timeZone: "America/New_York" }));
  const nyDay = `${ny.getFullYear()}-${String(ny.getMonth() + 1).padStart(2, "0")}-${String(ny.getDate()).padStart(2, "0")}`;
  const nyMin = ny.getHours() * 60 + ny.getMinutes();
  const weekday = ny.getDay() >= 1 && ny.getDay() <= 5;
  const sessionOpen = weekday && nyMin >= 570 && nyMin < 960;
  const behind = !!sess && weekday && (sessionOpen || (nyMin >= 960 && sess < nyDay));
  const th = { textAlign: "left" as const, fontWeight: 600, padding: "4px 8px", color: "var(--text-dim)", fontSize: 11.5, whiteSpace: "nowrap" as const };
  const td = { padding: "5px 8px", fontSize: 12.5, fontVariantNumeric: "tabular-nums" as const, verticalAlign: "top" as const };
  const fr = a.forward_record;

  return (
    <div style={frame}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 12, flexWrap: "wrap", alignItems: "baseline" }}>
        {title}
        <span style={{ fontSize: 11.5, color: stale ? WARN : "var(--text-muted)", display: "flex", gap: 10, alignItems: "center" }}>
          {sess ? `on the ${day(sess)} close` : "no bars read"}{stale ? " — STALE" : ""}
          <button onClick={() => exportCsv(a)} title="Download every row and column as a CSV file"
            style={{ background: "transparent", color: "var(--text)", border: "1px solid var(--border)", borderRadius: 4, padding: "2px 8px", fontSize: 11.5, cursor: "pointer" }}>
            Export CSV
          </button>
          <button onClick={() => setEditing((e) => !e)} aria-pressed={editing} title="Add or remove names on the candidate lists"
            style={{ background: "transparent", color: "var(--text)", border: "1px solid var(--border)", borderRadius: 4, padding: "2px 8px", fontSize: 11.5, cursor: "pointer" }}>
            {editing ? "Close lists" : "Edit lists"}
          </button>
        </span>
      </div>
      {editing && <ListsEditor />}
      {behind && sess && (
        <div style={{ fontSize: 12.5, color: WARN, marginTop: 6, fontWeight: 600 }}>
          {sessionOpen ? "The US session is open." : "Today's session has closed and this list has not been rebuilt yet."}{" "}
          Every level below is from the {day(sess)} close, not now.
        </div>
      )}
      <div style={{ fontSize: 12, color: "var(--text-dim)", marginTop: 4, lineHeight: 1.55 }}>
        {a.headline} Six steps in a fixed order, first match wins: daily downtrend, earnings within 2 sessions (both NO); falling
        30-minute highs, a material headline, more than 2% above the 50-day (all WAIT; when headlines could not be scored the row says so and you read them); then BUY only for an uptrend pullback or the bottom of a
        3-month range. These are judgement rules and have not passed a test; each BUY and each WAIT with a trigger is logged and graded 5 and 20
        sessions later. A missing input gives CANNOT TELL and names what is missing. The columns after Reason are facts for your own check and
        decide nothing. Your live book is not read: this is a signal list, and whether to trade it in the live account is your decision. Click a row for its evidence.
      </div>
      {a.paper_lane && <PaperBookNote b={a.paper_lane} />}
      <div style={{ overflowX: "auto", marginTop: 8 }}>
        <table style={{ borderCollapse: "collapse", width: "100%" }}>
          <thead>
            <tr style={{ borderBottom: "1px solid var(--border)" }}>
              {COLS.map((h) => <th key={h} style={th}>{h}</th>)}
            </tr>
          </thead>
          <tbody>
            {a.rows.map((r) => (
              <Fragment key={r.symbol}>
                <tr style={{ borderBottom: "1px solid var(--border)", cursor: "pointer" }} onClick={() => setOpen(open === r.symbol ? null : r.symbol)}>
                  <td style={{ ...td, fontWeight: 700, color: "var(--accent, #58a6ff)" }}>{r.symbol}</td>
                  <td style={{ ...td, whiteSpace: "nowrap" }} title={r.verify?.semis_switch?.note}>{laneText(r.verify) || "—"}</td>
                  <td style={{ ...td, fontWeight: 700, color: TONE[r.verdict], whiteSpace: "nowrap" }}>{r.verdict}</td>
                  <td style={{ ...td, whiteSpace: "nowrap" }}>{levelText(r) || "—"}</td>
                  <td style={{ ...td, whiteSpace: "nowrap", color: r.stop == null ? "var(--text-dim)" : undefined }}>{stopText(r) || "—"}</td>
                  <td style={{ ...td, whiteSpace: "nowrap" }}>{r.targets?.length ? r.targets.map((t) => px(t)).join(" then ") : "—"}</td>
                  <td style={{ ...td, minWidth: 280 }}>
                    {r.reason}
                    {r.news_note && <div style={{ color: WARN, fontSize: 11.5, marginTop: 2 }}>{r.news_note}</div>}
                  </td>
                  <Facts r={r} td={td} />
                  <td style={{ ...td, whiteSpace: "nowrap", color: r.as_of && r.as_of === sess ? undefined : WARN }}>{r.as_of ? day(r.as_of) : "no bar"}</td>
                </tr>
                {open === r.symbol && (
                  <tr style={{ borderBottom: "1px solid var(--border)" }}>
                    <td colSpan={COLS.length} style={{ padding: "6px 10px 10px 24px", fontSize: 12, lineHeight: 1.6 }}><Evidence r={r} /></td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
      {fr && (
        <div style={{ fontSize: 12, color: "var(--text-dim)", marginTop: 8, lineHeight: 1.55 }}>
          <b>Forward record</b> (from the {day(fr.starts)} session): {fr.review?.note ?? fr.note}
          {rec("BUY", fr.buy)}
          {rec("WAIT with a trigger", fr.wait_with_trigger)}
          {rec("NO", fr.no)}
          {rec("NO for a daily downtrend", fr.no_daily_downtrend)}
        </div>
      )}
    </div>
  );
}
