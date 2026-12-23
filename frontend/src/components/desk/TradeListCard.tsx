/**
 * The one trade list for credit spreads (TRADE_LIST_V2; owner, 23 Dec 2026:
 * "TradePro is not doing its job if we don't have it in one place").
 *
 * Source: today-setups/trade_list, built after the nightly spread list and
 * after each live spread run. Every name has a put row and a call row with ONE
 * result and ONE reason from four checks (data, earnings, the price rule,
 * similar movers). Chart readings, the desk verdict and news are shown in the
 * row's tooltip for information: they never change a result or the order.
 * No orders. A READY row is only as good as its quote: once the list is over
 * 3 hours old it is shown as CHECK here.
 */
import { useEffect, useState } from "react";

import { api } from "../../api/client";

type Row = {
  symbol: string; side: "P" | "C"; result: "READY" | "CLOSE" | "CHECK" | "NO"; reason: string; list?: string;
  price_now?: number | null; short_strike?: number | null; long_strike?: number | null;
  expiry?: string | null; credit_now?: number | null; min_credit?: number | null; max_loss_gbp?: number | null;
  take_profit?: number | null; earnings_date?: string | null;
  sector?: string | null; quote_time?: string | null; quote_source?: string | null;
  similar_movers?: { avg_loss: number | null; rows: number; months: number } | null;
  info?: Record<string, string | number | null> | null;
};
type Art = {
  label: string; note?: string; frozen?: string; as_of_utc: string; mode: "live" | "nightly"; headline: string;
  sources?: Record<string, string>; rows: Row[]; record?: Record<string, { stored: number; graded: number; wins: number }>;
};

