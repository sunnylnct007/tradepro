/**
 * Is the live book inside the owner's short-put limits? One answer, read by
 * every screen that suggests selling a put. A WARNING, not a block (owner,
 * 7 Dec 2026: "more of just a warning which we can always override").
 *
 * Owner's limits (build pack, 13 Nov 2026): total put strike value at most 50%
 * of net liquidation, 20% per sector, 10% per name. The live-risk job checks
 * the LIVE book against them and publishes `put_limits` in the live-book-risk
 * artifact. `allowed` means "inside every limit".
 *
 * NEVER SILENT: no artifact, no `put_limits`, or data older than 36 hours all
 * show the warning, saying the limits could not be checked. A put list must
 * never look clear because the check could not run.
 */
import { useEffect, useState } from "react";

import { api } from "../../api/client";

export type PutLimit = { allowed: boolean; detail: string; ageHours: number | null; loading: boolean };

export function usePutLimit(): PutLimit {
  const [state, setState] = useState<PutLimit>({ allowed: false, detail: "checking the put limit…", ageHours: null, loading: true });
  useEffect(() => {
    let alive = true;
    api.todaySetupsArtifact("live-book-risk")
      .then((r) => {
        if (!alive) return;
        const a: any = r?.artifact ?? {};
        const lim = a.put_limits;
        const asOf = a.as_of_utc ?? r?.asOfUtc;
        const ageHours = asOf ? (Date.now() - new Date(asOf).getTime()) / 3600_000 : null;
        if (!lim) {
          setState({ allowed: false, loading: false, ageHours: null,
            detail: "your short-put limits have not been checked against the live book yet, so whether a new put fits is unknown" });
        } else if (ageHours == null || ageHours > 36) {
          setState({ allowed: false, loading: false, ageHours,
            detail: `the last check of your short-put limits is ${ageHours == null ? "of unknown age" : `${Math.round(ageHours)} h old`}, so whether a new put fits is unknown until it runs again` });
        } else {
          setState({ allowed: !!lim.new_puts_allowed, loading: false, ageHours, detail: String(lim.detail || "") });
        }
      })
      .catch(() => alive && setState({ allowed: false, loading: false, ageHours: null,
        detail: "the live book could not be read, so your short-put limits could not be checked" }));
    return () => { alive = false; };
  }, []);
  return state;
}

export function PutLimitBanner({ limit }: { limit: PutLimit }) {
  if (limit.loading || limit.allowed) return null;
  return (
    <div style={{ margin: "8px 0", padding: "8px 10px", borderRadius: 6, fontSize: 12.5, lineHeight: 1.5,
      border: "1px solid rgba(210,153,34,0.45)", background: "rgba(210,153,34,0.08)" }}>
      <b style={{ color: "#d29922" }}>Live account — put limit warning.</b> {limit.detail}
      {limit.ageHours != null && <span style={{ color: "var(--text-muted)" }}> · checked {Math.round(limit.ageHours)} h ago</span>}
      <div style={{ marginTop: 3 }}>A warning, not a block: a new put is yours to judge against these limits.</div>
    </div>
  );
}

/** Hours since `iso`, counting WEEKDAY hours only (UTC). A board published
 *  Friday evening is not stale on Sunday: nothing has traded since. Same clock
 *  the desk check uses for its staleness lines. */
export function weekdayHoursSince(iso?: string | null): number | null {
  if (!iso) return null;
  const start = new Date(iso).getTime();
  if (Number.isNaN(start)) return null;
  let t = start, hours = 0;
  const end = Date.now();
  while (t < end) {
    const step = Math.min(3600_000, end - t);
    const d = new Date(t).getUTCDay();
    if (d !== 0 && d !== 6) hours += step / 3600_000;
    t += step;
  }
  return hours;
}
