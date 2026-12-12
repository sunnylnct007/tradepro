/**
 * DeskShell — the IBKR-Desktop-style app shell for the new /desk cockpit.
 *
 * Three zones, mounted as a CSS grid:
 *   1. Top bar (full width): global symbol search (SymbolSearch, ⌘K) · TradePro wordmark ·
 *      account chip. (No single NET LIQ / DAILY P&L: it can only ever be one
 *      broker's value in one currency, so a lone number reads like a blended
 *      portfolio total and misleads — the per-broker KPI strip owns that.)
 *   2. Left icon-nav rail (desktop): Portfolio · Watchlist · Quote ·
 *      Screeners · Layouts · News, Settings pinned at the bottom. On narrow
 *      screens the rail is hidden and the same items render as a bottom tab
 *      bar so the cockpit is usable one-thumb on a phone.
 *   3. Main work-area: whatever the page passes as children.
 *
 * This is a standalone shell (NOT the app-wide <Layout>) because /desk is the
 * new northstar look and is mounted as a sibling route — the legacy /trader
 * cockpit and its nav stay completely untouched.
 *
 * View switching: Portfolio / Watchlist / Quote / Screeners / News are IN-PAGE
 * views (the page owns an `active` view-id + `onSelect` callback that this
 * shell drives), NOT routes — so /desk is a single composite cockpit you stay
 * on. Settings is the one real route link (/settings exists). Layouts stays a
 * disabled "coming soon" stub (no layout system yet). Nothing 404s. Quote is a
 * read-only Quote/Chart view (real candles + positions + watchlist; no live
 * bid/ask, so bid/ask are omitted rather than faked).
 *
 * Responsiveness is driven by a width observer (no browser-only media-query
 * reasoning needed for tsc): below MOBILE_BREAKPOINT the layout switches to a
 * single column with a bottom tab bar; the right rail (passed by the page)
 * stacks below the main area via the page's own grid.
 */
import { type ReactNode, useEffect, useState } from "react";
import { api } from "../../api/client";
import { NavLink } from "react-router-dom";
import { SHELL_BG, BAR_BG, RAIL_BG, SEP, useIsMobile } from "./shellTheme";
import { SymbolSearch } from "./SymbolSearch";

/** The in-page work-area views the rail can switch between. */
export type DeskView = "live" | "candidates" | "portfolio" | "oms" | "harvest" | "options" | "research" | "post-earnings-puts" | "strangle-decisions" | "universes" | "settings";

type NavEntry = {
  key: string;
  /** Honest status of this surface — see the NAV comment. */
  tier?: "trusted" | "unproven" | "blocked";
  label: string;
  icon: string;        // emoji glyph — no icon-font dependency
  view?: DeskView;     // present → switches the in-page work-area view
  to?: string;         // present → real route link (Settings only)
  title: string;       // tooltip
  /** A candidate feed that can be PARKED by config (settings-kv
   *  parked_feeds): when its published artifact says parked, the entry leaves
   *  the rail — a stopped feed loses its screen (14 Nov ruling). */
  feed?: string;
};

/** Rail entries whose feed is parked. Fetched once per mount; on a failed
 *  read the entry stays (the view itself then states what it found). */
function useParkedViews(): Set<string> {
  const [parked, setParked] = useState<Set<string>>(new Set());
  useEffect(() => {
    let live = true;
    api.postEarningsPuts()
      .then((r) => { if (live && r?.artifact?.parked) setParked(new Set(["post-earnings-puts"])); })
      .catch(() => {});
    return () => { live = false; };
  }, []);
  return parked;
}

