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

import { api } from "../../api/client";

type Check = { check: string; status: string; why: string };
type Pt = { on?: string; at?: string; price: number };
type Row = {
  symbol: string; verdict: "BUY" | "WAIT" | "NO" | "CANNOT TELL"; label: string; step: string; reason: string;
  as_of: string | null; close: number | null; level: number | null; level_kind: string | null;
  stop: number | null; stop_rule: string | null; targets: number[]; sector_fund?: string | null;
  evidence: {
    sma50?: number; sma200?: number; pct_vs_50d?: number; range_3m?: { low: number; high: number };
    daily_swing_highs?: Pt[]; daily_swing_lows?: Pt[]; swing_highs_30m?: Pt[];
    book_checks?: Check[]; book_as_of?: string | null; checked_trade?: string;
    headlines?: Array<{ title: string; published_at: string | null; about: string; material: boolean | null; sentiment: number | null }>;
    news?: { scored: boolean; why?: string; since?: string };
    sector?: Record<string, number | string | null>;
    stop_note?: string | null;
  };
};
type Horizon = { graded: number; mean_return_pct: number | null; mean_vs_spy_pts: number | null; mean_vs_own_average_pts: number | null; won_pct: number | null };
type Block = { logged: number; sessions_5: Horizon; sessions_20: Horizon };
type Art = {
  as_of_utc: string; bars_as_of: string | null; headline: string; label: string; rows: Row[];
  counts: Record<string, number>; not_reached?: string[];
  book?: { as_of: string | null; note: string | null; checked_trade_size: string };
  forward_record?: { starts: string; note?: string; buy?: Block; wait_with_trigger?: Block; review?: { note: string } };
};

