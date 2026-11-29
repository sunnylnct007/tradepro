/**
 * PostEarningsPutsView — the post-earnings cash-secured put screen.
 *
 * Owner's strategy, in his words: "MRVL is a good stock and was trading at 240
 * before quarterly result and now it corrected to 220 so i can safely play a
 * put at 195. this strategy can work normally after every quarterly results".
 *
 * TWO LAYERS, AND THE SEPARATION IS THE POINT. The setup — report date, the
 * drop, SPY vs its 200-SMA, the strike, the size — comes from BARS ONLY. No
 * option data, so a dark chain cannot empty this board the way it emptied the
 * wheel screen on 28 Aug ("Pricing carried from the last priced screen", 30
 * rows). Premium and OI are a separate best-effort layer; when they are
 * missing the row still shows its strike.
 *
 * EVIDENCE, shown inline rather than buried, and so are the limits — a screen
 * that states 89.5% also has to state that this is ONE regime and that the
 * worst trade was -23.4%. Verdict on record: PAPER FORWARD TEST, NOT FUNDED.
 */
import { PutLimitBanner, usePutLimit, weekdayHoursSince } from "./PutLimit";
import { useCallback, useEffect, useState } from "react";
import { api } from "../../api/client";
import { EventChips, MarketEventsStrip, type EventsWindow } from "./EventChips";
import { requestScreenRun, watchJob } from "../../firebase";

const TONE = { ok: "#1D9E75", warn: "#E6A817", bad: "#D85A30", dim: "var(--text-muted)" };

type Row = {
  symbol: string; report_date: string; sessions_since: number;
  report_move_pct: number | null; spot: number; strike: number;
  annual_vol_pct: number | null; size_factor: number; collateral_usd: number;
  strike_indicative?: number; contracts?: number;
  collateral_actual_usd?: number; collateral_target_usd?: number;
  why_not?: string;
  // Best-effort option layer. Every one of these can be absent — the row still
  // renders from bars alone, which is the whole point of the split.
  listed_strike?: number | null; expiry?: string | null; dte_actual?: number | null;
  bid?: number | null; ask?: number | null; mid?: number | null;
  premium_usd?: number | null; yield_pct?: number | null; annual_yield_pct?: number | null;
  breakeven?: number | null; iv_pct?: number | null; delta?: number | null;
  assign_prob_pct?: number | null; pricing_note?: string | null;
  // Known dated events between today and this expiry (OWNER BASICS 3).
  events?: EventsWindow | null;
};
type Market = { ok: boolean | null; reason: string; spy_close?: number;
                spy_sma200?: number; pct_above?: number; as_of?: string };