// Rail items. Portfolio / Watchlist / Quote / Screeners / News are in-page
// views; Settings is a route (/settings exists). Layouts is a disabled stub
// (no layout system yet) — never a 404.
// ── GROUPED BY EVIDENCE, NOT BY FEATURE (22 Aug 2026) ──────────────────
//
// Owner: "we already have so many screeners built and not usable ... screen
// like where what to use and what not to use too confusing for me."
//
// Correct. There were 17 nav items and SIX of them were different ways to show
// "symbols you might trade" — Decide, Scan, Screeners, Daily Scan, Watchlist,
// Options. None of the six has ever passed a pre-registered gate. Presenting
// them identically to surfaces that show verified truth (your actual positions,
// your actual orders, the data-health record) is what made the desk unusable:
// there was no way to tell which screen deserved belief.
//
// So the rail now states it. `tier` is not decoration — it is the honest
// status of each surface:
//   trusted   — shows RAW TRUTH (real positions/orders) or carries graded
//               evidence (Research). Safe to act on.
//   unproven  — a signal surface with NO passed gate behind it. May be useful,
//               has not been shown to be.
//   blocked   — cannot work right now for a known, named reason.
//
// Nothing is deleted. A tier is a label, not a censor — the owner can still
// open anything, and downgrading a surface is reversible the moment a study
// clears its gates (see the Research view).
// ── CUT TO WHAT EARNS ITS PLACE (22 Aug 2026) ─────────────────────────
//
// Owner, repeatedly: "even if we get 1 thing right it's better than to have 10
// wrong" and "we already have so many screeners built and not usable ... don't
// even hide them, delete if of no use."
//
// There were 17 nav items. SIX were different ways to show "symbols you might
// trade" — Decide, Scan, Screeners, Daily Scan, Watchlist, Options — and NONE
// had ever passed a pre-registered gate. Presenting them beside surfaces that
// show verified truth is what made the desk unusable: no way to tell which
// screen deserved belief. Labelling them was a half-measure; they are removed.
//
// WHAT SURVIVES, and the reason each earns it:
//   Portfolio  your ACTUAL positions        — raw truth
//   Orders     what was ACTUALLY placed     — raw truth
//   Data       is the data there, since when— raw truth, and now honest
//   Research   graded studies, gates committed BEFORE each run — evidence
//   Options    the wheel board — kept because it is BLOCKED, not disproven
//              (needs the IBKR market-data session); it says so on screen
//
// REMOVED FROM THE DESK: decide, scan, screeners, daily-screener, watchlist,
// quote, simulate, risk, news, layouts. The components and routes still exist
// and are reachable via "More" — this is a decluttered cockpit, not a code
// deletion, so anything that later clears a gate can come straight back.
// CUT 29 Aug 2026 — the owner, repeatedly and from the start: "tradepro shd be
// slimmer and accurate. i dont need tons of screens or functions that i cannot
// trust", "i am happy if there is only 1 screen that is fullprrof", "we have
// been bityen by the width again and again".
//
// Removed from the desk, with the reason each earned it:
//
//   options (wheel)    Its strategy FAILED its pre-registered gates (v3: DO NOT
//                      FUND). Zero eligible for weeks, and on 28 Aug 44 of 82
//                      rows were blocked by a dark chain rather than by any
//                      market verdict. A screen that cannot produce a trade is
//                      not a screen.
//
//   scanner            A 466-line TypeScript REIMPLEMENTATION of the Swing rule
//                      — 2.5 sigma, the 200-day average, all of it — pulling
//                      244 x 6000 bars into the browser to recompute what
//                      Python already computed. A second source of truth for
//                      the one strategy we trust, in a second language. Its
//                      unique contribution (the fragility check) was a one-off
//                      research question and has been answered.
//
//   post-earnings-puts Passed 8 gates, but on 229 trades in ONE regime with a
//                      verdict of paper-forward, NOT FUNDED. Sitting beside
//                      Swing implied a parity it has not earned. It comes back
//                      when its forward test produces live evidence, exactly as
//                      Swing had to.
//
// The screens themselves still exist and still run — this removes them from the
// DESK, which is the surface that has to be trustworthy. Nothing was deleted.
const NAV: NavEntry[] = [
  // LIVE FIRST, 9 Nov 2026. It is the only screen about real money; every
  // other entry on this rail is paper. The owner ruled that algo execution
  // never touches the live account, so this screen is a read and an analysis
  // — which is exactly the half of the product that was missing while the
  // cockpit showed him a paper NLV and paper orphan legs.
  // UNIVERSE — which names TradePro harvests and uses, as toggles. Owner, 9
  // Nov 2026: "screen that shows all symbols and we select which ones to
  // harvest and use ... need to be a UI screen". It is the existing /universes
  // page pointed at the "harvest" universe: INCLUDE = on, EXCLUDE = off, and
  // the nightly lane reads the overrides. Linked, not re-implemented.
  // Rendered INSIDE this shell (10 Nov 2026). Owner: "if i go to universe link
  // i see old navigation" — it was the last page still framed by the deleted
  // app's sidebar. Same for Settings below.
  { key: "universe", label: "Universe", icon: "⊞", view: "universes", tier: "trusted",
    title: "Universe — every tracked name with an on/off toggle for harvesting and use. "
         + "INCLUDE turns a name on, EXCLUDE turns it off; the nightly harvest honours it." },
  { key: "live", label: "Live", icon: "●", view: "live", tier: "trusted",
    title: "Live account — your REAL positions, read-only. Basis, exposure and "
         + "what to close. TradePro never places an order into this account." },
  // ONE SCREEN, ABOVE THE PER-STRATEGY TABS (Phase 4, 1 Sep 2026). Owner: "as
  // user i dont have to think many screens". The tabs below are now the DETAIL
  // views — this is the one that answers "what is there today" across all of
  // them, with each row carrying its own freshness and its sleeve's tier.
  { key: "candidates", label: "Candidates", icon: "◈", view: "candidates", tier: "trusted",
    title: "Every strategy's candidates in ONE table — strategy is a filter, not a tab. "
           + "Each row shows its own freshness and whether its sleeve passed its gates." },
  // WINDING DOWN, 20 Oct 2026. Both sleeves placed their last entry on
  // 19 Oct; the lanes now run in --wind-down (exits only).
  //
  // ENTRY_EDGE_GATES_V1 graded the ENTRIES on their own, with no stop or
  // target, against two controls — the same symbols at other times, and SPY
  // over identical dates. 8 of 8 strategy x horizon combinations came back
  // NEGATIVE against BOTH. The signals' forward returns were negative while
  // the same names' unconditional returns were positive: the rules bought the
  // moments those names did not work.
  //
  // These tiles previously read "cleared pre-registered gates" and "the SECOND
  // strategy to clear pre-registered gates". That was true when written and is
  // not true now. A tile that overstates its own evidence is the thing this
  // rail exists to prevent.
  { key: "portfolio", label: "Portfolio", icon: "📊", view: "portfolio", tier: "trusted",
    title: "Portfolio — today's signal from the core engine, and the PAPER accounts" },
  { key: "oms",       label: "Orders",    icon: "📋", view: "oms",       tier: "trusted",
    title: "Orders — what was actually placed and filled" },
  { key: "research",  label: "Research",  icon: "🔬", view: "research",  tier: "trusted",
    title: "Research — pre-registered studies; gates committed to git BEFORE each run" },
  { key: "harvest",   label: "Data",      icon: "🛢", view: "harvest",   tier: "trusted",
    title: "Data health — is the data there, and since when" },
  // ADDED 29 Aug 2026 at the owner's request. UNPROVEN, deliberately, and it
  // stays that way until a forward test produces live evidence — the same bar
  // Swing had to clear.
  //
  // It passed 8/8 pre-registered gates, but the study named its own weak pass:
  // W6 ("2022 must not lose") passed on NINE events, because the market filter
  // removed 41 of 2022's 50 drops. Earnings history starts Oct 2020, so both
  // halves of the split sit in ONE regime. The recorded verdict was
  // "paper-forward at small size — NOT FUNDING".
  //
  // It was reachable only by typing the URL, which is its own reliability
  // problem: the owner asked where the candidates were and the honest answer
  // was "nowhere you can click".
  { key: "puts", label: "Puts", icon: "🅿", view: "post-earnings-puts", tier: "unproven", feed: "post_earnings_puts",
    title: "Post-earnings puts — passed 8/8 gates with a NAMED weak pass (W6 on nine events). No forward-test evidence yet; not funded." },
  // RESTORED 31 Aug 2026. OptionsDesk has been built and routed to
  // view==="options" the whole time, but lost its rail entry when the desk was
  // cut 17 -> 7. So the wheel board was running daily, screening 82 names, and
  // was unreachable — the owner's words: "when u say the wheel screened 1
  // where can i see. i dont have email or screen". A board nobody can open is
  // the same as a board that does not run.
  { key: "strangle", label: "Strangle", icon: "⋈", view: "strangle-decisions", tier: "unproven",
    title: "Index short strangle — every daily decision INCLUDING the days we stood "
         + "aside, with the reason and the inputs behind each. Paper/manual only; "
         + "nothing is placed to a live account." },
  { key: "wheel", label: "Options", icon: "◎", view: "options", tier: "unproven",
    title: "Options / cash-secured puts — the CSP board. Each name routes to a "
         + "STRUCTURE: cash-secured put where assignment is acceptable (large, "
         + "liquid, implied vol above realised), bull put spread where the premium "
         + "is rich but the name is not one to own, otherwise nothing — with the "
         + "reason stated. Backtest v3 said DO NOT FUND; candidates are for manual "
         + "review and nothing is placed." },
];

