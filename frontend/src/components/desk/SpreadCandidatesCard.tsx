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

type Cand = {
  symbol: string; expiry: string; dte: number; short_strike: number; long_strike: number; width: number;
  spot: number; short_distance_pct: number; credit_mid: number; credit_natural: number;
  credit_share_of_width: number; breakeven_share_of_width: number; required_share_of_width: number;
  margin_over_breakeven: number; p_short_finished_itm: number; p_full_loss: number; n_independent: number;
  max_loss_usd: number; max_loss_gbp: number; quote_source: string; capture_date: string;
  passing_spreads: number; warnings: string[]; history_from?: string;
  events?: { names?: string | null } | null;
  alternatives?: Array<{ expiry: string; short_strike: number; long_strike: number; credit_mid: number;
    credit_share_of_width: number; margin_over_breakeven: number; max_loss_gbp: number }>;
};
type Art = {
  as_of_utc: string; last_settled_session: string | null; chain_capture_dates: string[];
  rule: { expectancy_multiple: number; min_credit_share: number; min_credit_usd: number; max_loss_gbp: number };
  coverage: { names: number; candidates: number; not_shown: Record<string, number> };
  candidates: Cand[]; not_shown: Array<{ symbol: string; kind: string; not_shown: string }>;
  placed_orders: number;
};

const WARN = "#d29922", OK = "#3fb950";
const QUIET_MAX = 2;          // rows with more warnings than this start folded away
const KIND: Record<string, string> = {
  none_pass: "no spread passes the price rule", no_chain: "no option chain captured",
  stale_chain: "chain older than the last session", no_quotes: "no put quoted both sides",
  quotes_too_wide: "quotes too wide to trust", no_expiry: "no expiry 14–60 days out",
  no_history: "under a year of bars", error: "error",
};
const pct = (v: number, d = 0) => `${(v * 100).toFixed(d)}%`;
const day = (iso: string) => new Date(`${iso}T12:00:00Z`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });

