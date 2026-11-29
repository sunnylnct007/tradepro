/**
 * "Is this a trade, and which kind?" at first glance (review item 19,
 * 28 Nov 2026). One line under the chart's context header: the best fit (or
 * "No trade"), the other setups' scores, every BLOCKED setup with its reason.
 * The detail sits behind a disclosure: each setup's conditions with the
 * number and a tick / cross / "no data", the evidence behind the setup, and
 * the trade maths for the best fit.
 *
 * The scoring lives in ONE place — strategies/tradepro_strategies/trade_fit.py
 * — published by the live-risk lane as today-setups/trade-fit and served to
 * agents by the MCP tool `trade_fit`. This panel only renders it; it never
 * rescores. Display and ranking only: nothing here places an order.
 */
import { useEffect, useState } from "react";

import { api } from "../../api/client";

const TONE = { ok: "#3fb950", bad: "#f85149", warn: "#d29922", muted: "var(--text-muted)", dim: "var(--text-dim)" };

let cache: Promise<{ asOfUtc: string; artifact: any } | null> | null = null;
let cachedAt = 0;
function loadFit() {
  // one fetch shared by every chart on the page; refreshed every 10 minutes
  if (!cache || Date.now() - cachedAt > 600_000) {
    cachedAt = Date.now();
    cache = api.todaySetupsArtifact("trade-fit").catch(() => null);
  }
  return cache;
}

function hoursAgo(iso?: string | null): string {
  if (!iso) return "";
  const h = (Date.now() - Date.parse(iso)) / 3_600_000;
  return h < 1 ? `${Math.max(1, Math.round(h * 60))}m ago` : h < 48 ? `${Math.round(h)}h ago` : `${Math.round(h / 24)}d ago`;
}