const SETTINGS: NavEntry = {
  key: "settings", label: "Settings", icon: "⚙", view: "settings", title: "Settings",
};

export function DeskShell({
  children,
  active,
  onSelect,
  onSelectSymbol,
}: {
  children: ReactNode;
  active: DeskView;
  onSelect: (view: DeskView) => void;
  /** Global top-bar search picking a result. Optional so DeskShell doesn't
   * require every caller to wire it — when absent, SymbolSearch falls back
   * to navigating to /symbol/:ticker (the legacy route, outside this
   * shell) rather than silently doing nothing. */
  onSelectSymbol?: (symbol: string) => void;
}) {
  const mobile = useIsMobile();

  return (
    <div
      style={{
        // Fixed-height viewport shell: the whole desk never page-scrolls.
        // Instead ONLY the <main> work-area scrolls (overflow:auto below), so
        // the left rail — including the bottom-pinned Settings / More — stays
        // fully visible at all times without scrolling the page. On mobile we
        // keep height:100vh too (the bottom tab bar is fixed to the viewport).
        height: "100vh",
        background: SHELL_BG,
        color: "var(--text)",
        display: "grid",
        // Desktop: [rail | main]. Mobile: single column; rail becomes a
        // fixed bottom tab bar (rendered outside the grid flow).
        gridTemplateColumns: mobile ? "1fr" : "64px 1fr",
        gridTemplateRows: "52px 1fr",
        gridTemplateAreas: mobile
          ? `"topbar" "main"`
          : `"topbar topbar" "rail main"`,
      }}
    >
      <TopBar onSelectSymbol={onSelectSymbol} />
      {!mobile && <LeftRail active={active} onSelect={onSelect} />}
      <main
        style={{
          gridArea: "main",
          minWidth: 0, // let inner tables/charts shrink instead of overflowing
          minHeight: 0, // allow the grid row to constrain height so main scrolls
          overflowY: "auto", // ONLY the work-area scrolls; rail stays pinned
          padding: mobile ? "12px 12px 76px" : "16px 20px", // bottom pad clears the tab bar
        }}
      >
        {children}
      </main>
      {mobile && <BottomTabBar active={active} onSelect={onSelect} />}
    </div>
  );
}

