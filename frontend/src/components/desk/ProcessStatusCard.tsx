import { useEffect, useState } from "react";
import { api } from "../../api/client";

/**
 * Status of every process, one row each (owner, 22 Dec 2026: "we shd have
 * status of proces"). The run log below is a stream of events; this is the
 * answer to "is each process all right": its last run, where it ran, what it
 * said, when it last ran clean and how many runs in 24 hours did not.
 * Rows that are not ok come first. A process that stopped writing is absent
 * here, not red: the stale banner on the run log covers absence.
 */
type Row = Awaited<ReturnType<typeof api.processStatus>>["rows"][number];

const COLOR: Record<string, string> = { ok: "#3fb950", fail: "#f85149", partial: "#d29922", warn: "#d29922", degraded: "#d29922", stale: "#d29922" };

function ago(iso: string | null): string {
  if (!iso) return "never in the window";
  const h = (Date.now() - new Date(iso).getTime()) / 3.6e6;
  if (h < 1) return `${Math.max(1, Math.round(h * 60))} min ago`;
  if (h < 48) return `${Math.round(h)} h ago`;
  return `${Math.round(h / 24)} d ago`;
}

function host(machine: string): string {
  if (machine.startsWith("fargate")) return "nightly host";
  if (machine.startsWith("lambda")) return "Lambda";
  if (machine.endsWith(".local")) return "Mac";
  return machine || "unknown";
}

export function ProcessStatusCard() {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  useEffect(() => {
    const load = () => api.processStatus(7).then((d) => { setRows(d.rows); setErr(null); })
      .catch((e) => setErr(String(e?.message || e)));
    load();
    const t = setInterval(load, 120_000);
    return () => clearInterval(t);
  }, []);

  const bad = (rows ?? []).filter((r) => r.status !== "ok");
  const shown = all ? rows ?? [] : bad;
  const th: React.CSSProperties = { textAlign: "left", padding: "4px 8px", fontSize: 10, color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: ".05em", borderBottom: "1px solid var(--border)", whiteSpace: "nowrap" };
  const td: React.CSSProperties = { padding: "4px 8px", fontSize: 11.5, borderTop: "1px solid #11161f", verticalAlign: "top" };

  return (
    <div style={{ border: "1px solid var(--border)", borderRadius: 8, background: "rgba(255,255,255,0.02)", overflow: "hidden" }}>
      <div style={{ display: "flex", alignItems: "center", gap: 10, padding: "6px 10px", borderBottom: "1px solid #1b2233" }}>
        <span style={{ fontWeight: 600, fontSize: 13 }}>Process status</span>
        {rows && (
          <span style={{ fontSize: 12, color: bad.length ? COLOR.fail : COLOR.ok }}>
            {bad.length ? `${bad.length} of ${rows.length} not ok on their last run` : `all ${rows.length} ok on their last run`}
          </span>
        )}
        <button onClick={() => setAll((v) => !v)}
          style={{ marginLeft: "auto", fontSize: 11, padding: "2px 8px", borderRadius: 5, cursor: "pointer", border: "1px solid #1b2233", background: "rgba(255,255,255,0.03)", color: "var(--text-dim)" }}>
          {all ? "show only not ok" : "show all"}
        </button>
      </div>
      {err && <div style={{ padding: "8px 10px", fontSize: 12, color: COLOR.fail }}>Process status could not be read: {err}</div>}
      {!err && !rows && <div style={{ padding: "8px 10px", fontSize: 12, color: "var(--text-muted)" }}>Loading…</div>}
      {rows && shown.length === 0 && <div style={{ padding: "8px 10px", fontSize: 12, color: "var(--text-muted)" }}>Nothing to show: every process ran clean last time.</div>}
      {rows && shown.length > 0 && (
        <div style={{ maxHeight: 460, overflow: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse" }}>
            <thead><tr>
              <th style={th}>Status</th><th style={th}>Process</th><th style={th}>Runs on</th><th style={th}>Last run</th>
              <th style={th}>Last clean run</th><th style={th}>Not ok in 24 h</th><th style={th}>What it said</th>
            </tr></thead>
            <tbody>
              {shown.map((r) => (
                <tr key={`${r.process}|${r.machine}|${r.kind}`}>
                  <td style={{ ...td, fontWeight: 700, color: COLOR[r.status] ?? "var(--text)", textTransform: "uppercase", fontSize: 10.5 }}>{r.status}</td>
                  <td style={{ ...td, fontFamily: "monospace" }}>{r.process}<span style={{ color: "var(--text-muted)" }}> · {r.kind}</span></td>
                  <td style={td}>{host(r.machine)}</td>
                  <td style={{ ...td, whiteSpace: "nowrap" }} title={r.last_run_utc}>{ago(r.last_run_utc)}</td>
                  <td style={{ ...td, whiteSpace: "nowrap" }} title={r.last_ok_utc ?? ""}>{r.status === "ok" ? "this run" : ago(r.last_ok_utc)}</td>
                  <td style={td}>{r.not_ok_24h} of {r.runs_24h}</td>
                  <td style={{ ...td, color: "var(--text-dim)" }}>{[r.error, r.summary].filter(Boolean).join(" · ") || "no message"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
