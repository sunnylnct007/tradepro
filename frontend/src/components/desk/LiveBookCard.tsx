/**
 * LiveBookCard — your REAL account: what you are carrying, and what to close.
 *
 * Owner, 7 Nov 2026: "for live account we wree in deep trouble and tradepro
 * didnt asissted at all". That was true, and not because TradePro could not
 * work it out. On 1 Nov the same rules this card renders flagged MRVL Nov20
 * 230P and CRWV Nov20 70P as CLOSE on assignment grounds, nineteen days out.
 * The analysis existed in a CONVERSATION and never on a screen, so when the
 * week turned there was nothing to open.
 *
 * The week it missed: SNDK -£47,000, MU -£20,260, STX -£13,413 — memory and
 * storage, one theme.
 *
 * READ-ONLY. The source is the IBKR Flex Web Service, a report pulled with its
 * own token that cannot place, modify or cancel anything.
 *
 * AND IT DOES NOT ADVISE. "CLOSE" means this position crossed a line the owner
 * set, and the line is printed next to it. Every verdict shows the number that
 * fired it, so the argument can be with a THRESHOLD rather than with a verdict
 * that appeared from nowhere.
 */
import { useEffect, useState } from "react";

import { api } from "../../api/client";
import { EventChips, MarketEventsStrip } from "./EventChips";

const TONE = {
  act: "#f85149", watch: "#d29922", ok: "#3fb950",
  dim: "var(--text-dim)", muted: "var(--text-muted)",
};

const ACTION: Record<string, { tone: string; label: string }> = {
  CLOSE:   { tone: TONE.act,   label: "CLOSE" },
  WATCH:   { tone: TONE.watch, label: "watch" },
  UNKNOWN: { tone: TONE.watch, label: "?" },
  HOLD:    { tone: TONE.dim,   label: "hold" },
};

function usd(n: number | null | undefined, d = 0): string {
  if (n == null || Number.isNaN(n)) return "—";
  return `${n < 0 ? "−" : ""}$${Math.abs(n).toLocaleString(undefined, {
    minimumFractionDigits: d, maximumFractionDigits: d })}`;
}

function hoursSince(iso?: string | null): number | null {
  if (!iso) return null;
  const t = Date.parse(iso);
  return Number.isFinite(t) ? (Date.now() - t) / 3.6e6 : null;
}