export function SpreadCandidatesCard() {
  const [a, setA] = useState<Art | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const [showOut, setShowOut] = useState(false);
  useEffect(() => {
    const load = () => api.todaySetupsArtifact("spread_candidates")
      .then((r) => { setA(r.artifact as Art); setErr(null); })
      .catch(() => setErr("not published yet — it publishes each night after the option-chain capture"));
    void load();
    const t = setInterval(load, 300_000);
    return () => clearInterval(t);
  }, []);

  const frame = { border: "1px solid var(--border)", borderRadius: 8, padding: "12px 14px", marginBottom: 16 };
  const title = <b style={{ fontSize: 15 }}>Put spread candidates — your price rule, every captured chain (no orders)</b>;
  if (!a) return <div style={frame}>{title}<div style={{ fontSize: 12.5, color: "var(--text-dim)", marginTop: 4 }}>{err ?? "Loading…"}</div></div>;

  const cap = a.chain_capture_dates.length ? a.chain_capture_dates[a.chain_capture_dates.length - 1] : null;
  const ageDays = cap ? Math.floor((Date.now() - new Date(`${cap}T21:00:00Z`).getTime()) / 86_400_000) : null;
  const stale = ageDays == null || ageDays > 3;
  const quiet = a.candidates.filter((c) => c.warnings.length <= QUIET_MAX);
  const rows = all ? a.candidates : quiet;
  const th = { textAlign: "left" as const, fontWeight: 600, padding: "4px 8px", color: "var(--text-dim)", fontSize: 11.5, whiteSpace: "nowrap" as const };
  const td = { padding: "5px 8px", fontSize: 12.5, fontVariantNumeric: "tabular-nums" as const, verticalAlign: "top" as const };

  return (
    <div style={frame}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 12, flexWrap: "wrap", alignItems: "baseline" }}>
        {title}
        <span style={{ fontSize: 11.5, color: stale ? WARN : "var(--text-muted)" }}>
          {cap ? `quotes from the ${day(cap)} close` : "no chain captured"}{stale ? " — STALE" : ""}
        </span>
      </div>
      <div style={{ fontSize: 12, color: "var(--text-dim)", marginTop: 4, lineHeight: 1.55 }}>
        The best spread per name whose credit is at least {a.rule.expectancy_multiple}× what that distance has cost
        on that stock (full history and each half), at least {pct(a.rule.min_credit_share)} of width and ${a.rule.min_credit_usd.toFixed(2)},
        with max loss within £{a.rule.max_loss_gbp.toLocaleString()}. {a.coverage.candidates} of {a.coverage.names} names pass.
        Warnings do not block — they are yours to judge. Stored quotes, not live: confirm a row in the session before placing.
      </div>

      {rows.length === 0 ? (
        <div style={{ fontSize: 12.5, marginTop: 10, color: "var(--text-dim)" }}>
          No name passes with {QUIET_MAX} warnings or fewer.
        </div>
      ) : (
        <div style={{ overflowX: "auto", marginTop: 8 }}>
          <table style={{ borderCollapse: "collapse", width: "100%" }}>
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border)" }}>
                <th style={th}>Name</th><th style={th}>Spread</th><th style={th}>Below price</th>
                <th style={th}>Credit (mid / bid-ask)</th><th style={th}>Of width</th>
                <th style={th}>Break-even</th><th style={th}>Margin</th><th style={th}>Max loss</th>
                <th style={th}>Quotes</th><th style={th}>Warnings</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((c) => (
                <Fragment key={c.symbol}>
                  <tr style={{ borderBottom: "1px solid var(--border)", cursor: "pointer" }}
                      onClick={() => setOpen(open === c.symbol ? null : c.symbol)}>
                    <td style={{ ...td, fontWeight: 700 }}>{c.symbol}</td>
                    <td style={td}>{c.short_strike}/{c.long_strike}P · {day(c.expiry)} ({c.dte}d)</td>
                    <td style={td}>{c.short_distance_pct}% <span style={{ color: "var(--text-muted)" }}>of {c.spot}</span></td>
                    <td style={td}>${c.credit_mid.toFixed(2)} / ${c.credit_natural.toFixed(2)}</td>
                    <td style={td}>{pct(c.credit_share_of_width)}</td>
                    <td style={td}>{pct(c.breakeven_share_of_width, 1)}</td>
                    <td style={{ ...td, fontWeight: 700 }}>{c.margin_over_breakeven}×</td>
                    <td style={td}>£{c.max_loss_gbp.toLocaleString()}</td>
                    <td style={{ ...td, color: c.quote_source === "IBKR" ? "inherit" : WARN }}>{c.quote_source}</td>
                    <td style={{ ...td, color: c.warnings.length ? WARN : OK }}>
                      {c.warnings.length === 0 ? "none" : `${c.warnings.length} ${open === c.symbol ? "▾" : "▸"}`}
                    </td>
                  </tr>
                  {open === c.symbol && (
                    <tr style={{ borderBottom: "1px solid var(--border)" }}>
                      <td colSpan={10} style={{ padding: "6px 10px 10px 24px", fontSize: 12, lineHeight: 1.6 }}>
                        {c.warnings.map((w) => <div key={w} style={{ color: WARN }}>⚠ {w}</div>)}
                        <div style={{ color: "var(--text-dim)" }}>
                          History{c.history_from ? ` since ${c.history_from}` : ""}: the short strike finished in the money {pct(c.p_short_finished_itm, 1)} of
                          the time and the spread lost its full width {pct(c.p_full_loss, 1)} (about {c.n_independent} independent periods).
                          The rule needs a credit of {pct(c.required_share_of_width, 1)} of width; this pays {pct(c.credit_share_of_width, 1)}.
                        </div>
                        {c.events?.names && <div style={{ color: "var(--text-dim)" }}>Events before expiry: {c.events.names}.</div>}
                        {(c.alternatives?.length ?? 0) > 0 && (
                          <div style={{ color: "var(--text-dim)" }}>
                            Also passing ({c.passing_spreads} in all):{" "}
                            {c.alternatives!.map((x) => `${x.short_strike}/${x.long_strike} ${day(x.expiry)} $${x.credit_mid.toFixed(2)} (${x.margin_over_breakeven}×)`).join(" · ")}
                          </div>
                        )}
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
        {a.candidates.length > quiet.length && (
          <button type="button" onClick={() => setAll(!all)} style={{ background: "none", border: "none", color: "var(--accent, #58a6ff)", cursor: "pointer", padding: 0, fontSize: 12 }}>
            {all ? `Show only the ${quiet.length} with ${QUIET_MAX} warnings or fewer` : `Show the other ${a.candidates.length - quiet.length} that pass with more warnings`}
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
