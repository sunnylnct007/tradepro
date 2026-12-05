import { useEffect, useState } from "react";

/** "TradePro was updated — reload" when this tab runs an older build.
 *
 *  5 Dec 2026: the owner reported the options screen "still broken" from a
 *  tab opened before the night's deploys; the fixes were live, the tab was
 *  not. A single-page app never re-fetches its own code, so an open tab can
 *  show a screen that no longer exists, indefinitely. This polls
 *  /version.json (no-store) every 5 minutes and on tab focus, and says so
 *  when the deployed build differs from the one running. Silent when current,
 *  and silent when the file cannot be read (dev server, network blip): a
 *  failed check is not evidence of a new build. */
const POLL_MS = 5 * 60 * 1000;

export function StaleBuildBanner() {
  const [deployed, setDeployed] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    const check = async () => {
      try {
        const r = await fetch(`/version.json?t=${Date.now()}`, { cache: "no-store" });
        if (!r.ok) return;
        const j = await r.json();
        if (alive && typeof j?.build === "string") setDeployed(j.build);
      } catch { /* not evidence of anything — stay silent */ }
    };
    check();
    const id = window.setInterval(check, POLL_MS);
    const onFocus = () => { if (document.visibilityState === "visible") check(); };
    document.addEventListener("visibilitychange", onFocus);
    return () => { alive = false; window.clearInterval(id); document.removeEventListener("visibilitychange", onFocus); };
  }, []);

  if (!deployed || deployed === __BUILD_ID__) return null;
  return (
    <div role="status" style={{
      margin: "8px 0", padding: "8px 12px", borderRadius: 6, fontSize: 13,
      border: "1px solid #d29922", background: "#d2992214", color: "#d29922",
      display: "flex", gap: 12, alignItems: "center",
    }}>
      <b>TradePro was updated — this tab is running the previous version.</b>
      <span>Screens may show things that have since been fixed or removed.</span>
      <button onClick={() => window.location.reload()} style={{
        marginLeft: "auto", padding: "4px 12px", borderRadius: 4, cursor: "pointer",
        border: "1px solid #d29922", background: "transparent", color: "#d29922", fontWeight: 600,
      }}>Reload</button>
    </div>
  );
}