export function LiveBookCard() {
  const [art, setArt] = useState<any>(null);
  const [asOf, setAsOf] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  // THE WHOLE BOOK, BY DEFAULT. Owner, 10 Nov 2026: "i do not see all options
  // ... for live like STX" — STX 500P was rated HOLD and sat folded behind a
  // "7 positions running — show all" line with six others. A live-book screen
  // that hides seven of eighteen contracts is not the book. CLOSE/WATCH still
  // sort first; HOLD rows can be folded by hand, never by default.
  const [showAll, setShowAll] = useState(true);
  // WHY it is stale, from the desk check (which reads the run's own log on
  // the Mac). Owner, 18 Nov 2026: the card sat two sessions old after the
  // 17 Nov run failed, and "i dont understand why we do not have diagnostics".
  const [why, setWhy] = useState<{ detail: string; fix?: string } | null>(null);

  useEffect(() => {
    let live = true;
    const load = () =>
      api.todaySetupsArtifact("live-book-risk")
        .then((d) => { if (live) { setArt(d.artifact); setAsOf(d.asOfUtc); setErr(null); } })
        .catch((e) => { if (live) setErr(e instanceof Error ? e.message : "unavailable"); });
    const loadWhy = () =>
      fetch("/api/desk-check/latest").then((r) => r.json())
        .then((j) => {
          const c = (j?.artifact?.checks ?? []).find((x: any) => x.lane === "Board · Live book (real account)");
          if (live) setWhy(c && c.status !== "OK" ? { detail: c.detail, fix: c.fix } : null);
        })
        .catch(() => { if (live) setWhy(null); });
    load(); loadWhy();
    const t = setInterval(() => { load(); loadWhy(); }, 300_000);
    return () => { live = false; clearInterval(t); };
  }, []);

  const rows: any[] = art?.positions ?? [];
  const byContract = new Map<string, any>(rows.map((r) => [r.contract, r]));
  // The put book IS the list of short puts when it is there; the older
  // per-put list below is drawn only as a fallback if the put book failed.
  const putBookShown = !!(art?.put_book && !art.put_book.error);
  const counts = art?.counts ?? {};
  const age = hoursSince(asOf ?? art?.as_of_utc);

  // ACT ROWS ALWAYS SHOW. The tail is collapsed because 16 of 22 were HOLD
  // the first time this ran, and a card that opens with sixteen fine
  // positions buries the two that expire inside a fortnight.
  const acting = rows.filter((r) => r.action === "CLOSE" || r.action === "WATCH"
                                  || r.action === "UNKNOWN");
  const resting = rows.filter((r) => r.action === "HOLD");
  const shown = showAll ? [...acting, ...resting] : acting;


  return (
    <div style={{
      border: `1px solid ${counts.close ? TONE.act : "var(--border)"}`,
      borderRadius: 10, padding: "12px 14px", background: "var(--surface)",
      marginBottom: 14,
    }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: 10, flexWrap: "wrap" }}>
        <h2 style={{ margin: 0, fontSize: 16 }}>Live book — what you are carrying</h2>
        <span style={{ fontSize: 11, color: TONE.muted }}>
          real account · read-only
        </span>
        {/* STALENESS IS A FACT ABOUT THE ADVICE. A close verdict computed
            yesterday on a position expiring this week is not the same claim
            as one computed an hour ago, and the reader must not have to
            guess which they are looking at. */}
        {age != null && (
          <span style={{ fontSize: 11, color: age > 24 ? TONE.watch : TONE.muted }}>
            {/* The source is IBKR's Flex statement, which is END-OF-DAY: the
                newest one on any afternoon is yesterday's close, and today's
                is published by IBKR overnight and picked up at 07:20 UTC.
                "report of yesterday · read just now" read as stale when it was
                the freshest statement there is (owner, 25 Nov 2026). Say what
                it is. */}
            {art.report_date ? `positions at IBKR's close of ${art.report_date} (end-of-day statement; today's arrives overnight) · ` : ""}
            {age < 1 ? "refreshed just now" : `refreshed ${Math.round(age)}h ago`}
            {age > 24 ? " — STALE" : ""}
          </span>
        )}
        <span style={{ marginLeft: "auto", fontSize: 12 }}>
          {art?.put_book?.counts && !art.put_book.error ? (
            <span style={{ color: (art.put_book.counts.CLOSE ?? 0) ? TONE.act : TONE.muted }}>
              {Object.entries(art.put_book.counts).map(([k, v]) => `${v} ${k}`).join(" · ")}
              <span style={{ color: TONE.muted }}> (your put policy)</span>
            </span>
          ) : counts.close ? (
            <b style={{ color: TONE.act }}>{counts.close} to close</b>
          ) : (
            <span style={{ color: TONE.ok }}>nothing needs action</span>
          )}
          {!(art?.put_book?.counts && !art.put_book.error) && (
          <span style={{ color: TONE.muted }}>
            {" "}· {counts.watch ?? 0} watch · {counts.hold ?? 0} hold
            {counts.unknown ? ` · ${counts.unknown} unassessed` : ""}
          </span>)}
        </span>
      </div>

      {/* TRADES SINCE THE STATEMENT ARE NOT HERE (owner, 2 Dec 2026): a
          stock stopped out in the afternoon still showed as held, because the
          card is IBKR's close-of-day statement for the previous session.
          Said at the top, every day the statement is not today's. */}
      {art?.report_date && art.report_date < new Date().toISOString().slice(0, 10) && (
        <div style={{ marginTop: 6, fontSize: 12, color: TONE.watch }}>
          Positions as at IBKR's close on <b>{new Date(`${art.report_date}T12:00:00Z`).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" })}</b>
          {" "}— trades since then (fills, stops, closes) are <b>not shown</b> until tonight's statement.
        </div>
      )}

      {(why || (age != null && age > 74)) && (
        <div role="alert" style={{ marginTop: 8, padding: "8px 10px", borderRadius: 6, fontSize: 12.5,
          border: `1px solid ${TONE.watch}`, color: TONE.watch, lineHeight: 1.5 }}>
          <b>NOT CURRENT — {age != null ? `built ${Math.round(age)}h ago` : "age unknown"}.</b>{" "}
          Days to expiry, prices and verdicts below are from then, not today.
          {why ? <> {why.detail}.{why.fix ? <> Fix: {why.fix}.</> : null}</>
               : <> The reason is not known yet — the desk check has not graded it.</>}
        </div>
      )}

      {err && (
        <div style={{ fontSize: 12, color: TONE.act, marginTop: 8 }}>
          Live book unavailable — {err}. This is NOT "nothing to do": the book
          could not be read.
        </div>
      )}
      {!err && !art && (
        <div style={{ fontSize: 12, color: TONE.dim, marginTop: 8 }}>loading…</div>
      )}

      {art && (
        <>
          <div style={{ display: "flex", gap: 18, flexWrap: "wrap", margin: "8px 0 4px",
                        fontSize: 11.5, color: TONE.dim }}>
            <span>
              assignment obligation{" "}
              <b style={{ color: "var(--text)", fontFamily: "var(--font-mono)" }}>
                {usd(art.assignment_obligation_usd)}
              </b>{" "}
              <span style={{ color: TONE.muted }}>if every short put is exercised</span>
            </span>
            {/* THE OBLIGATION NEEDS ITS LIMIT BESIDE IT. A bare $ figure says
                nothing about whether it is too much; the owner's limit (build
                pack, 13 Nov: strike value at most 50% of NLV) does. */}
            {art.put_limits?.nav_usd ? (
              <span>
                limit{" "}
                <b style={{ color: "var(--text)", fontFamily: "var(--font-mono)" }}>
                  {usd(art.put_limits.nav_usd * (art.put_limits.limits?.total ?? 0.5))}
                </b>{" "}
                <span style={{ color: TONE.muted }}>
                  ({Math.round((art.put_limits.limits?.total ?? 0.5) * 100)}% of NLV {usd(art.put_limits.nav_usd)}) —{" "}
                </span>
                <b style={{ color: art.put_limits.new_puts_allowed ? TONE.ok : TONE.act }}>
                  {art.put_limits.new_puts_allowed
                    ? "within"
                    : `${Math.round((art.assignment_obligation_usd ?? art.put_limits.strike_value_usd) / art.put_limits.nav_usd * 100)}% of NLV, over the limit`}
                </b>
              </span>
            ) : (
              <span style={{ color: TONE.watch }}>
                limit not checked yet — NLV arrives with the next live-risk run
              </span>
            )}
            <span>
              marked at{" "}
              <b style={{
                color: (art.unrealised_usd ?? 0) < 0 ? TONE.act : TONE.ok,
                fontFamily: "var(--font-mono)",
              }}>{usd(art.unrealised_usd)}</b>
            </span>
            {/* THE SECOND NUMBER IS THE HONEST ONE, and showing only the
                first is what made this book read three times worse than it
                is. The mark is the cost of exiting today; most of it is time
                value the seller has earned and not yet been credited. */}
            {art.unrealised_hold_usd != null && (
              <span>
                at expiry if nothing moves{" "}
                <b style={{
                  color: (art.unrealised_hold_usd ?? 0) < 0 ? TONE.act : TONE.ok,
                  fontFamily: "var(--font-mono)",
                }}>{usd(art.unrealised_hold_usd)}</b>{" "}
                <span style={{ color: TONE.muted }}>
                  — {usd(art.time_value_at_stake_usd)} of that gap is time
                  value you forfeit by closing early
                </span>
              </span>
            )}
          </div>

          {/* EXPOSURES BEFORE POSITIONS. The owner's own verdict on the live
          account was "a major drawdown like this cannot be predicted but
          overall exposures could have been avoided" — so the thing that could
          have helped goes ABOVE the thing that could not. */}
      {/* EXPOSURE BY SEGMENT, OPTION-ADJUSTED (options review item 1, 28 Nov
          2026). The obligation figure above counts short puts only; this is
          the whole book in dollar-delta — shares, short puts, calls and the
          index-ETF hedges — so a book that is net long most of the account
          reads as such. Legs whose delta or spot could not be obtained are
          GAPS, named below, never zero. */}
      {art.exposure && !art.exposure.error && (
        <div style={{ marginTop: 10, padding: "8px 10px", border: "1px solid var(--border)", borderRadius: 6 }}>
          <div style={{ display: "flex", gap: 14, flexWrap: "wrap", alignItems: "baseline", fontSize: 12 }}>
            <b>Exposure by segment</b>
            <span style={{ color: TONE.dim }}>
              net <b style={{ color: "var(--text)", fontFamily: "var(--font-mono)" }}>{usd(art.exposure.net_usd)}</b>
              {art.exposure.net_pct_of_nav != null ? ` (${art.exposure.net_pct_of_nav > 0 ? "+" : ""}${art.exposure.net_pct_of_nav}% of NLV)` : ""}
              {" "}· gross long {usd(art.exposure.gross_long_usd)} · hedges {usd(art.exposure.hedges_usd)}
              {" "}· a 1% move ≈ {usd(art.exposure.one_pct_move_usd)}
            </span>
            <span style={{ color: TONE.muted, fontSize: 11 }}>
              {art.exposure.legs_priced}/{art.exposure.legs_total} legs priced
              {art.exposure.legs_missing ? <b style={{ color: TONE.watch }}> · {art.exposure.legs_missing} GAP{art.exposure.legs_missing > 1 ? "S" : ""}</b> : null}
            </span>
          </div>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 11.5, marginTop: 6 }}>
            <thead>
              <tr style={{ color: TONE.muted }}>
                <th style={{ textAlign: "left", padding: "2px 4px" }}>segment</th>
                <th style={{ textAlign: "right", padding: "2px 4px" }}>long</th>
                <th style={{ textAlign: "right", padding: "2px 4px" }}>hedge</th>
                <th style={{ textAlign: "right", padding: "2px 4px" }}>net</th>
                <th style={{ textAlign: "right", padding: "2px 4px" }}>% of gross</th>
                <th style={{ textAlign: "right", padding: "2px 4px" }}>cover</th>
              </tr>
            </thead>
            <tbody>
              {(art.exposure.segments ?? []).map((sg: any) => (
                <tr key={sg.segment} title={(sg.names ?? []).join(", ")}
                    style={{ borderTop: "1px solid var(--border)", color: sg.over_cap ? TONE.act : undefined }}>
                  <td style={{ padding: "3px 4px" }}>{sg.segment.replace(/_/g, " ")}{sg.over_cap ? <b> · over the {art.exposure.cap_pct}% cap</b> : null}</td>
                  <td style={{ padding: "3px 4px", textAlign: "right", fontFamily: "var(--font-mono)" }}>{usd(sg.long_usd)}</td>
                  <td style={{ padding: "3px 4px", textAlign: "right", fontFamily: "var(--font-mono)" }}>{usd(sg.hedge_usd)}</td>
                  <td style={{ padding: "3px 4px", textAlign: "right", fontFamily: "var(--font-mono)" }}>{usd(sg.net_usd)}</td>
                  <td style={{ padding: "3px 4px", textAlign: "right" }}>{sg.share_of_gross_long_pct}%</td>
                  <td style={{ padding: "3px 4px", textAlign: "right" }}>{sg.hedge_cover_pct ? `${sg.hedge_cover_pct}%` : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {(art.exposure.gaps ?? []).length > 0 && (
            <div style={{ fontSize: 11, color: TONE.watch, marginTop: 4 }}>
              not priced: {art.exposure.gaps.map((g: any) => `${g.symbol} (${g.missing})`).join(", ")} — excluded from the totals, not counted as zero
            </div>
          )}
          <div style={{ fontSize: 10.5, color: TONE.muted, marginTop: 4 }}>
            delta-dollars = qty × delta × multiplier × spot · deltas from the live chain ({art.exposure.delta_sources?.chain ?? 0}), solved from the mark ({art.exposure.delta_sources?.["black_scholes(mark)"] ?? 0}) · segment map: {art.exposure.segment_map_source}
          </div>
        </div>
      )}
      {art.exposure?.error && (
        <div style={{ fontSize: 12, color: TONE.watch, marginTop: 8 }}>Exposure by segment: {art.exposure.error}</div>
      )}
      {/* MACRO-EVENT STRESS (options review item 14, 28 Nov 2026): the book
          through base / hawkish shock / dovish relief against the owner's
          floor — delta and gamma terms per segment — with the next FOMC/CPI
          dates and the index implied move to just after the next FOMC.
          "Would a hawkish 9 Dec put us at the floor?" answered without a
          click; gaps named, nothing guessed. */}
      {art.stress && !art.stress.error && (
        <div style={{ marginTop: 10, padding: "8px 10px", border: `1px solid ${(art.stress.flags ?? []).length ? TONE.act : "var(--border)"}`, borderRadius: 6 }}>
          <div style={{ display: "flex", gap: 14, flexWrap: "wrap", alignItems: "baseline", fontSize: 12 }}>
            <b>Stress — the book into the next macro event</b>
            {/* A GAP ROW HAS NO DATE (5 Dec 2026): "market calendar unreadable"
                rendered as "… in undefinedd". Gaps are named in the warning
                colour, never folded into the dated list. */}
            {(art.stress.events ?? []).filter((e: any) => e.kind === "gap").map((e: any, i: number) => (
              <span key={`gap${i}`} style={{ color: TONE.watch, fontWeight: 600 }}>⚠ {e.title}: the scenarios below have no dated events</span>
            ))}
            <span style={{ color: TONE.dim }}>
              {(art.stress.events ?? []).filter((e: any) => e.kind !== "gap" && e.days != null).slice(0, 3).map((e: any) => `${e.title} in ${e.days}d`).join(" · ")
                || ((art.stress.events ?? []).some((e: any) => e.kind === "gap") ? "" : "no dated macro events ahead")}
            </span>
            {Object.entries(art.stress.implied_moves ?? {}).map(([k, v]: [string, any]) => (
              <span key={k} style={{ color: TONE.dim }} title={v.note ?? ""}>{k} implied ±{v.move_pct != null ? `${v.move_pct}%` : "—"}{v.expiry ? ` to ${String(v.expiry).slice(4, 6)}-${String(v.expiry).slice(6, 8)}` : ""}</span>
            ))}
            {art.stress.hike_odds?.available && <span style={{ color: TONE.dim }}>hike odds {art.stress.hike_odds.hike_odds_pct}% (owner input {art.stress.hike_odds.as_of})</span>}
          </div>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 11.5, marginTop: 6 }}>
            <thead>
              <tr style={{ color: TONE.muted }}>
                <th style={{ textAlign: "left", padding: "2px 4px" }}>scenario</th>
                <th style={{ textAlign: "right", padding: "2px 4px" }}>index</th>
                <th style={{ textAlign: "right", padding: "2px 4px" }}>book P&L</th>
                <th style={{ textAlign: "right", padding: "2px 4px" }}>NLV after</th>
                <th style={{ textAlign: "right", padding: "2px 4px" }}>cushion to floor</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(art.stress.scenarios ?? {}).map(([k, r]: [string, any]) => (
                <tr key={k} style={{ borderTop: "1px solid var(--border)", color: r.breaches_floor ? TONE.act : r.thin_cushion ? TONE.watch : undefined }}
                    title={(r.segments ?? []).map((sg: any) => `${sg.segment} ${sg.move_pct}% → ${usd(sg.pnl_usd)} (delta ${usd(sg.first_order_usd)}, gamma ${usd(sg.gamma_usd)})`).join("\n")}>
                  <td style={{ padding: "3px 4px" }}>{r.label ?? k}</td>
                  <td style={{ padding: "3px 4px", textAlign: "right" }}>{r.index_move_pct > 0 ? "+" : ""}{r.index_move_pct}%</td>
                  <td style={{ padding: "3px 4px", textAlign: "right", fontFamily: "var(--font-mono)" }}>{usd(r.pnl_usd)}</td>
                  <td style={{ padding: "3px 4px", textAlign: "right", fontFamily: "var(--font-mono)" }}>{r.nav_after_usd != null ? usd(r.nav_after_usd) : "—"}</td>
                  <td style={{ padding: "3px 4px", textAlign: "right", fontFamily: "var(--font-mono)" }}>
                    {r.cushion_to_floor_gbp != null ? `£${Math.round(r.cushion_to_floor_gbp).toLocaleString()}` : "—"}{r.breaches_floor ? " BELOW" : r.thin_cushion ? " thin" : ""}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {(art.stress.flags ?? []).map((f: string, i: number) => <div key={i} style={{ fontSize: 11.5, color: TONE.act, marginTop: 4 }}>{f}</div>)}
          {(art.stress.gaps ?? []).length > 0 && <div style={{ fontSize: 11, color: TONE.watch, marginTop: 4 }}>{art.stress.gaps.join(" · ")}</div>}
          <div style={{ fontSize: 10.5, color: TONE.muted, marginTop: 4 }}>{art.stress.how}</div>
        </div>
      )}
      {art.stress?.error && <div style={{ fontSize: 12, color: TONE.watch, marginTop: 8 }}>Stress test: {art.stress.error}</div>}
      {/* PUT-BOOK MANAGER (options review item 17, 28 Nov 2026): the owner's
          hold / accept / repair / close policy on every short put, with its
          rule; cheap-exit triggers (close INTO a bounce, never on a sector
          down day); the cash calendar by expiry month against the reserve;
          the hedge coverage gap. Proposals only — nothing here places. */}
      {art.put_book && !art.put_book.error && (
        <div style={{ marginTop: 10, padding: "8px 10px", border: "1px solid var(--border)", borderRadius: 6 }}>
          <div style={{ display: "flex", gap: 14, flexWrap: "wrap", alignItems: "baseline", fontSize: 12 }}>
            <b>Short puts — your policy on each</b>
            <span style={{ color: TONE.dim }}>
              {Object.entries(art.put_book.counts ?? {}).map(([k, v]) => `${v} ${k}`).join(" · ")}
            </span>
            {(art.put_book.cheap_exits_now ?? []).length > 0 && (
              <span style={{ color: TONE.ok, fontSize: 11 }}>
                cheap exit now: {art.put_book.cheap_exits_now.join(", ")}
                {(art.put_book.cheap_exits_fired ?? 0) > art.put_book.cheap_exits_now.length ? ` (top ${art.put_book.cheap_exits_now.length} of ${art.put_book.cheap_exits_fired})` : ""}
              </span>
            )}
          </div>
          {art.put_book.cash_input && (
            <div style={{ fontSize: 11, marginTop: 4, color: art.put_book.cash_input.value_usd == null || art.put_book.cash_input.stale ? TONE.watch : TONE.dim }}>
              Cash available (owner input): {art.put_book.cash_input.value_usd == null
                ? "NOT SET — no put can read ACCEPT and the cash calendar reads unknown"
                : `${usd(art.put_book.cash_input.value_usd)} · set ${art.put_book.cash_input.as_of ?? "on an unknown date"}${art.put_book.cash_input.age_days != null ? ` (${art.put_book.cash_input.age_days}d ago)` : ""}${art.put_book.cash_input.stale ? " — STALE, refresh it" : ""}`}
              <span style={{ color: TONE.muted }}> · set via MCP set_owner_input</span>
            </div>
          )}
          <MarketEventsStrip windows={[art?.events, ...rows.map((x) => x.events)]} />
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 11.5, marginTop: 6 }}>
            <thead>
              <tr style={{ color: TONE.muted }}>
                <th style={{ textAlign: "left", padding: "2px 4px" }}>policy</th>
                <th style={{ textAlign: "left", padding: "2px 4px" }}>put</th>
                <th style={{ textAlign: "right", padding: "2px 4px" }}>days</th>
                <th style={{ textAlign: "right", padding: "2px 4px" }}>P&amp;L</th>
                <th style={{ textAlign: "right", padding: "2px 4px" }}>eff. cost</th>
                <th style={{ textAlign: "right", padding: "2px 4px" }}>gap</th>
                <th style={{ textAlign: "left", padding: "2px 4px" }}>flag</th>
                <th style={{ textAlign: "left", padding: "2px 4px" }}>alerts</th>
                <th style={{ textAlign: "left", padding: "2px 4px" }}>why</th>
              </tr>
            </thead>
            <tbody>
              {(art.put_book.rows ?? []).map((r: any) => {
                const tone = r.policy === "CLOSE" ? TONE.act : r.policy === "REPAIR" ? TONE.watch : r.policy === "HOLD/ACCEPT" ? TONE.ok : undefined;
                // ONE TABLE, ONE ACTION (owner, 2 Dec 2026: "repeated info").
                // This card also drew the 7 Nov rule's list under the events
                // strip — the same puts, a second verdict, and on some rows a
                // different one (REPAIR here, CLOSE there). The policy is the
                // action; where the older rule disagrees it is NAMED on the row.
                const old = byContract.get(r.contract);
                const oldAct = (old?.action ?? r.verdict ?? "").toUpperCase();
                const disagrees = oldAct === "CLOSE" && r.policy !== "CLOSE";
                return (
                  <tr key={r.contract ?? `${r.symbol}-${r.expiry}-${r.strike}`} style={{ borderTop: "1px solid var(--border)" }}
                      title={[r.policy_reason, r.cheap_exit?.reasons?.length ? `cheap exit: ${r.cheap_exit.reasons.join("; ")}` : null,
                              r.cheap_exit?.suppressed, r.floor?.proposal].filter(Boolean).join("\n")}>
                    <td style={{ padding: "3px 4px", fontWeight: 700, color: tone }}>
                      {r.policy}
                      {r.owner && <div style={{ fontSize: 10.5, color: TONE.ok, fontWeight: 600 }} title={r.owner.reason}>{r.owner.label}</div>}
                      {disagrees && <div style={{ fontSize: 10.5, color: TONE.muted, fontWeight: 400 }}
                        title={old?.why ?? r.verdict_rule}>7-Nov rule: CLOSE{r.verdict_rule ? ` (${r.verdict_rule})` : ""}</div>}
                    </td>
                    <td style={{ padding: "3px 4px", fontFamily: "var(--font-mono)" }}>
                      {r.symbol} {String(r.expiry).slice(5)} {r.strike}P{r.structure === "credit_spread" ? " (spread)" : ""}
                      {old?.events && <EventChips w={old.events} compact only="own" />}
                    </td>
                    <td style={{ padding: "3px 4px", textAlign: "right", fontFamily: "var(--font-mono)" }}>{r.dte ?? "—"}</td>
                    <td style={{ padding: "3px 4px", textAlign: "right", fontFamily: "var(--font-mono)",
                                 color: (old?.unrealised ?? r.hold_pnl_usd ?? 0) < 0 ? TONE.act : TONE.ok }}
                        title="unrealised, at the statement's marks">{usd(old?.unrealised ?? r.hold_pnl_usd)}</td>
                    <td style={{ padding: "3px 4px", textAlign: "right", fontFamily: "var(--font-mono)" }}>{r.effective_cost ?? "—"}</td>
                    <td style={{ padding: "3px 4px", textAlign: "right", color: r.gap_pct != null && r.gap_pct < 0 ? TONE.act : TONE.ok }}>{r.gap_pct != null ? `${r.gap_pct > 0 ? "+" : ""}${r.gap_pct}%` : "—"}</td>
                    <td style={{ padding: "3px 4px", color: TONE.dim }}>{r.flag}</td>
                    <td style={{ padding: "3px 4px", fontSize: 10.5 }}>
                      {(r.flags ?? []).map((f: any, i: number) => (
                        <div key={i} style={{ color: f.flag === "EARLY_ASSIGNMENT_WATCH" ? TONE.watch : TONE.act }} title={f.note}>
                          {f.flag === "EARNINGS_INSIDE" ? `earnings ${(r.earnings_dates ?? [])[0] ?? ""}` : f.flag === "EARLY_ASSIGNMENT_LIKELY" ? `early assignment likely ($${r.early_assignment?.time_value})` : `early assignment watch ($${r.early_assignment?.time_value})`}
                        </div>
                      ))}
                    </td>
                    <td style={{ padding: "3px 4px", color: TONE.dim, maxWidth: 420, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {r.policy_reason}{r.cheap_exit?.now ? " · cheap exit now" : ""}{r.floor?.below_support ? " · BELOW SUPPORT — floor now" : ""}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {(art.put_book.cash_calendar?.months ?? []).length > 0 && art.put_book.cash_calendar.free_cash_usd != null && (
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 11, marginTop: 6 }}>
              <thead>
                <tr style={{ color: TONE.muted }}>
                  <th style={{ textAlign: "left", padding: "2px 4px" }}>cash calendar (cumulative)</th>
                  <th style={{ textAlign: "right", padding: "2px 4px" }}>assigned</th>
                  <th style={{ textAlign: "right", padding: "2px 4px" }}>cumulative</th>
                  <th style={{ textAlign: "right", padding: "2px 4px" }}>free after</th>
                  <th style={{ textAlign: "right", padding: "2px 4px" }}>after planned closes</th>
                </tr>
              </thead>
              <tbody>
                {art.put_book.cash_calendar.months.map((m: any) => (
                  <tr key={m.month} style={{ borderTop: "1px solid var(--border)" }}>
                    <td style={{ padding: "2px 4px", fontWeight: m.month === art.put_book.cash_calendar.month_at_risk ? 700 : 400,
                                 color: m.status === "SHORT" ? TONE.act : undefined }}>
                      {m.month}{m.month === art.put_book.cash_calendar.month_at_risk ? " — month at risk" : ""}
                    </td>
                    <td style={{ padding: "2px 4px", textAlign: "right", fontFamily: "var(--font-mono)" }}>{usd(m.assignment_usd)}</td>
                    <td style={{ padding: "2px 4px", textAlign: "right", fontFamily: "var(--font-mono)" }}>{usd(m.cumulative_usd)}</td>
                    <td style={{ padding: "2px 4px", textAlign: "right", fontFamily: "var(--font-mono)", color: (m.free_cash_left_usd ?? 0) < 0 ? TONE.act : undefined }}>{usd(m.free_cash_left_usd)}</td>
                    <td style={{ padding: "2px 4px", textAlign: "right", color: m.status_after_plan === "SHORT" ? TONE.act : TONE.ok }}>
                      {m.status_after_plan === "SHORT" ? `short ${usd(m.short_by_after_plan_usd)}` : "covered"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <div style={{ fontSize: 11, color: TONE.dim, marginTop: 6 }}>
            {art.put_book.hedge_coverage?.note}
            {(art.put_book.cash_calendar?.months ?? []).some((m: any) => m.status === "SHORT")
              ? <span style={{ color: TONE.act }}> · cash: {art.put_book.cash_calendar.months.filter((m: any) => m.status === "SHORT").map((m: any) => `${m.month} short by ${usd(m.short_by_usd)} (close ahead: ${(m.propose_closing_ahead ?? []).join(", ")})`).join("; ")}</span>
              : art.put_book.cash_calendar?.note
                ? <span style={{ color: TONE.watch }}> · {art.put_book.cash_calendar.note}</span>
                : <span> · assignment cash covered in every month</span>}
          </div>
        </div>
      )}
      {art.put_book?.error && (
        <div style={{ fontSize: 12, color: TONE.watch, marginTop: 8 }}>Put book: {art.put_book.error}</div>
      )}
      {/* COVERED-CALL MANAGER (options review item 4): every share lot's
          cover, roll flags on the short calls, and a ~0.30Δ call into
          strength on the next monthly that clears events. Proposals only. */}
      {art.covered_calls && !art.covered_calls.error && (
        <div style={{ marginTop: 10, padding: "8px 10px", border: "1px solid var(--border)", borderRadius: 6 }}>
          <div style={{ display: "flex", gap: 14, flexWrap: "wrap", alignItems: "baseline", fontSize: 12 }}>
            <b>Covered calls — cover on every share lot</b>
            <span style={{ color: TONE.dim }}>
              {Object.entries(art.covered_calls.counts ?? {}).filter(([, v]) => (v as number) > 0).map(([k, v]) => `${v} ${k}`).join(" · ") || "no share lots"}
            </span>
            {(art.covered_calls.rolls ?? []).length > 0 && (
              <span style={{ color: TONE.watch, fontSize: 11 }} title={art.covered_calls.rolls.map((r: any) => `${r.symbol} ${r.strike}C: ${r.why}`).join("\n")}>
                call flags (yours to decide): {art.covered_calls.rolls.map((r: any) => `${r.symbol} ${r.strike}C ${String(r.flag).toLowerCase()}`).join(", ")}
              </span>
            )}
            {(art.covered_calls.calls ?? []).some((r: any) => r.flag === "SPREAD LEG") && (
              <span style={{ color: TONE.muted, fontSize: 11 }}>
                call spreads (not covered calls): {(art.covered_calls.calls ?? []).filter((r: any) => r.flag === "SPREAD LEG")
                  .map((r: any) => `${r.symbol} ${r.strike}/${r.long_strike}C`).join(", ")}
              </span>
            )}
          </div>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 11.5, marginTop: 6 }}>
            <thead>
              <tr style={{ color: TONE.muted }}>
                <th style={{ textAlign: "left", padding: "2px 4px" }}>status</th>
                <th style={{ textAlign: "left", padding: "2px 4px" }}>lot</th>
                <th style={{ textAlign: "right", padding: "2px 4px" }}>covered</th>
                <th style={{ textAlign: "left", padding: "2px 4px" }}>proposal / why</th>
              </tr>
            </thead>
            <tbody>
              {(art.covered_calls.proposals ?? []).map((p: any) => {
                const tone = p.status === "PROPOSE" ? TONE.ok : p.status === "WAIT" ? TONE.watch : p.status === "BLOCKED" ? TONE.dim : TONE.muted;
                return (
                  <tr key={p.symbol} style={{ borderTop: "1px solid var(--border)" }} title={[p.strength, ...(p.why ?? [])].filter(Boolean).join("\n")}>
                    <td style={{ padding: "3px 4px", fontWeight: 700, color: tone }}>{p.status}</td>
                    <td style={{ padding: "3px 4px", fontFamily: "var(--font-mono)" }}>
                      {p.symbol} {p.shares}{p.cost_basis != null ? ` @ ${Number(p.cost_basis).toFixed(2)}` : ""}
                    </td>
                    <td style={{ padding: "3px 4px", textAlign: "right", fontFamily: "var(--font-mono)" }}>{p.covered_shares}/{p.shares}</td>
                    <td style={{ padding: "3px 4px", color: TONE.dim, maxWidth: 460, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {p.ticket ?? (p.why ?? []).join(" · ")}
                      {p.ticket && p.cap_vs_basis_pct != null ? ` · strike ${p.cap_vs_basis_pct > 0 ? "+" : ""}${p.cap_vs_basis_pct}% vs basis` : ""}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <details style={{ fontSize: 10.5, color: TONE.muted, marginTop: 4 }}>
            <summary style={{ cursor: "pointer" }}>how to read it</summary>
            {art.covered_calls.how}
          </details>
        </div>
      )}
      {art.covered_calls?.error && (
        <div style={{ fontSize: 12, color: TONE.watch, marginTop: 8 }}>Covered calls: {art.covered_calls.error}</div>
      )}
      {Array.isArray(art.exposures) && art.exposures.length > 0 && (
        <div style={{ margin: "8px 0 10px", padding: "8px 10px",
                      border: `1px solid ${TONE.act}`, borderRadius: 6,
                      background: "rgba(255,90,90,0.05)" }}>
          <div style={{ fontSize: 11, color: TONE.act, fontWeight: 700,
                        letterSpacing: 0.4, marginBottom: 4 }}>
            EXPOSURE — what a position limit would have caught
          </div>
          {art.exposures.map((e: any, i: number) => (
            <div key={i} style={{ fontSize: 12, color: "var(--text)",
                                  padding: "2px 0", lineHeight: 1.45 }}>
              <span style={{ color: TONE.muted, fontFamily: "var(--font-mono)" }}>
                {e.kind}
              </span>{" "}
              {e.detail}
            </div>
          ))}
        </div>
      )}

      {!putBookShown && (<>
      {rows.length === 0 && (
            <div style={{ fontSize: 12, color: TONE.dim, padding: "6px 0" }}>
              No short puts in the live book.
            </div>
          )}

          {/* MARKET EVENTS ONCE, NOT ON EVERY ROW (owner, 11 Nov 2026: "that
              screen is difficult to read"). Twelve rows each carried the same
              ten chips and the one that differed per row — its own earnings
              date — was lost among them. Rows keep what is theirs. */}
          <MarketEventsStrip windows={[art?.events, ...rows.map((r) => r.events)]} />

          {shown.map((r) => {
            const a = ACTION[r.action] ?? ACTION.HOLD;
            return (
              <div key={`${r.contract}`} style={{
                display: "flex", alignItems: "baseline", gap: 10, flexWrap: "wrap",
                padding: "5px 0", borderTop: "1px solid #141a26", fontSize: 12.5,
              }}>
                <span style={{ color: a.tone, fontWeight: 700, minWidth: 54 }}>
                  {a.label}
                </span>
                <span style={{ fontWeight: 600, minWidth: 56,
                               fontFamily: "var(--font-mono)" }}>{r.symbol}</span>
                <span style={{ color: TONE.dim, fontFamily: "var(--font-mono)" }}>
                  {r.strike}P {r.expiry?.slice(5)} · {r.dte}d
                </span>
                <span style={{
                  color: (r.unrealised ?? 0) < 0 ? TONE.act : TONE.ok,
                  fontFamily: "var(--font-mono)",
                }}>{usd(r.unrealised)}</span>
                {/* Basis before verdict: "would I own it here" is the question
                    a short put actually asks, and the owner rejected a screen
                    that answered a different one. */}
                {r.basis != null && (
                  <span style={{ color: (r.cushion_pct ?? 0) >= 0 ? TONE.ok : TONE.muted,
                                 fontFamily: "var(--font-mono)", fontSize: 11.5 }}>
                    basis {r.basis.toFixed(2)}
                    {r.cushion_pct != null
                      && ` (${r.cushion_pct >= 0 ? "+" : ""}${r.cushion_pct.toFixed(1)}%)`}
                  </span>
                )}
                <span style={{ color: TONE.muted, flex: 1, minWidth: 220 }}>{r.why}</span>
                {/* The row's OWN events — earnings, sector flag (OWNER BASICS 3).
                    Market-wide ones are in the strip above, once. */}
                <EventChips w={r.events} compact only="own" />
              </div>
            );
          })}

          {/* NOTHING IS SILENTLY WITHHELD — the tail is counted, not hidden. */}
          {resting.length > 0 && (
            <div onClick={() => setShowAll((v) => !v)}
                 style={{ fontSize: 11.5, color: TONE.dim, cursor: "pointer",
                          padding: "6px 0 0", userSelect: "none" }}>
              {showAll
                ? "▲ show only what needs attention"
                : `▼ ${resting.length} HOLD position(s) hidden — show the whole book`}
            </div>
          )}

      </>)}
          {/* THE REST OF THE BOOK. Owner: "it only shows the put position and
              not the equity position". The artifact always carried the stock
              rows; the card never drew them — so a screen titled "what you are
              carrying" omitted the part of the book holding most of the loss.
              Covered calls likewise: they are the repair trade on those
              shares and were not collected at all until tonight. */}
          {Array.isArray(art.equity) && art.equity.length > 0 && (
            <div style={{ marginTop: 14 }}>
              <div style={{ fontSize: 11, color: TONE.dim, fontWeight: 700,
                            letterSpacing: 0.4, marginBottom: 4 }}>
                SHARES YOU HOLD
              </div>
              {art.equity.map((e: any) => (
                <div key={e.symbol} style={{ display: "flex", gap: 10, fontSize: 12.5,
                      padding: "4px 0", borderTop: "1px solid #141a26", alignItems: "baseline" }}>
                  <span style={{ fontWeight: 600, minWidth: 56, fontFamily: "var(--font-mono)" }}>{e.symbol}</span>
                  <span style={{ color: TONE.dim, fontFamily: "var(--font-mono)" }}>{e.qty} sh</span>
                  <span style={{ color: (e.unrealised ?? 0) < 0 ? TONE.act : TONE.ok,
                                 fontFamily: "var(--font-mono)" }}>{usd(e.unrealised)}</span>
                  {e.covered_call && (
                    <span style={{ color: TONE.muted, fontSize: 11.5 }}>
                      covered by short {e.covered_call}
                    </span>
                  )}
                </div>
              ))}
            </div>
          )}
          {Array.isArray(art.calls) && art.calls.length > 0 && (
            <div style={{ marginTop: 12 }}>
              <div style={{ fontSize: 11, color: TONE.dim, fontWeight: 700,
                            letterSpacing: 0.4, marginBottom: 4 }}>
                CALLS YOU SOLD
              </div>
              {art.calls.map((c: any) => (
                <div key={c.contract} style={{ display: "flex", gap: 10, fontSize: 12.5,
                      padding: "4px 0", borderTop: "1px solid #141a26", alignItems: "baseline" }}>
                  <span style={{ fontWeight: 600, minWidth: 56, fontFamily: "var(--font-mono)" }}>{c.symbol}</span>
                  <span style={{ color: TONE.dim, fontFamily: "var(--font-mono)" }}>
                    {c.strike}C {c.expiry?.slice(5)} · {c.dte}d
                  </span>
                  <EventChips w={c.events} compact only="own" />
                  <span style={{ color: (c.unrealised ?? 0) < 0 ? TONE.act : TONE.ok,
                                 fontFamily: "var(--font-mono)" }}>{usd(c.unrealised)}</span>
                  <span style={{ color: TONE.muted, fontSize: 11.5 }}>
                    {c.covered ? `covered by ${c.covered} sh` : "NOT covered by shares"}
                    {c.credit != null && c.mark != null
                      && ` · sold ${c.credit.toFixed(2)}, now ${c.mark.toFixed(2)}`}
                  </span>
                </div>
              ))}
            </div>
          )}

          {/* The thresholds, so a verdict can be argued with. */}
          {art.rules && (
            <div style={{ fontSize: 10.5, color: TONE.muted, marginTop: 8, lineHeight: 1.5 }}>
              Rules: close at {art.rules.take_profit_pct}% of credit captured,
              in-the-money inside {art.rules.near_expiry_days} days, or the stock
              more than {art.rules.max_basis_shortfall_pct}% below the effective
              basis (strike minus credit — what assignment really costs you).
              These are thresholds you set — "CLOSE" means a line was crossed,
              not that anyone thinks you should sell. A position in the money
              but still ABOVE its basis reads as WATCH, because assignment
              there is profitable.
            </div>
          )}
        </>
      )}
    </div>
  );
}
