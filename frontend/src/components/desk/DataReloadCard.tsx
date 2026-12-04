/**
 * DataReloadCard — reload or backfill the bar store for a date range.
 *
 * Owner, 4 Dec 2026: "we shd have button available that can help reload/load
 * data for a range when needed". Starts a one-off harvester run on AWS
 * (Fargate) through POST /api/data/reload — no laptop, no AWS login. IBKR only:
 * a gap is reported, never filled from Yahoo. One reload at a time, so a long
 * backfill cannot crowd out the scheduled harvests.
 */
import { useCallback, useEffect, useState } from "react";
import { api, type DataReloadRun } from "../../api/client";

const box: React.CSSProperties = {
  border: "1px solid var(--border)", borderRadius: 6, padding: "10px 12px", margin: "10px 0",
  background: "var(--panel)", fontSize: 12,
};
const inp: React.CSSProperties = {
  background: "var(--bg)", color: "var(--text)", border: "1px solid var(--border)",
  borderRadius: 4, padding: "3px 6px", fontSize: 12,
};

function ago(iso: string | null): string {
  if (!iso) return "—";
  const m = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  return m < 60 ? `${m} min ago` : `${(m / 60).toFixed(1)} h ago`;
}

export function DataReloadCard() {
  const today = new Date().toISOString().slice(0, 10);
  const [open, setOpen] = useState(false);
  const [res, setRes] = useState("5m");
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState(today);
  const [symbols, setSymbols] = useState("");
  const [runs, setRuns] = useState<DataReloadRun[]>([]);
  const [msg, setMsg] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const r = await api.dataReloads();
      if (r.ok) setRuns(r.runs);
      else setMsg({ tone: "bad", text: r.error ?? "could not read reloads" });
    } catch (e) {
      setMsg({ tone: "bad", text: String(e).slice(0, 200) });
    }
  }, []);

  useEffect(() => {
    if (!open) return;
    load();
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  }, [open, load]);

  const running = runs.filter((r) => r.status !== "STOPPED");

  async function start() {
    setBusy(true);
    setMsg(null);
    try {
      const r = await api.startDataReload({ resolution: res, from, to, symbols: symbols.trim() || undefined });
      if (r.ok) setMsg({ tone: "ok", text: "Started on AWS. Progress shows below; a long range can take hours." });
      else setMsg({ tone: "bad", text: r.error ?? "refused" });
    } catch (e) {
      // the API answers 400/409 with a reason in the body
      const t = String(e);
      const m = t.match(/"error":"([^"]+)"/);
      setMsg({ tone: "bad", text: m ? m[1] : t.slice(0, 200) });
    } finally {
      setBusy(false);
      load();
    }
  }

  return (
    <div style={box}>
      <div style={{ display: "flex", alignItems: "center", gap: 10, cursor: "pointer" }} onClick={() => setOpen(!open)}>
        <b>↻ Reload data for a range</b>
        <span style={{ color: "var(--text-dim)" }}>
          backfill or repair the bar store on AWS · IBKR only{running.length ? ` · 1 running` : ""}
        </span>
        <span style={{ marginLeft: "auto", color: "var(--text-dim)" }}>{open ? "▲" : "▼"}</span>
      </div>
      {open && (
        <div style={{ marginTop: 10 }}>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <label>Bars{" "}
              <select style={inp} value={res} onChange={(e) => setRes(e.target.value)}>
                <option value="5m">5-minute</option>
                <option value="1d">daily</option>
              </select>
            </label>
            <label>From <input style={inp} type="date" value={from} max={to} onChange={(e) => setFrom(e.target.value)} /></label>
            <label>To <input style={inp} type="date" value={to} max={today} onChange={(e) => setTo(e.target.value)} /></label>
            <input style={{ ...inp, minWidth: 260, flex: 1 }} placeholder="Symbols, comma-separated (blank = the harvest list)"
              value={symbols} onChange={(e) => setSymbols(e.target.value)} />
            <button disabled={busy || running.length > 0} onClick={start}
              title={running.length ? "One reload at a time — wait for the running one, or stop it" : "Start the reload on AWS"}>
              {busy ? "Starting…" : "Start reload"}
            </button>
          </div>
          <div style={{ color: "var(--text-dim)", marginTop: 6 }}>
            5-minute bars go back to 2016. Blank symbols = every harvested name, which is a long run for a wide range.
            Existing bars for the range are merged, not lost.
          </div>
          {msg && <div style={{ marginTop: 6, color: msg.tone === "ok" ? "var(--up)" : "var(--down)" }}>{msg.text}</div>}
          <table style={{ width: "100%", marginTop: 10, borderCollapse: "collapse" }}>
            <thead>
              <tr style={{ textAlign: "left", color: "var(--text-dim)" }}>
                <th>Started</th><th>Bars</th><th>Range</th><th>Symbols</th><th>Result</th><th />
              </tr>
            </thead>
            <tbody>
              {runs.length === 0 && (
                <tr><td colSpan={6} style={{ color: "var(--text-dim)", padding: "4px 0" }}>
                  No reloads in the last hour (AWS keeps finished runs for about an hour).
                </td></tr>
              )}
              {runs.map((r) => (
                <tr key={r.id} title={`${r.log}${r.stoppedReason ? `\n${r.stoppedReason}` : ""}`}>
                  <td>{ago(r.startedAt)}</td>
                  <td>{r.resolution}</td>
                  <td>{r.from} → {r.to}</td>
                  <td style={{ maxWidth: 260, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.symbols}</td>
                  <td style={{ color: r.outcome === "complete" ? "var(--up)" : r.outcome === "running" ? "var(--warn)" : "var(--down)" }}>
                    {r.outcome}{r.status !== "STOPPED" ? ` (${r.status.toLowerCase()})` : ""}
                  </td>
                  <td>{r.status !== "STOPPED" && (
                    <button onClick={async () => { await api.stopDataReload(r.id); load(); }}>Stop</button>
                  )}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