export function PostEarningsPutsView() {
  const putLimit = usePutLimit();
  const [art, setArt] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [runState, setRunState] = useState<string | null>(null);

  const load = useCallback(() => {
    api.postEarningsPuts()
      .then((r) => { setArt(r.artifact); setErr(null); })
      .catch((e) => setErr(String((e as Error)?.message || e)));
  }, []);
  useEffect(() => { load(); const t = setInterval(load, 120000); return () => clearInterval(t); }, [load]);

  const runNow = useCallback(async () => {
    setRunState("queued…");
    try {
      const id = await requestScreenRun("post_earnings_puts");
      if (!id) { setRunState("unavailable — Firebase not configured"); return; }
      const off = await watchJob(id, (status, d) => {
        setRunState(status === "complete"
          ? `done — ${d.candidates ?? 0} candidate(s)`
          : status === "failed" ? `failed: ${String(d.error ?? "")}` : status);
        if (status === "complete" || status === "failed") { off(); load(); }
      });
    } catch (e) { setRunState(`failed: ${String((e as Error)?.message || e)}`); }
  }, [load]);

  if (err) return <div style={{ padding: 16, color: TONE.bad }}>Screen unavailable: {err}</div>;
  if (!art) return <div style={{ padding: 16, color: "var(--text-dim)" }}>Loading…</div>;
  // PARKED BY CONFIG (settings-kv parked_feeds, Nov 2026 review "cut or park"):
  // no candidates are shown — ONLY SHOW WHAT WE CAN TRUST, and a parked feed
  // is not a current one. The reason and how to revive it are stated.
  if (art.parked) return (
    <div style={{ padding: 16, fontSize: 13.5, lineHeight: 1.5 }}>
      <h2 style={{ margin: "0 0 8px", fontSize: 18 }}>Post-earnings puts — parked</h2>
      <div>Parked since {art.parked_since}: {art.parked_reason}</div>
      <div style={{ color: "var(--text-muted)", marginTop: 6 }}>
        The forward record still accrues (MCP get_candidate_log). To revive: {art.revive}.
      </div>
    </div>
  );

  const m: Market = art.market || { ok: null, reason: "unknown" };
  const cands: Row[] = art.candidates || [];
  const near: Row[] = art.near_misses || [];
  const ev = art.evidence || {};

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14, padding: 16 }}>
      <PutLimitBanner limit={putLimit} />
      <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
        <h2 style={{ margin: 0, fontSize: 18 }}>Post-earnings puts</h2>
        <span style={{ fontSize: 12.5, color: "var(--text-muted)" }}>
          as of {String(art.as_of_utc || "").slice(0, 16)}Z
        </span>
        <button onClick={runNow}
                style={{ marginLeft: "auto", padding: "6px 12px", borderRadius: 6,
                         border: "1px solid var(--border)", background: "var(--surface-2)",
                         color: "var(--text)", cursor: "pointer", fontSize: 13 }}>
          ▶ Run now
        </button>
        {runState && <span style={{ fontSize: 12.5, color: "var(--text-muted)" }}>{runState}</span>}
      </div>

      {/* The market gate, stated as a fact with its numbers — not a badge. */}
      <div style={{ padding: 12, borderRadius: 8, fontSize: 14,
                    border: `1px solid ${m.ok ? TONE.ok : TONE.bad}33`,
                    background: m.ok ? "#1D9E7511" : "#D85A3011" }}>
        <b style={{ color: m.ok ? TONE.ok : TONE.bad }}>
          MARKET GATE {m.ok ? "OPEN" : "CLOSED"}
        </b>{" — "}{m.reason}
        {m.spy_close != null && (
          <span style={{ color: "var(--text-muted)" }}>
            {" "}· SPY {m.spy_close} vs 200-SMA {m.spy_sma200} ({(m.pct_above ?? 0) > 0 ? "+" : ""}
            {m.pct_above}%) as of {m.as_of}
          </span>
        )}
      </div>

      {(() => { const h = weekdayHoursSince(art.as_of_utc); return h == null || h > 20; })() ? (
        <div style={{ fontSize: 13, color: "#d29922" }}>
          Not shown: this screen last published more than 20 trading-day hours ago, so its prices are out of date.
        </div>
      ) : cands.length === 0 ? (
        <div style={{ padding: 16, border: "1px dashed var(--border)", borderRadius: 8,
                      color: "var(--text-dim)", fontSize: 15 }}>
          <b>No candidates right now.</b>{" "}
          {art.evaluated != null && <>Checked <b>{art.evaluated}</b> recent reporters. </>}
          The setup needs a report-day drop of 8% or more, within 5 sessions, while SPY
          is above its 200-day average.
          {near.length > 0 && (
            <div style={{ marginTop: 12 }}>
              <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 6 }}>
                Recent reporters that did not qualify
              </div>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
                <tbody>
                  {near.slice(0, 8).map((r) => (
                    <tr key={r.symbol} style={{ borderTop: "1px solid #141b2b" }}>
                      <td style={{ padding: "5px 8px", fontWeight: 700, fontFamily: "var(--font-mono)" }}>{r.symbol}</td>
                      <td style={{ padding: "5px 8px", color: "var(--text-muted)" }}>{r.report_date}</td>
                      <td style={{ padding: "5px 8px", fontFamily: "var(--font-mono)",
                                   color: (r.report_move_pct ?? 0) < 0 ? TONE.warn : TONE.dim }}>
                        {r.report_move_pct != null ? `${r.report_move_pct.toFixed(1)}%` : "—"}
                      </td>
                      <td style={{ padding: "5px 8px", color: "var(--text-muted)" }}>{r.why_not}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : (
        <div style={{ overflowX: "auto", border: "1px solid var(--border)", borderRadius: 8 }}>
          <MarketEventsStrip windows={cands.map((r) => r.events)} />
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 14 }}>
            <thead>
              <tr style={{ background: "var(--surface-2)", textAlign: "left" }}>
                {["Symbol", "Reported", "Report move", "Spot", "Sell put at", "Expiry", "Its own events", "Premium", "Yield", "Annualised", "Break-even", "IV", "Delta", "Assign", "Size", "Collateral"].map((x) => (
                  <th key={x} style={{ padding: "8px 10px", fontWeight: 600, color: "var(--text-dim)", whiteSpace: "nowrap" }}>{x}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {cands.map((r) => (
                <tr key={r.symbol} style={{ borderTop: "1px solid #141b2b" }}>
                  <td style={{ padding: "8px 10px", fontWeight: 700, fontFamily: "var(--font-mono)" }}>{r.symbol}</td>
                  <td style={{ padding: "8px 10px", color: "var(--text-muted)" }}>
                    {r.report_date}
                    <span style={{ fontSize: 12 }}> ({r.sessions_since} session{r.sessions_since === 1 ? "" : "s"} ago)</span>
                  </td>
                  <td style={{ padding: "8px 10px", fontFamily: "var(--font-mono)", color: TONE.warn }}>
                    {r.report_move_pct?.toFixed(1)}%
                  </td>
                  <td style={{ padding: "8px 10px", fontFamily: "var(--font-mono)" }}>{r.spot.toFixed(2)}</td>
                  <td style={{ padding: "8px 10px", fontFamily: "var(--font-mono)", fontWeight: 700 }}>
                    {(r.strike_indicative ?? r.strike).toFixed(2)}
                  </td>
                  <td style={{ padding: "8px 10px", fontFamily: "var(--font-mono)", whiteSpace: "nowrap" }}>
                    {r.expiry ? (
                      <>
                        {`${r.expiry.slice(0, 4)}-${r.expiry.slice(4, 6)}-${r.expiry.slice(6, 8)}`}
                        <span style={{ fontSize: 12, color: "var(--text-muted)" }}> ({r.dte_actual}d)</span>
                      </>
                    ) : <span style={{ color: TONE.dim }}>—</span>}
                  </td>
                  <td style={{ padding: "8px 10px" }}><EventChips w={r.events} compact only="own" /></td>
                  <td style={{ padding: "8px 10px", fontFamily: "var(--font-mono)", fontWeight: 700 }}>
                    {r.premium_usd != null ? (
                      <>
                        ${r.premium_usd.toLocaleString()}
                        {r.bid != null && r.ask != null && (
                          <span style={{ fontSize: 12, color: "var(--text-muted)", fontWeight: 400 }}>
                            {` ${r.bid.toFixed(2)}/${r.ask.toFixed(2)}`}
                          </span>
                        )}
                      </>
                    ) : <span style={{ color: TONE.dim }}>—</span>}
                  </td>
                  <td style={{ padding: "8px 10px", fontFamily: "var(--font-mono)" }}>
                    {r.yield_pct != null ? `${r.yield_pct.toFixed(2)}%` : <span style={{ color: TONE.dim }}>—</span>}
                  </td>
                  <td style={{ padding: "8px 10px", fontFamily: "var(--font-mono)", color: r.annual_yield_pct != null ? TONE.ok : undefined }}>
                    {r.annual_yield_pct != null ? `${r.annual_yield_pct.toFixed(1)}%` : <span style={{ color: TONE.dim }}>—</span>}
                  </td>
                  <td style={{ padding: "8px 10px", fontFamily: "var(--font-mono)" }}>
                    {r.breakeven != null ? r.breakeven.toFixed(2) : <span style={{ color: TONE.dim }}>—</span>}
                  </td>
                  <td style={{ padding: "8px 10px", fontFamily: "var(--font-mono)" }}>
                    {r.iv_pct != null ? `${r.iv_pct.toFixed(1)}%` : <span style={{ color: TONE.dim }}>—</span>}
                  </td>
                  <td style={{ padding: "8px 10px", fontFamily: "var(--font-mono)" }}>
                    {r.delta != null ? r.delta.toFixed(2) : <span style={{ color: TONE.dim }}>—</span>}
                  </td>
                  <td style={{ padding: "8px 10px", fontFamily: "var(--font-mono)" }}>
                    {r.assign_prob_pct != null ? `${r.assign_prob_pct.toFixed(0)}%` : <span style={{ color: TONE.dim }}>—</span>}
                  </td>
                  <td style={{ padding: "8px 10px", fontFamily: "var(--font-mono)" }}>{r.contracts ?? 1}</td>
                  <td style={{ padding: "8px 10px", fontFamily: "var(--font-mono)" }}>
                    ${(r.collateral_actual_usd ?? r.collateral_usd).toLocaleString()}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div style={{ fontSize: 12.5, color: "var(--text-muted)", lineHeight: 1.6 }}>
        Strike and size come from <b>bars only</b> — no option data — so a dark chain
        cannot hide a setup. Premium, yield, IV, delta and break-even are a separate
        best-effort layer read live from IBKR: when they are dark the row still stands
        on its bars-derived strike, and shows <b>—</b> rather than a guess. Size is scaled by each name's volatility, which is why a
        high-vol name shows fewer contracts than a low-vol one. Options trade
        in WHOLE contracts, so the collateral shown is what you would actually
        commit at the listed strike. It is shown for information — nothing here
        is blocked or demoted on capital.
      </div>

      {/* Evidence AND limits together. A screen that quotes 89.5% has to quote
          the regime caveat in the same breath. */}
      <div style={{ padding: 12, border: "1px solid var(--border)", borderRadius: 8, fontSize: 13 }}>
        <b>Evidence</b> — {ev.v2_trades ?? 229} trades, {ev.v2_win_pct ?? 89.5}% win,{" "}
        {ev.v2_mean_pct ?? 1.29}% mean per trade, worst {ev.v2_worst_pct ?? -23.4}%.
        Selling the same puts <i>without</i> the earnings trigger returned{" "}
        {ev.null_mean_pct ?? -0.15}% — the edge is in the trigger, not in being long.
        <div style={{ marginTop: 8, color: TONE.warn }}>
          <b>Limits.</b> Earnings history starts ~Oct 2020, so this is tested across{" "}
          <b>one market regime only</b> and says nothing about a sustained bear market.
          The "2022 was not a losing year" check passed on just <b>nine</b> events.
          Worst single trade after filtering and sizing: <b>−23.4%</b>.
        </div>
        <div style={{ marginTop: 8, fontWeight: 700, color: TONE.bad }}>
          {ev.verdict ?? "PAPER FORWARD TEST at small size — NOT FUNDED"}
        </div>
      </div>
    </div>
  );
}