/** Top bar: search · wordmark · account chip. */
function TopBar({ onSelectSymbol }: { onSelectSymbol?: (symbol: string) => void }) {
  return (
    <header
      style={{
        gridArea: "topbar",
        background: BAR_BG,
        borderBottom: `1px solid ${SEP}`,
        display: "flex",
        alignItems: "center",
        gap: 16,
        padding: "0 14px",
        minWidth: 0,
      }}
    >
      <SymbolSearch onSelectSymbol={onSelectSymbol} />

      <div
        style={{
          fontWeight: 800, fontSize: 16, letterSpacing: "0.02em",
          color: "var(--text)", flexShrink: 0,
        }}
      >
        Trade<span style={{ color: "var(--accent, #4f8cff)" }}>Pro</span>
      </div>

      <div style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: 14, minWidth: 0 }}>
        {/* No single NET LIQ / DAILY P&L here: it could only ever be ONE
            broker's value (different currencies can't be blended), so a lone
            top-bar number reads like a portfolio total and misleads. The
            per-broker KPI strip in the work-area shows each account honestly. */}
        <IbkrSessionControl />
        <AccountChip />
      </div>
    </header>
  );
}

/**
 * IBKR connection state and the pause switch, on every screen.
 *
 * IBKR allows one session per username. While TradePro holds it, a login to
 * the IBKR portal has no trading or market-data permissions; pausing releases
 * it. The switch was on the Harvest screen until that screen was retired, then
 * only inside the Options desk banner, where it could not be found on
 * 12 Dec 2026 when it was needed.
 */