export function TradeFitPanel({ symbol }: { symbol: string }) {
  const [state, setState] = useState<{ row: any; asOf: string | null; why?: string } | null>(null);
  useEffect(() => {
    let live = true;
    const sym = symbol.toUpperCase();
    loadFit().then((d) => {
      if (!live) return;
      const art = d?.artifact;
      if (!art) { setState({ row: null, asOf: null, why: "trade fit not published yet" }); return; }
      const row = art.symbols?.[sym];
      const why = row ? undefined
        : (art.skipped_over_budget ?? []).includes(sym) ? "not scored — over the time budget on the last run"
        : (art.not_harvested ?? []).includes(sym) ? "not scored — not in the daily harvest, so its bars are not current"
        : "not scored — outside the scored list (held, want-to-own, sector-mapped universe, income scan)";
      setState({ row, asOf: art.as_of_utc ?? d?.asOfUtc ?? null, why });
    });
    return () => { live = false; };
  }, [symbol]);

  if (!state) return null;
  const { row, asOf, why } = state;
  if (!row || row.error) {
    return (
      <div style={{ fontSize: 11, color: TONE.muted, margin: "2px 0 6px" }}>
        Trade fit: {row?.error ? `not scored — ${row.error}` : why}{asOf ? ` · as of ${hoursAgo(asOf)}` : ""}
      </div>
    );
  }
  const best = row.best_fit ? row.setups.find((s: any) => s.setup === row.best_fit) : null;
  const m = row.maths;
  return (
    <div style={{ margin: "2px 0 6px", fontSize: 11.5 }}>
      <div style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }} title={row.banner}>
        {/* UNDECIDED ≠ No trade: an unchecked condition is not a fail (29 Nov 2026, PANW). */}
        <b style={{ color: best ? TONE.ok : row.undecided ? TONE.warn : TONE.muted }}>
          {best ? `Best fit: ${best.label} ${best.score}/100` : row.banner.split(" · ")[0]}
        </b>
        <span style={{ color: TONE.dim }}> · {row.banner.split(" · ").slice(1).join(" · ")}</span>
      </div>
      <details>
        <summary style={{ cursor: "pointer", fontSize: 10.5, color: TONE.muted }}>
          why — every condition with its number · as of {hoursAgo(asOf)} (daily bars {row.as_of})
          {row.history && (
            <span style={{ color: row.history.short ? TONE.warn : TONE.muted }}>
              {" "}· history {row.history.sessions} sessions from {row.history.bars_from}{row.history.short ? " — under a year, reads are thin" : ""}
            </span>
          )}
        </summary>
        {row.vol && (
          // IMPLIED vs REALISED for this name (29 Nov 2026): premium is rich
          // when the options price more movement than the stock has shown.
          <div style={{ fontSize: 10.5, marginTop: 2,
                        color: !row.vol.current ? TONE.warn : TONE.dim }}>
            options: {row.vol.detail}
            {row.vol.current && row.vol.iv_hv != null && (
              <b style={{ color: row.vol.iv_hv > 1 ? TONE.ok : TONE.warn }}>
                {" "}— {row.vol.iv_hv > 1 ? "premium rich vs recent moves" : "premium cheap vs recent moves"}
              </b>
            )}
          </div>
        )}
        {row.post_earnings?.gap_pct != null && (
          <div style={{ fontSize: 10.5, color: TONE.dim, marginTop: 2 }}>
            last print {row.post_earnings.date}: gap {row.post_earnings.gap_pct > 0 ? "+" : ""}{row.post_earnings.gap_pct}% ({row.post_earnings.sessions_since} sessions ago)
          </div>
        )}
        {m && (
          <div style={{ margin: "4px 0", fontFamily: "var(--font-mono)", fontSize: 11 }}>
            {m.kind === "stock"
              ? m.stop_close != null
                ? `entry ${m.entry} · stop (close) ${m.stop_close} · target ${m.target} · R:R ${m.reward_risk} · ${m.shares} sh · max loss $${m.max_loss_usd} · reward £${m.reward_gbp} ${m.clears_min_target ? "clears" : "BELOW"} the £1k minimum`
                : m.note
              : `${m.ticket ?? ""}${m.credit != null ? ` · credit ${m.credit}` : ""} · ${m.note ?? ""}`}
            {m.expected_move_1m != null && <span style={{ color: TONE.dim }}> · 1-month move ±{m.expected_move_1m} ({m.expected_move_basis})</span>}
            {m.expected_move_1m_implied != null && <span style={{ color: TONE.dim }}> · priced by options ±{m.expected_move_1m_implied} ({m.expected_move_implied_basis})</span>}
          </div>
        )}
        <table style={{ width: "100%", borderCollapse: "collapse", marginTop: 4 }}>
          <tbody>
            {row.setups.map((s: any) => (
              <tr key={s.setup} style={{ borderTop: "1px solid var(--border)", verticalAlign: "top" }}>
                <td style={{ padding: "3px 4px", whiteSpace: "nowrap" }}>
                  <b style={{ color: s.blocked ? TONE.bad : s.setup === row.best_fit ? TONE.ok : undefined }}>{s.label}</b>
                  <div style={{ fontSize: 10.5, color: TONE.dim }}>
                    {s.blocked ? `BLOCKED — ${s.blocked}` : `${s.score}/100`}
                  </div>
                  <div style={{ fontSize: 10, color: s.evidence?.status === "failed" ? TONE.warn : TONE.muted }}
                       title={s.evidence?.source}>
                    {s.evidence?.status === "failed" ? "no tested edge" : s.evidence?.status}
                  </div>
                </td>
                <td style={{ padding: "3px 4px", fontSize: 11 }}>
                  {s.conditions.map((c: any, i: number) => (
                    <div key={i}>
                      <span style={{ color: c.ok === true ? TONE.ok : c.ok === false ? TONE.bad : TONE.muted }}>
                        {c.ok === true ? "✓" : c.ok === false ? "✗" : "?"}
                      </span>{" "}
                      {c.label} <span style={{ color: TONE.dim }}>— {c.detail}</span>
                    </div>
                  ))}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <div style={{ fontSize: 10, color: TONE.muted, marginTop: 4 }}>
          Scores are display and ranking only; "?" (no data) counts as not met in the score — but when checking it could lift a setup to the best fit, the verdict reads "Undecided" with what to check, never "No trade". A setup whose study failed cannot be the best fit.
        </div>
      </details>
    </div>
  );
}
