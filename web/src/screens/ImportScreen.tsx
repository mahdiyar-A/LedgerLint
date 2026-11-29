import { useRef, useState, useEffect } from "react";
import { api } from "../api";
import { useSession } from "../context";
import { bytes, int, shortHash } from "../format";
import { Empty } from "../components/ui";

const CLASSES = ["data", "header", "blank", "total", "title"];

export default function ImportScreen() {
  const { view, run, busy, goto } = useSession();
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [settings, setSettings] = useState({
    period_start: view.settings.period_start ?? "",
    period_end: view.settings.period_end ?? "",
    currency: view.settings.currency ?? "CAD",
    entity: view.settings.entity ?? "",
  });
  useEffect(() => {
    setSettings({
      period_start: view.settings.period_start ?? "",
      period_end: view.settings.period_end ?? "",
      currency: view.settings.currency ?? "CAD",
      entity: view.settings.entity ?? "",
    });
  }, [view.settings]);

  const add = (list: FileList | null) => {
    const files = list ? Array.from(list) : [];
    if (!files.length) return;
    run(`Reading ${files.length} file${files.length === 1 ? "" : "s"} and classifying rows…`, (t) => api.uploadFiles(t, files));
  };
  const committed = !["empty", "uploaded"].includes(view.stage);

  return (
    <div>
      <div className="screen-title">
        <div>
          <div className="eyebrow">Step 1</div>
          <h2>Import</h2>
          <p className="muted" style={{ margin: 0 }}>Raw files are hashed and never modified. Every row is classified so it can be accounted for later.</p>
        </div>
        {view.files.length > 0 && (
          <button className="btn-primary" onClick={() => goto("mapping")}>Continue to mapping →</button>
        )}
      </div>

      {committed && (
        <div className="callout" style={{ marginBottom: 16 }}>
          Mapping is already committed. Adding or removing files invalidates the inspection, investigations and approvals downstream.
        </div>
      )}

      <div
        className={`dropzone ${over ? "over" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); add(e.dataTransfer.files); }}
      >
        <input ref={input} className="hidden-input" type="file" multiple accept=".csv,.xlsx" id="add-files"
          onChange={(e) => { add(e.target.files); e.target.value = ""; }} />
        <p style={{ margin: "0 0 8px" }}>Drop CSV or XLSX exports here, or</p>
        <button className="btn-ghost" onClick={() => input.current?.click()} disabled={!!busy}>Add more files</button>
        <p className="small muted" style={{ margin: "8px 0 0" }}>Synthetic data only. Nothing is stored on the server.</p>
      </div>

      <section className="section">
        <div className="section-head"><h3>Files</h3><span className="muted small">{view.files.length} uploaded</span></div>
        {view.files.length === 0 ? (
          <Empty title="No files yet">
            <p>Upload a chart of accounts, general ledger, trial balance, bank statement, vendor list or bills export to begin.</p>
          </Empty>
        ) : (
          <div className="stack">
            {view.files.map((f) => (
              <div className="card" key={f.file_id}>
                <div className="row-between">
                  <div>
                    <h4 style={{ margin: 0 }}>{f.name}</h4>
                    <div className="small muted">
                      {f.kind.toUpperCase()} · {bytes(f.size)} · SHA-256 <code title={f.sha256}>{shortHash(f.sha256, 12)}</code>
                    </div>
                  </div>
                  <button className="btn-danger btn-sm" disabled={!!busy}
                    onClick={() => window.confirm(`Remove ${f.name} from this session?`) &&
                      run(`Removing ${f.name}…`, (t) => api.removeFile(t, f.file_id))}>
                    Remove file
                  </button>
                </div>
                <div className="table-wrap" style={{ marginTop: 12 }}>
                  <table className="table-compact">
                    <thead>
                      <tr>
                        <th>Sheet</th><th className="num">Rows</th><th className="num">Header row</th>
                        {CLASSES.map((c) => <th className="num" key={c}>{c}</th>)}
                        <th>Intake notes</th>
                      </tr>
                    </thead>
                    <tbody>
                      {f.sheets.map((s) => (
                        <tr key={s.sheet_id}>
                          <td><strong>{s.name}</strong><div className="small muted mono">{s.sheet_id}</div></td>
                          <td className="num">{int(s.n_rows)}</td>
                          <td className="num">{s.header_row + 1}</td>
                          {CLASSES.map((c) => <td className="num" key={c}>{int(s.row_classes?.[c] ?? 0)}</td>)}
                          <td className="wrap-cell">
                            {s.notes.length === 0 && s.duplicate_headers.length === 0 && <span className="muted">none</span>}
                            {s.duplicate_headers.length > 0 && (
                              <div className="small"><span className="badge b-amber">duplicate headers</span> {s.duplicate_headers.join(", ")}</div>
                            )}
                            {s.notes.slice(0, 6).map((n, i) => (
                              <div className="small" key={i}>
                                <code>{n.code}</code> row {n.row + 1}{n.col >= 0 ? `, col ${n.col + 1}` : ""}: {n.message}
                              </div>
                            ))}
                            {s.notes.length > 6 && <div className="small muted">+{s.notes.length - 6} more</div>}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="section">
        <div className="section-head"><h3>Session settings</h3><span className="small muted">Used by period and currency checks</span></div>
        <form className="card row" style={{ alignItems: "flex-end" }}
          onSubmit={(e) => {
            e.preventDefault();
            run("Saving settings…", (t) => api.settings(t, {
              period_start: settings.period_start || null,
              period_end: settings.period_end || null,
              currency: settings.currency,
              entity: settings.entity,
              ai_consent: view.ai.consent,
            }));
          }}>
          <label className="field">Period start<input type="date" value={settings.period_start} onChange={(e) => setSettings({ ...settings, period_start: e.target.value })} /></label>
          <label className="field">Period end<input type="date" value={settings.period_end} onChange={(e) => setSettings({ ...settings, period_end: e.target.value })} /></label>
          <label className="field">Currency
            <select value={settings.currency} onChange={(e) => setSettings({ ...settings, currency: e.target.value })}>
              {["CAD", "USD", "EUR", "GBP"].map((c) => <option key={c}>{c}</option>)}
              {!["CAD", "USD", "EUR", "GBP"].includes(settings.currency) && <option>{settings.currency}</option>}
            </select>
          </label>
          <label className="field">Entity<input type="text" value={settings.entity} onChange={(e) => setSettings({ ...settings, entity: e.target.value })} placeholder="Company name" /></label>
          <button type="submit" className="btn-ghost" disabled={!!busy}>Save settings</button>
        </form>
      </section>
    </div>
  );
}