function IbkrSessionControl() {
  const [paused, setPaused] = useState<boolean | null>(null);
  const [st, setSt] = useState<Awaited<ReturnType<typeof api.ibkrSessionStatus>> | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const mobile = useIsMobile();

  const refresh = () => {
    api.ibkrPauseState().then((p) => setPaused(!!p.paused)).catch(() => setPaused(null));
    api.ibkrSessionStatus().then(setSt).catch(() => setSt(null));
  };
  useEffect(() => {
    refresh();
    const id = window.setInterval(refresh, 60_000);
    return () => window.clearInterval(id);
  }, []);

  const toggle = async () => {
    setBusy(true);
    setErr(null);
    try {
      if (paused) await api.ibkrResume();
      else await api.ibkrPause("portal login");
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
      refresh();
    }
  };

  if (st && !st.enabled) return null;
  const unknown = paused === null || st === null;
  const failing = !paused && !!st && !st.authenticated;
  const tone = paused ? "var(--warn, #facc15)" : unknown ? "var(--text-dim)" : failing ? "var(--down, #ef4444)" : "var(--up, #22c55e)";
  const label = paused ? "IBKR paused" : unknown ? "IBKR: state unknown" : failing ? "IBKR not signed in" : "IBKR connected";
  const next = st?.nextAuthAttemptAtUtc ? new Date(st.nextAuthAttemptAtUtc).toLocaleTimeString() : null;
  const detail = err
    ? `The request failed: ${err}`
    : paused
      ? "TradePro is making no IBKR calls. The IBKR portal has the session. Resume when you have logged out."
      : failing
        ? `Last sign-in failed: ${st?.lastAuthFailure ?? st?.error ?? "no reason recorded"}`
          + (st?.consecutiveAuthFailures ? ` (${st.consecutiveAuthFailures} in a row)` : "")
          + (next ? `. Next attempt ${next}.` : "")
        : unknown
          ? "The server did not answer the status request."
          : "TradePro holds the IBKR session. Pause before logging in to the IBKR portal.";

  return (
    <div title={detail} style={{ display: "flex", alignItems: "center", gap: 8, flexShrink: 0, minWidth: 0 }}>
      <span style={{ fontSize: 11, fontWeight: 700, color: tone, whiteSpace: "nowrap" }}>
        ●{mobile ? "" : ` ${label}`}
      </span>
      <button
        onClick={toggle}
        disabled={busy || paused === null}
        style={{
          fontSize: 11, fontWeight: 700, padding: "4px 10px", borderRadius: 6,
          cursor: busy ? "wait" : "pointer", whiteSpace: "nowrap",
          border: `1px solid ${SEP}`, background: "#0a0e17", color: "var(--text)",
          opacity: busy || paused === null ? 0.6 : 1,
        }}
      >
        {busy ? "…" : paused ? "Resume IBKR" : "Pause IBKR"}
      </button>
    </div>
  );
}

function AccountChip() {
  return (
    <div
      title="Account"
      style={{
        display: "flex", alignItems: "center", gap: 8, flexShrink: 0,
        background: "#0a0e17", border: `1px solid ${SEP}`, borderRadius: 20,
        padding: "4px 10px 4px 4px",
      }}
    >
      <span
        style={{
          width: 26, height: 26, borderRadius: "50%", background: "var(--accent, #4f8cff)",
          color: "#0a0e17", display: "inline-flex", alignItems: "center",
          justifyContent: "center", fontWeight: 800, fontSize: 12,
        }}
      >
        TP
      </span>
      <span style={{ fontSize: 12, color: "var(--text-dim)" }}>Demo</span>
    </div>
  );
}