const WARN = "#d29922", OK = "#3fb950", BAD = "#f85149";
const TONE: Record<string, string> = { BUY: OK, WAIT: WARN, NO: BAD, "CANNOT TELL": "var(--text-dim)" };
const px = (v: number | null | undefined) => (v == null ? "—" : v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const pct = (v: unknown) => (typeof v === "number" ? `${v >= 0 ? "+" : ""}${v.toFixed(2)}%` : "not read");
const day = (iso: string) => new Date(`${iso.slice(0, 10)}T12:00:00Z`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
const pts = (list?: Pt[]) => (list?.length ? list.map((p) => `${px(p.price)} (${p.on ?? p.at})`).join(" → ") : "none in the window");

function Evidence({ r }: { r: Row }) {
  const e = r.evidence ?? {};
  const s = e.sector ?? {};
  const line = { marginTop: 3 };
  return (
    <div>
      <div><b>Decided at step:</b> {r.step}. {r.level_kind && r.level != null ? `Level is a ${r.level_kind} ${px(r.level)}. ` : ""}{r.stop_rule ? `Stop: ${r.stop_rule}${e.stop_note ? ` (${e.stop_note})` : ""}.` : ""}</div>
      {e.sma50 != null && (
        <div style={line}><b>Averages:</b> close {px(r.close)} · 50-day {px(e.sma50)} ({pct(e.pct_vs_50d)}) · 200-day {px(e.sma200)} · 3-month range {px(e.range_3m?.low)} to {px(e.range_3m?.high)}</div>
      )}
      {e.daily_swing_highs && <div style={line}><b>Daily swing highs:</b> {pts(e.daily_swing_highs)}</div>}
      {e.daily_swing_lows && <div style={line}><b>Daily swing lows:</b> {pts(e.daily_swing_lows)}</div>}
      {e.swing_highs_30m && <div style={line}><b>30-minute swing highs (5 sessions):</b> {pts(e.swing_highs_30m)}</div>}
      <div style={line}>
        <b>Sector:</b> {s.fund ? `${s.fund} ${pct(s.fund_1d_pct)} on the day, ${pct(s.fund_5d_pct)} over 5 sessions` : "no sector fund mapped"} · SPY {pct(s.spy_1d_pct)} / {pct(s.spy_5d_pct)} · QQQ {pct(s.qqq_1d_pct)} / {pct(s.qqq_5d_pct)}
      </div>
      {e.book_checks && (
        <div style={line}>
          <b>Book checks</b> (book from {e.book_as_of ?? "an unknown date"}, checked as {e.checked_trade}):
          {e.book_checks.map((c) => (
            <div key={c.check + c.why} style={{ paddingLeft: 12 }}>
              <span style={{ color: c.status === "CLEAR" ? OK : c.status === "STOP" ? BAD : WARN, fontWeight: 600 }}>{c.status}</span> {c.check}: {c.why}
            </div>
          ))}
        </div>
      )}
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
      {!e.book_checks && r.verdict !== "CANNOT TELL" && r.step.startsWith("1") && (
        <div style={{ ...line, color: "var(--text-dim)" }}>Book, earnings, 30-minute bars and news were not read: the row was decided at step 1.</div>
      )}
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
        <span style={{ fontSize: 11.5, color: stale ? WARN : "var(--text-muted)" }}>
          {sess ? `on the ${day(sess)} close` : "no bars read"}{stale ? " — STALE" : ""}
        </span>
      </div>
      {behind && sess && (
        <div style={{ fontSize: 12.5, color: WARN, marginTop: 6, fontWeight: 600 }}>
          {sessionOpen ? "The US session is open." : "Today's session has closed and this list has not been rebuilt yet."}{" "}
          Every level below is from the {day(sess)} close, not now.
        </div>
      )}
      <div style={{ fontSize: 12, color: "var(--text-dim)", marginTop: 4, lineHeight: 1.55 }}>
        {a.headline} Seven steps in a fixed order, first match wins: daily downtrend, your book, earnings within 2 sessions (all NO); falling
        30-minute highs, a material headline, more than 2% above the 50-day (all WAIT); then BUY only for an uptrend pullback or the bottom of a
        3-month range. These are judgement rules and have not passed a test; each BUY and each WAIT with a trigger is logged and graded 5 and 20
        sessions later. A missing input gives CANNOT TELL and names what is missing. Click a row for its evidence. You place any order yourself.
      </div>
      {a.book?.note && <div style={{ fontSize: 12.5, color: WARN, marginTop: 6 }}>{a.book.note}</div>}
      <div style={{ overflowX: "auto", marginTop: 8 }}>
        <table style={{ borderCollapse: "collapse", width: "100%" }}>
          <thead>
            <tr style={{ borderBottom: "1px solid var(--border)" }}>
              {["Name", "Verdict", "Level", "Stop", "Target", "Reason", "As of"].map((h) => <th key={h} style={th}>{h}</th>)}
            </tr>
          </thead>
          <tbody>
            {a.rows.map((r) => (
              <Fragment key={r.symbol}>
                <tr style={{ borderBottom: "1px solid var(--border)", cursor: "pointer" }} onClick={() => setOpen(open === r.symbol ? null : r.symbol)}>
                  <td style={{ ...td, fontWeight: 700, color: "var(--accent, #58a6ff)" }}>{r.symbol}</td>
                  <td style={{ ...td, fontWeight: 700, color: TONE[r.verdict], whiteSpace: "nowrap" }}>{r.verdict}</td>
                  <td style={{ ...td, whiteSpace: "nowrap" }}>{r.level == null ? "—" : `${r.verdict === "WAIT" ? "close above " : "limit "}${px(r.level)}`}</td>
                  <td style={{ ...td, whiteSpace: "nowrap" }}>{r.stop == null ? "—" : `close below ${px(r.stop)}`}</td>
                  <td style={{ ...td, whiteSpace: "nowrap" }}>{r.targets?.length ? r.targets.map((t) => px(t)).join(" then ") : "—"}</td>
                  <td style={{ ...td, minWidth: 280 }}>{r.reason}</td>
                  <td style={{ ...td, whiteSpace: "nowrap", color: r.as_of && r.as_of === sess ? undefined : WARN }}>{r.as_of ? day(r.as_of) : "no bar"}</td>
                </tr>
                {open === r.symbol && (
                  <tr style={{ borderBottom: "1px solid var(--border)" }}>
                    <td colSpan={7} style={{ padding: "6px 10px 10px 24px", fontSize: 12, lineHeight: 1.6 }}><Evidence r={r} /></td>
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
        </div>
      )}
    </div>
  );
}
