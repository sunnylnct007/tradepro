/**
 * The desk header (owner's note, 21 Dec 2026): the market light, the watchlist
 * momentum top 10, and how many STOPs the owner overrode this month and last.
 *
 * Display only. The light is "not proven": it is a reading of the last close,
 * not a tested rule, and the four-asset core ignores it. NO ORDERS.
 *
 * Sources: today-setups/desk-market (tradepro-desk-market, each evening after
 * the desk verdicts) and settings `pre_trade_overrides` (written by
 * pre_trade_check when the owner goes ahead against a STOP).
 */
import { useEffect, useState } from "react";
import type React from "react";

import { api } from "../../api/client";

type Input = { input: string; read: boolean; passes?: boolean; value?: string; flip?: string | null; note?: string };
type Light = { light: "GREEN" | "AMBER" | "RED" | "NOT KNOWN"; label: string; why: string; inputs: Input[]; desk_line: string | null; rule: string; note: string; vix_source?: string | null };
type TopRow = {
  rank: number; symbol: string; score: number; ret_3m_pct: number; ret_6m_pct: number; ret_12m_pct: number;
  vs_50d_pct: number; vs_200d_pct: number; next_earnings: string | null; next_earnings_estimated: boolean | null;
  earnings_note: string | null; desk_verdict: string | null; desk_reason: string | null; desk_note: string | null;
  fading?: boolean; fading_why?: string | null;
};
type Top = { heading: string; no_new_buys: boolean; rows: TopRow[]; fading?: TopRow[]; fading_rule?: string; ranked: number; left_out: Record<string, string>;
  universe: Array<{ name: string; names: number }>; universe_note: string; rule: string; desk_note?: string | null };
type Art = { as_of_utc: string; bars_as_of: string | null; label: string; light: Light; top10: Top };
type Override = { on: string; trade?: string; reason?: string };

