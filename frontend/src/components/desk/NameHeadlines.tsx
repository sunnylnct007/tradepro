/**
 * Headlines for one name, with the local model's score beside each
 * (NEWS_IBKR_V1). IBKR headlines are the ones stored by the Gateway reads;
 * Finnhub's fill the hours between reads.
 *
 * The scores are INFORMATION ONLY (owner, 23 Dec 2026): not tested against
 * later price moves, read by no rule and no order path. The panel says so.
 *
 * Insider share filings are dropped and a repeated headline is shown once.
 * These two rules mirror `headline_scores.py` (is_insider_filing,
 * headline_key, feed_id); change them there and here together.
 */
import { useCallback, useState } from "react";
import { api } from "../../api/client";

type Score = { id: string; sentiment: number | null; direction: string | null; about: string | null; model: string };
type Row = { id: string; headline: string; at: string | null; source: string; feed: "IBKR" | "Finnhub"; repeats: number; score?: Score };

const INSIDER = /\b(Registers|Acquires|Surrenders|Gifts)\s+\d[\d,.]*[KMB]?\s+Of\b/i;
export const isInsiderFiling = (t: string) => INSIDER.test(t);
export const headlineKey = (t: string) =>
  t.trim().replace(/^\*+/, "").trim().replace(/\s+--\s+[\w .&']{2,40}$/, "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();

async function feedId(title: string): Promise<string> {
  const buf = await crypto.subtle.digest("SHA-1", new TextEncoder().encode(headlineKey(title)));
  return "FH$" + [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("").slice(0, 16);
}

/** Drop filings, fold repeats (first copy kept), newest first. */
export function tidy(rows: Row[]): { rows: Row[]; filings: number } {
  const seen = new Map<string, Row>();
  let filings = 0;
  for (const r of rows) {
    if (isInsiderFiling(r.headline)) { filings += 1; continue; }
    const k = headlineKey(r.headline);
    if (!k) continue;
    const had = seen.get(k);
    if (had) had.repeats += 1; else seen.set(k, { ...r, repeats: 1 });
  }
  return { rows: [...seen.values()].sort((a, b) => (b.at ?? "").localeCompare(a.at ?? "")), filings };
}

const tone = (s: number) => (s >= 0.2 ? "#3fb950" : s <= -0.2 ? "#f85149" : "var(--text-muted)");

export function NameHeadlines() {
  const [sym, setSym] = useState("");
  const [shown, setShown] = useState<string | null>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const [notes, setNotes] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async (raw: string) => {
    const s = raw.trim().toUpperCase();
    if (!s) return;
    setBusy(true);
    const said: string[] = [];
    try {
      const [ib, fh, sc] = await Promise.allSettled([api.ibkrNewsFor(s), api.finnhubCompanyNews(s), api.ibkrNewsScores(s)]);
      const all: Row[] = [];
      if (ib.status === "fulfilled" && ib.value.ok) {
        for (const i of ib.value.items) if (i.id) all.push({ id: i.id, headline: i.headline, at: i.publishedAt, source: i.provider ?? i.sourceCode ?? "IBKR", feed: "IBKR", repeats: 1 });
        if (ib.value.readAtUtc) said.push(`IBKR headlines as read ${new Date(ib.value.readAtUtc).toLocaleString()}`);
      } else {
        said.push(`IBKR headlines could not be read: ${ib.status === "fulfilled" ? ib.value.reason ?? "no reason given" : String(ib.reason)}`);
      }
      if (fh.status === "fulfilled" && !fh.value.error) {
        for (const i of fh.value.items) {
          if (!i.headline) continue;
          all.push({ id: await feedId(i.headline), headline: i.headline, at: i.datetime ? new Date(i.datetime * 1000).toISOString() : null,
                     source: i.source ?? "Finnhub", feed: "Finnhub", repeats: 1 });
        }
      } else {
        said.push(`Finnhub headlines could not be read: ${fh.status === "fulfilled" ? fh.value.error : String(fh.reason)}`);
      }
      const scores = new Map<string, Score>();
      if (sc.status === "fulfilled" && sc.value.ok) for (const x of sc.value.items) scores.set(x.id, x);
      else said.push("Scores could not be read; headlines are shown without them");
      const t = tidy(all);
      if (t.filings) said.push(`${t.filings} insider filing${t.filings === 1 ? "" : "s"} not shown`);
      setRows(t.rows.slice(0, 40).map((r) => ({ ...r, score: scores.get(r.id) })));
      setShown(s);
    } finally {
      setNotes(said);
      setBusy(false);
    }
  }, []);

  return (
    <div style={{ borderTop: "1px solid #1b2233", paddingTop: 8, marginTop: 8 }}>
      <div style={{ fontSize: 11, color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.05em", marginBottom: 4 }}>
        Headlines for a name
      </div>
      <form onSubmit={(e) => { e.preventDefault(); void load(sym); }} style={{ display: "flex", gap: 6, marginBottom: 6 }}>
        <input value={sym} onChange={(e) => setSym(e.target.value)} placeholder="Ticker" aria-label="Ticker"
          style={{ flex: 1, minWidth: 0, fontSize: 12, padding: "3px 6px", background: "#0d1117", border: "1px solid #2a3550", borderRadius: 4, color: "inherit" }} />
        <button type="submit" disabled={busy || !sym.trim()}
          style={{ fontSize: 11, padding: "2px 8px", borderRadius: 4, border: "1px solid #2a3550", background: "#141b2b", color: "#6ea3ff", cursor: "pointer" }}>
          {busy ? "Reading…" : "Show"}
        </button>
      </form>
      {shown && (
        <div style={{ fontSize: 10, color: "var(--text-muted)", marginBottom: 6, lineHeight: 1.4 }}>
          {shown}: {rows.length} headline{rows.length === 1 ? "" : "s"}. The score (−1 to +1) is a local model's reading, for
          information only: it has not been tested against later price moves and no rule or order uses it.
          {notes.map((n) => <div key={n}>{n}</div>)}
        </div>
      )}
      {!shown && notes.map((n) => <div key={n} style={{ fontSize: 11, color: "#d29922" }}>{n}</div>)}
      <div style={{ maxHeight: 360, overflowY: "auto" }}>
        {rows.map((r) => (
          <div key={r.id} style={{ display: "flex", gap: 6, padding: "4px 0", borderTop: "1px solid #141b2b", fontSize: 11, lineHeight: 1.35 }}>
            <span title={r.score ? `${r.score.direction ?? ""}; about: ${r.score.about ?? ""}; model ${r.score.model}` : "not scored yet"}
              style={{ flex: "0 0 34px", textAlign: "right", fontVariantNumeric: "tabular-nums",
                       color: r.score?.sentiment != null ? tone(r.score.sentiment) : "var(--text-muted)" }}>
              {r.score?.sentiment != null ? `${r.score.sentiment > 0 ? "+" : ""}${r.score.sentiment.toFixed(1)}` : "–"}
            </span>
            <span style={{ flex: 1, minWidth: 0 }}>
              <span style={{ color: "var(--text-dim)" }}>{r.headline}</span>
              <span style={{ display: "block", fontSize: 10, color: "var(--text-muted)" }}>
                {r.feed} · {r.source}{r.at ? ` · ${new Date(r.at).toLocaleString()}` : ""}{r.repeats > 1 ? ` · ${r.repeats} copies` : ""}
              </span>
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