/** Left icon-nav rail (desktop). Active item: blue + left accent bar. */
function LeftRail({ active, onSelect }: { active: DeskView; onSelect: (v: DeskView) => void }) {
  const parked = useParkedViews();
  const nav = NAV.filter((n) => !(n.feed && n.view && parked.has(n.view)));
  return (
    <nav
      style={{
        gridArea: "rail",
        background: RAIL_BG,
        borderRight: `1px solid ${SEP}`,
        display: "flex",
        flexDirection: "column",
        alignItems: "stretch",
        paddingTop: 8,
      }}
    >
      {nav.map((n) => (
        <RailItem key={n.key} entry={n} active={active} onSelect={onSelect} />
      ))}
      <div style={{ marginTop: "auto", paddingBottom: 8 }}>
        <RailItem entry={SETTINGS} active={active} onSelect={onSelect} />
      </div>
    </nav>
  );
}

/** Shared visual for a rail/tab item; `accent` draws the desktop left bar. */
function navInner(entry: NavEntry, on: boolean, accent: boolean) {
  return (
    <div
      title={entry.title}
      style={{
        display: "flex", flexDirection: "column", alignItems: "center", gap: 2,
        padding: accent ? "10px 4px" : "8px 4px",
        flex: accent ? undefined : 1,
        borderLeft: accent ? `3px solid ${on ? "var(--accent, #4f8cff)" : "transparent"}` : undefined,
        color: on ? "var(--accent, #4f8cff)" : "var(--text-muted)",
        opacity: entry.view || entry.to ? 1 : 0.45,
        cursor: entry.view || entry.to ? "pointer" : "default",
        minWidth: 0,
      }}
    >
      <span style={{ fontSize: accent ? 18 : 17, lineHeight: 1 }}>{entry.icon}</span>
      <span style={{ fontSize: accent ? 9 : 8, textTransform: "uppercase", letterSpacing: "0.04em" }}>
        {entry.label}
      </span>
    </div>
  );
}

function RailItem({
  entry, active, onSelect,
}: { entry: NavEntry; active: DeskView; onSelect: (v: DeskView) => void }) {
  if (entry.view) {
    const on = entry.view === active;
    return (
      <button
        onClick={() => onSelect(entry.view!)}
        style={{ background: "transparent", border: "none", padding: 0, cursor: "pointer" }}
      >
        {navInner(entry, on, true)}
      </button>
    );
  }
  if (entry.to) {
    return (
      <NavLink to={entry.to} style={{ textDecoration: "none" }}>
        {({ isActive }) => navInner(entry, isActive, true)}
      </NavLink>
    );
  }
  // Disabled stub — render but don't navigate (no 404).
  return <div>{navInner(entry, false, true)}</div>;
}

/** Bottom tab bar (mobile). Same items, horizontal, fixed to viewport. */
function BottomTabBar({ active, onSelect }: { active: DeskView; onSelect: (v: DeskView) => void }) {
  const parked = useParkedViews();
  const items = [...NAV.filter((n) => !(n.feed && n.view && parked.has(n.view))), SETTINGS];
  return (
    <nav
      style={{
        position: "fixed", left: 0, right: 0, bottom: 0, zIndex: 20,
        background: BAR_BG, borderTop: `1px solid ${SEP}`,
        display: "flex", justifyContent: "space-around", alignItems: "stretch",
        paddingBottom: "env(safe-area-inset-bottom, 0px)",
      }}
    >
      {items.map((n) => (
        <TabItem key={n.key} entry={n} active={active} onSelect={onSelect} />
      ))}
    </nav>
  );
}

function TabItem({
  entry, active, onSelect,
}: { entry: NavEntry; active: DeskView; onSelect: (v: DeskView) => void }) {
  if (entry.view) {
    const on = entry.view === active;
    return (
      <button
        onClick={() => onSelect(entry.view!)}
        style={{ background: "transparent", border: "none", padding: 0, flex: 1, cursor: "pointer" }}
      >
        {navInner(entry, on, false)}
      </button>
    );
  }
  if (entry.to) {
    return (
      <NavLink to={entry.to} style={{ textDecoration: "none", flex: 1 }}>
        {({ isActive }) => navInner(entry, isActive, false)}
      </NavLink>
    );
  }
  return <div style={{ flex: 1 }}>{navInner(entry, false, false)}</div>;
}