const OK = "#3fb950", WARN = "#d29922", BAD = "#f85149", DIM = "var(--text-dim)";
const TONE: Record<string, string> = { GREEN: OK, AMBER: WARN, RED: BAD, "NOT KNOWN": DIM };
const VERDICT: Record<string, string> = { BUY: OK, WAIT: WARN, NO: BAD };
const NAME: Record<string, string> = {
  spy_200d: "SPY against its 200-day", qqq_200d: "QQQ against its 200-day", qqq_50d: "QQQ against its 50-day",
  vix_5_sessions: "VIX over 5 sessions", breadth_50d: "Tracked S&P members above their 50-day", macro_regime: "Macro regime",
};
const sgn = (v: number) => `${v >= 0 ? "+" : ""}${v.toFixed(1)}%`;
const day = (iso: string) => new Date(`${iso.slice(0, 10)}T12:00:00Z`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
const TH: React.CSSProperties = { textAlign: "right", padding: "3px 8px", fontWeight: 600, color: DIM, whiteSpace: "nowrap" };
const TD: React.CSSProperties = { textAlign: "right", padding: "3px 8px", whiteSpace: "nowrap" };

/** Overrides in the month of `ref` ("YYYY-MM"). */
export function overridesIn(log: Override[], month: string): number {
  return log.filter((o) => typeof o?.on === "string" && o.on.startsWith(month)).length;
}
export function monthKeys(now: Date): [string, string] {
  const k = (d: Date) => `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
  return [k(now), k(new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - 1, 1)))];
}

/** `part`: "light" is the one-line light for the top of the Candidates page; "top10" is the
 *  momentum ranking and the override count, shown under Sources. Omitted: both, as before. */
export function MarketLightCard({ part }: { part?: "light" | "top10" } = {}) {
  const showLight = part !== "top10", showTop = part !== "light";
  const [a, setA] = useState<Art | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [log, setLog] = useState<Override[] | null>(null);
  const [logErr, setLogErr] = useState(false);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    const load = () => {
      api.todaySetupsArtifact("desk-market")
        .then((r) => { setA(r.artifact as Art); setErr(null); })
        .catch(() => setErr("not published yet: it is built each evening after the daily bar harvest"));
      api.settingsKv()
        .then((r) => {
          const v = r.settings.find((x) => x.key === "pre_trade_overrides")?.value;
          setLog(Array.isArray(v) ? (v as Override[]) : []);
          setLogErr(false);
        })
        .catch(() => setLogErr(true));
    };
    load();
    const t = setInterval(load, 300_000);
    return () => clearInterval(t);
  }, []);

  const [thisMonth, lastMonth] = monthKeys(new Date());
  // older than a long weekend: the light is then a reading of an old close, and says so
  const stale = !a?.bars_as_of || (Date.now() - new Date(`${a.bars_as_of}T21:00:00Z`).getTime()) / 86_400_000 > 4;
  const overrides = logErr || !log
    ? "Overrides of a STOP: not read."
    : `Overrides of a STOP: ${overridesIn(log, thisMonth)} this month, ${overridesIn(log, lastMonth)} last month.`;

  return (
    <div style={{ border: "1px solid var(--border)", borderRadius: 8, padding: "12px 14px", marginBottom: 16 }}>
      {err && <div style={{ fontSize: 13, color: DIM }}>Market light: {err}.</div>}
      {a && (
        <>
          {showLight && (<>
          <div style={{ display: "flex", alignItems: "baseline", gap: 10, flexWrap: "wrap" }}>
            <span style={{ fontWeight: 700, color: TONE[a.light.light] ?? DIM }}>● Market light {a.light.light}</span>
            <span style={{ fontSize: 12, color: stale ? WARN : DIM }}>({a.light.label}, at the {a.bars_as_of ? day(a.bars_as_of) : "last"} close{stale ? ": STALE" : ""})</span>
            <span style={{ fontSize: 13 }}>{a.light.why}</span>
            {part === "light" && a.light.desk_line && (
              <span style={{ fontSize: 13, fontWeight: 600, color: BAD }}>{a.light.desk_line[0].toUpperCase() + a.light.desk_line.slice(1)}.</span>
            )}
            <button onClick={() => setOpen(!open)}
              style={{ background: "transparent", color: "var(--text)", border: "1px solid var(--border)", borderRadius: 4, padding: "2px 8px", fontSize: 11.5, cursor: "pointer", marginLeft: "auto" }}>
              {open ? "Hide the inputs" : "Show the inputs"}
            </button>
          </div>
          {part !== "light" && a.light.desk_line && (
            <div style={{ marginTop: 4, fontWeight: 600, color: BAD }}>{a.light.desk_line[0].toUpperCase() + a.light.desk_line.slice(1)}.</div>
          )}
          {open && (
            <div style={{ marginTop: 8 }}>
              <table style={{ borderCollapse: "collapse", fontSize: 12 }}>
                <thead><tr><th style={{ ...TH, textAlign: "left" }}>Input</th><th style={{ ...TH, textAlign: "left" }}>Reading</th><th style={{ ...TH, textAlign: "left" }}>What flips it</th></tr></thead>
                <tbody>
                  {a.light.inputs.map((r) => (
                    <tr key={r.input} style={{ borderTop: "1px solid var(--border)" }}>
                      <td style={{ ...TD, textAlign: "left" }}>{NAME[r.input] ?? r.input}</td>
                      <td style={{ ...TD, textAlign: "left", whiteSpace: "normal", color: !r.read ? DIM : r.passes ? undefined : WARN }}>
                        {r.read ? r.value : `NOT READ: ${r.note}`}
                      </td>
                      <td style={{ ...TD, textAlign: "left", color: DIM }}>{r.flip ?? ""}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div style={{ fontSize: 11, color: DIM, marginTop: 6, lineHeight: 1.5 }}>{a.light.rule} {a.light.note}</div>
            </div>
          )}
          </>)}
          {showTop && (<>
          <div style={{ marginTop: part ? 0 : 12, fontWeight: 600, color: a.top10.no_new_buys ? BAD : undefined }}>{a.top10.heading}</div>
          <div style={{ overflowX: "auto" }}>
            <table style={{ borderCollapse: "collapse", fontSize: 12, marginTop: 4 }}>
              <thead>
                <tr>
                  <th style={TH}>#</th><th style={{ ...TH, textAlign: "left" }}>Name</th>
                  <th style={TH} title="the mean of the 3-, 6- and 12-month returns">Score</th>
                  <th style={TH}>3 months</th><th style={TH}>6 months</th><th style={TH}>12 months</th>
                  <th style={TH}>vs 50-day</th><th style={TH}>vs 200-day</th>
                  <th style={{ ...TH, textAlign: "left" }}>Next earnings</th><th style={{ ...TH, textAlign: "left" }}>Desk verdict</th>
                </tr>
              </thead>
              <tbody>
                {[...a.top10.rows, ...(a.top10.fading ?? [])].map((r) => (
                  <tr key={r.symbol} style={{ borderTop: "1px solid var(--border)", opacity: r.fading ? 0.5 : 1 }}>
                    <td style={TD}>{r.rank}</td>
                    <td style={{ ...TD, textAlign: "left", fontWeight: 600 }} title={r.fading ? r.fading_why ?? undefined : undefined}>
                      {r.symbol}{r.fading && <span style={{ fontWeight: 400 }}> · FADING ({r.fading_why})</span>}
                    </td>
                    <td style={TD}>{r.score.toFixed(1)}</td>
                    <td style={TD}>{sgn(r.ret_3m_pct)}</td><td style={TD}>{sgn(r.ret_6m_pct)}</td><td style={TD}>{sgn(r.ret_12m_pct)}</td>
                    <td style={TD}>{sgn(r.vs_50d_pct)}</td><td style={TD}>{sgn(r.vs_200d_pct)}</td>
                    <td style={{ ...TD, textAlign: "left" }}>
                      {r.next_earnings ? `${day(r.next_earnings)}${r.next_earnings_estimated ? " (estimate)" : ""}` : <span style={{ color: DIM }}>{r.earnings_note ?? "not read"}</span>}
                    </td>
                    <td style={{ ...TD, textAlign: "left", whiteSpace: "normal" }} title={r.desk_reason ?? undefined}>
                      {r.desk_verdict
                        ? <><b style={{ color: VERDICT[r.desk_verdict] ?? DIM }}>{r.desk_verdict}</b> <span style={{ color: DIM }}>{r.desk_reason}</span></>
                        : <span style={{ color: DIM }}>{r.desk_note ?? "not read"}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div style={{ fontSize: 11, color: DIM, marginTop: 6, lineHeight: 1.5 }}>
            {a.top10.ranked} names ranked from {a.top10.universe.map((u) => `${u.name} (${u.names})`).join(" and ")}: {a.top10.universe_note}.
            {" "}{a.top10.rule}.{Object.keys(a.top10.left_out).length > 0 && ` Left out: ${Object.entries(a.top10.left_out).map(([k, v]) => `${k} (${v})`).join("; ")}.`}
            {a.top10.fading_rule && ` ${a.top10.fading_rule}.`}{a.top10.desk_note && ` ${a.top10.desk_note}.`} A ranking, not a buy list: {a.label}.
          </div>
          </>)}
        </>
      )}
      {showTop && <div style={{ fontSize: 12, marginTop: 10, color: log && overridesIn(log, thisMonth) > 0 ? WARN : DIM }}>{overrides}</div>}
    </div>
  );
}