const COL: Record<Row["result"], string> = { READY: "#3fb950", CLOSE: "#d29922", CHECK: "#58a6ff", NO: "var(--text-dim)" };
const num = (v?: number | null, d = 2) => (v === null || v === undefined ? "–" : v.toFixed(d));
const day = (iso?: string | null) => (iso ? new Date(`${iso.slice(0, 10)}T12:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short" }) : "–");

/** When the list is next built: the live spread runs at 10:00 and 13:00 New York and the nightly
 *  build at about 20:20 New York, on weekdays. Market holidays and half-days are not known here. */
const SLOTS: Array<[number, number, string]> = [[10, 0, "live run"], [13, 0, "live run"], [20, 20, "nightly build"]];
export function nextDue(now: Date): { at: Date; what: string } {
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
    .formatToParts(now).map((x) => [x.type, x.value]));
  const dow = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].indexOf(p.weekday);
  const mins = Number(p.hour) * 60 + Number(p.minute);
  for (let d = 0; d < 8; d++) {
    const wd = (dow + d) % 7;
    if (wd === 0 || wd === 6) continue;
    for (const [h, m, what] of SLOTS) {
      const delta = d * 1440 + h * 60 + m - mins;
      if (delta > 0) return { at: new Date(now.getTime() + delta * 60_000), what };
    }
  }
  return { at: now, what: "run" };
}
const dueText = (now: Date) => {
  const n = nextDue(now);
  return `The next one is due ${n.at.toLocaleString("en-GB", { weekday: "short", hour: "2-digit", minute: "2-digit" })} your time (${n.what}), a few minutes after it starts, if the US market is open that day.`;
};

export function TradeListCard() {
  const [a, setA] = useState<Art | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [showNo, setShowNo] = useState(false);
  useEffect(() => {
    const load = () => api.todaySetupsArtifact("trade_list")
      .then((r) => { setA(r.artifact as Art); setErr(null); })
      .catch(() => setErr(`Not published yet. ${dueText(new Date())}`));
    void load();
    const t = setInterval(load, 300_000);
    return () => clearInterval(t);
  }, []);

  const frame = { border: "1px solid var(--border)", borderRadius: 8, padding: "12px 14px", marginBottom: 16 };
  const title = <b style={{ fontSize: 15 }}>Trade list: credit spreads, every name, one result (no orders)</b>;
  if (!a) return <div style={frame}>{title}<div style={{ fontSize: 12.5, color: "var(--text-dim)", marginTop: 4 }}>{err ?? "Loading…"}</div></div>;

  const hours = (Date.now() - new Date(a.as_of_utc).getTime()) / 3_600_000;
  const fresh = a.mode === "live" && hours <= 3;
  const rows = a.rows.map((r) => (r.result === "READY" && !fresh
    ? { ...r, result: "CHECK" as const, reason: `was READY at ${a.as_of_utc.slice(11, 16)} UTC; that quote is no longer current` } : r));
  const shown = rows.filter((r) => showNo || r.result !== "NO");
  const noCount = rows.filter((r) => r.result === "NO").length;
  const down = Object.entries(a.sources ?? {}).filter(([, v]) => v.startsWith("DOWN"));
  const th = { textAlign: "left" as const, padding: "3px 8px 3px 0", color: "var(--text-dim)", fontWeight: 500 };
  const td = { padding: "3px 8px 3px 0", verticalAlign: "top" as const };

  return (
    <div style={frame}>
      {title}
      <div style={{ fontSize: 12.5, marginTop: 4 }}>
        <strong>{a.label}</strong> {a.frozen} {a.note}
      </div>
      <div style={{ fontSize: 12.5, marginTop: 4, color: fresh ? "var(--text)" : "#d29922" }}>
        {fresh ? `Live: built ${a.as_of_utc.slice(11, 16)} UTC from quotes read in this session.`
          : `Not live (built ${a.as_of_utc.slice(0, 16).replace("T", " ")} UTC, ${a.mode}): nothing is READY.`} {a.headline}.
      </div>
      {down.length > 0 && (
        <div style={{ fontSize: 12.5, marginTop: 4, color: "#f85149" }}>Source down: {down.map(([k, v]) => `${k} (${v})`).join("; ")}.</div>
      )}
      <div style={{ overflowX: "auto", marginTop: 8 }}>
        <table style={{ borderCollapse: "collapse", fontSize: 12.5, width: "100%" }}>
          <thead>
            <tr>
              <th style={th}>Name</th><th style={th}>Side</th><th style={th}>Result</th><th style={th}>Reason</th>
              <th style={th}>Price</th><th style={th}>Strikes</th><th style={th}>Expiry</th>
              <th style={th}>Credit / min</th><th style={th} title="Average share of the width lost by stocks that were moving about as much">Similar movers</th><th style={th}>Max loss</th><th style={th}>Take profit</th><th style={th}>Earnings</th><th style={th}>Quote</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((r) => (
              <tr key={`${r.symbol}${r.side}`} style={{ borderTop: "1px solid var(--border)" }}
                title={["For information only (never changes the result or the order):",
                  ...Object.entries(r.info ?? {}).filter(([, v]) => v !== null && v !== "").map(([k, v]) => `${k.replace(/_/g, " ")}: ${v}`),
                  r.sector ? `sector fund: ${r.sector}` : "", r.list ? `from: ${r.list}` : ""].filter(Boolean).join("\n")}>
                <td style={td}><b>{r.symbol}</b></td>
                <td style={td}>{r.side === "P" ? "put" : "call"}</td>
                <td style={{ ...td, color: COL[r.result], fontWeight: 600 }}>{r.result}</td>
                <td style={{ ...td, maxWidth: 420 }}>{r.reason}</td>
                <td style={td}>{num(r.price_now)}</td>
                <td style={td}>{r.short_strike != null ? `${r.short_strike}/${r.long_strike}` : "–"}</td>
                <td style={td}>{day(r.expiry)}</td>
                <td style={td}>{r.credit_now != null ? `${num(r.credit_now)} / ${num(r.min_credit)}` : "–"}</td>
                <td style={td}>{r.similar_movers?.avg_loss != null ? `${(r.similar_movers.avg_loss * 100).toFixed(1)}% (${r.similar_movers.rows})` : "–"}</td>
                <td style={td}>{r.max_loss_gbp != null ? `£${Math.round(r.max_loss_gbp).toLocaleString("en-GB")}` : "–"}</td>
                <td style={td}>{num(r.take_profit)}</td>
                <td style={td}>{day(r.earnings_date)}</td>
                <td style={td}>{r.quote_time ? `${r.quote_time.slice(11, 16)} UTC ${r.quote_source ?? ""}` : r.quote_source ? `${r.quote_source}, stored` : "–"}</td>
              </tr>
            ))}
            {shown.length === 0 && <tr><td style={td} colSpan={13}>No READY, CLOSE or CHECK row. {noCount} rows are NO.</td></tr>}
          </tbody>
        </table>
      </div>
      <button type="button" onClick={() => setShowNo(!showNo)}
        style={{ marginTop: 8, fontSize: 12, background: "none", border: "1px solid var(--border)", borderRadius: 6, padding: "3px 8px", color: "var(--text)", cursor: "pointer" }}>
        {showNo ? "Hide" : "Show"} the {noCount} NO rows
      </button>
    </div>
  );
}
