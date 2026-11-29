import { useEffect, useMemo, useRef, useState } from "react";
import { api, downloadBase64Zip } from "../api";
import { useSession } from "../context";
import type { CustomColumnRule, CustomOp, CustomRecipe, ExportManifest, ExportReadiness, ExportTarget } from "../types";
import { Empty, KV, StatusChip } from "../components/ui";
import { display, ts } from "../format";

const QBO_DATE_FORMATS = ["DD/MM/YYYY", "MM/DD/YYYY", "YYYY-MM-DD"];
const OPS: CustomOp[] = ["field", "constant", "date", "amount", "concat", "enum", "blank"];
const SOURCE_FIELDS = ["journal_id", "line_id", "date", "account_id", "account_name", "debit", "credit", "amount", "description", "party", "currency"];

function Readiness({ r }: { r: ExportReadiness | undefined }) {
  if (!r) return <StatusChip s="unavailable" label="readiness unknown" />;
  return (
    <div className="stack" style={{ gap: 6 }}>
      <div className="row" style={{ gap: 6 }}><StatusChip s={r.status} label={r.status.replace("_", " ")} /><span className="small">{r.label}</span></div>
      {r.blockers.length > 0 && <div className="callout callout-red small"><strong>Blockers</strong><ul>{r.blockers.map((b, i) => <li key={i}>{b}</li>)}</ul></div>}
      {r.warnings.length > 0 && <div className="callout small"><strong>Warnings</strong><ul>{r.warnings.map((b, i) => <li key={i}>{b}</li>)}</ul></div>}
    </div>
  );
}

function ExportButtons({ target, onDone }: { target: ExportTarget; onDone: (m: { filename: string; manifest: ExportManifest; mode: string }) => void }) {
  const { view, run, busy } = useSession();
  const r = view.export_readiness[target];
  const go = async (mode: "ready" | "draft") => {
    const env = await run(`Building ${mode === "draft" ? "DRAFT " : ""}${target} export, re-parsing output and reconciling…`, (t) => api.exportZip(t, target, mode));
    if (env) {
      downloadBase64Zip(env.zip_b64, env.filename);
      onDone({ filename: env.filename, manifest: env.manifest, mode });
    }
  };
  const readyOk = r?.status === "ready";
  return (
    <div className="row">
      <button className="btn-primary" disabled={!!busy || !readyOk} onClick={() => go("ready")}
        title={readyOk ? undefined : r?.blockers.length ? `Blocked: ${r.blockers.join("; ")}` : "Not ready"}>
        Download ready ZIP
      </button>
      <button className="btn-ghost" disabled={!!busy || r?.status === "unavailable"} onClick={() => go("draft")}>
        <span className="draft-stamp">DRAFT</span> Download draft ZIP
      </button>
    </div>
  );
}

function QboCard({ onDone }: { onDone: Parameters<typeof ExportButtons>[0]["onDone"] }) {
  const { view, run, busy } = useSession();
  const q = view.qbo;
  const [edits, setEdits] = useState<Record<string, { type: string; detail: string }>>({});
  useEffect(() => setEdits({}), [q]);
  const typeMap = useMemo(() => new Map((q?.type_options ?? []).map((t) => [t.type, t.details])), [q]);
  if (!q) return <div className="card"><h3>QuickBooks Online Canada</h3><p className="muted">Available after the mapping is committed.</p></div>;
  return (
    <div className="card stack">
      <div>
        <div className="eyebrow">Destination 1</div>
        <h3>QuickBooks Online Canada</h3>
        <div className="row" style={{ gap: 6 }}>
          <span className="badge b-amber">documentation-validated; external import not tested</span>
        </div>
        <p className="small" style={{ marginTop: 8 }}><strong>Import lists before transactions; use a test company / backup first.</strong> Independent tool, not affiliated with Intuit.</p>
      </div>
      <Readiness r={view.export_readiness.qbo} />
      <label className="field">Date format in CSV
        <select value={q.date_format} disabled={!!busy}
          onChange={(e) => run("Updating QBO date format…", (t) => api.qbo(t, { date_format: e.target.value }))}>
          {[...new Set([q.date_format, ...QBO_DATE_FORMATS])].map((d) => <option key={d}>{d}</option>)}
        </select>
      </label>
      <details open={q.accounts.some((a) => a.provenance === "missing")}>
        <summary>Account types &amp; detail types ({q.accounts.length}; {q.accounts.filter((a) => a.provenance === "missing").length} missing)</summary>
        <div className="table-wrap" style={{ marginTop: 8, maxHeight: 380 }}>
          <table className="table-compact">
            <thead><tr><th>Account</th><th>Type</th><th>Detail type</th><th>Provenance</th></tr></thead>
            <tbody>
              {q.accounts.map((a) => {
                const e = edits[a.account_id];
                const type = e?.type ?? a.type ?? "";
                const detail = e?.detail ?? a.detail ?? "";
                return (
                  <tr key={a.account_id}>
                    <td><code>{a.account_id}</code> {a.full_name || a.name}</td>
                    <td>
                      <select aria-label={`Type for ${a.account_id}`} value={type}
                        onChange={(ev) => setEdits({ ...edits, [a.account_id]: { type: ev.target.value, detail: (typeMap.get(ev.target.value) ?? [])[0] ?? "" } })}>
                        <option value="">— choose —</option>
                        {q.type_options.map((t) => <option key={t.type}>{t.type}</option>)}
                      </select>
                    </td>
                    <td>
                      <select aria-label={`Detail type for ${a.account_id}`} value={detail}
                        onChange={(ev) => setEdits({ ...edits, [a.account_id]: { type, detail: ev.target.value } })}>
                        <option value="">— choose —</option>
                        {(typeMap.get(type) ?? []).map((d) => <option key={d}>{d}</option>)}
                        {detail && !(typeMap.get(type) ?? []).includes(detail) && <option>{detail}</option>}
                      </select>
                    </td>
                    <td><StatusChip s={e ? "proposed" : a.provenance === "missing" ? "failed" : a.provenance === "user" ? "applied" : "passed"}
                      label={e ? "edited (unsaved)" : a.provenance.replace(/_/g, " ")} /></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <div className="row" style={{ marginTop: 8 }}>
          <button className="btn-sm" disabled={!!busy || Object.keys(edits).length === 0}
            onClick={() => run(`Saving ${Object.keys(edits).length} account type override(s)…`, (t) => api.qbo(t, { account_overrides: edits }))}>
            Save account types ({Object.keys(edits).length})
          </button>
          {Object.keys(edits).length > 0 && <button className="btn-link" onClick={() => setEdits({})}>Discard</button>}
        </div>
      </details>
      <ExportButtons target="qbo" onDone={onDone} />
    </div>
  );
}

function argInputs(rule: CustomColumnRule, set: (r: CustomColumnRule) => void) {
  const a = rule.args ?? {};
  const setArg = (k: string, v: unknown) => set({ ...rule, args: { ...a, [k]: v } });
  const fieldSelect = (k = "field") => (
    <select aria-label="Source field" value={String(a[k] ?? "")} onChange={(e) => setArg(k, e.target.value)}>
      <option value="">— field —</option>
      {SOURCE_FIELDS.map((f) => <option key={f}>{f}</option>)}
    </select>
  );
  switch (rule.op) {
    case "field": return fieldSelect();
    case "constant":
      return (
        <span className="row" style={{ gap: 6 }}>
          <input type="text" aria-label="Constant value" value={String(a.value ?? "")} onChange={(e) => setArg("value", e.target.value)} />
          <label className="toggle small"><input type="checkbox" checked={!!rule.confirmed} onChange={(e) => set({ ...rule, confirmed: e.target.checked })} /> constant confirmed</label>
        </span>
      );
    case "date":
      return (
        <span className="row" style={{ gap: 6 }}>{fieldSelect()}
          <select aria-label="Date format" value={String(a.format ?? "YYYY-MM-DD")} onChange={(e) => setArg("format", e.target.value)}>
            {["YYYY-MM-DD", "DD/MM/YYYY", "MM/DD/YYYY", "YYYYMMDD"].map((d) => <option key={d}>{d}</option>)}
          </select></span>
      );
    case "amount":
      return (
        <span className="row" style={{ gap: 6 }}>{fieldSelect()}
          <select aria-label="Amount sign" value={String(a.sign ?? "as_is")} onChange={(e) => setArg("sign", e.target.value)}>
            <option value="as_is">as is</option><option value="debit_positive">debit positive</option><option value="credit_positive">credit positive</option><option value="abs">absolute</option>
          </select></span>
      );
    case "concat":
      return (
        <span className="row" style={{ gap: 6 }}>
          <input type="text" aria-label="Fields to concatenate" placeholder="field1,field2" value={Array.isArray(a.fields) ? (a.fields as string[]).join(",") : String(a.fields ?? "")}
            onChange={(e) => setArg("fields", e.target.value.split(",").map((s) => s.trim()).filter(Boolean))} />
          <input type="text" aria-label="Separator" style={{ width: 50 }} value={String(a.sep ?? " ")} onChange={(e) => setArg("sep", e.target.value)} />
        </span>
      );
    case "enum":
      return (
        <span className="row" style={{ gap: 6 }}>{fieldSelect()}
          <input type="text" aria-label="Value map" placeholder="Asset=A; Expense=E" value={typeof a.map === "object" && a.map ? Object.entries(a.map as Record<string, string>).map(([k, v]) => `${k}=${v}`).join("; ") : String(a.map ?? "")}
            onChange={(e) => setArg("map", Object.fromEntries(e.target.value.split(";").map((p) => p.split("=").map((s) => s.trim())).filter((p) => p[0]).map((p) => [p[0], p[1] ?? ""])))} />
        </span>
      );
    default: return <span className="small muted">left blank</span>;
  }
}

function PreviewTable({ preview }: { preview: unknown }) {
  if (!preview) return null;
  let cols: string[] = [];
  let rows: unknown[][] = [];
  const p = preview as Record<string, unknown>;
  if (Array.isArray(preview) && preview.length && typeof preview[0] === "object" && !Array.isArray(preview[0])) {
    cols = Object.keys(preview[0] as object);
    rows = (preview as Record<string, unknown>[]).map((r) => cols.map((c) => r[c]));
  } else if (p && Array.isArray(p.columns) && Array.isArray(p.rows)) {
    cols = (p.columns as unknown[]).map(String);
    rows = (p.rows as unknown[]).map((r) => (Array.isArray(r) ? r : cols.map((c) => (r as Record<string, unknown>)[c])));
  } else return <KV obj={preview} />;
  const extras = !Array.isArray(preview) ? Object.fromEntries(Object.entries(p).filter(([k]) => k !== "columns" && k !== "rows")) : {};
  return (
    <>
      <div className="table-wrap" style={{ maxHeight: 300 }}>
        <table className="table-compact">
          <thead><tr>{cols.map((c) => <th key={c}>{c}</th>)}</tr></thead>
          <tbody>{rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j} className="mono">{display(v)}</td>)}</tr>)}</tbody>
        </table>
      </div>
      {Object.keys(extras).length > 0 && <KV obj={extras} />}
    </>
  );
}

function CustomCard({ onDone }: { onDone: Parameters<typeof ExportButtons>[0]["onDone"] }) {
  const { view, run, busy } = useSession();
  const c = view.custom;
  const fileRef = useRef<HTMLInputElement>(null);
  const [name, setName] = useState(c?.name ?? "Custom destination");
  const [colsText, setColsText] = useState("");
  const [rules, setRules] = useState<Record<string, CustomColumnRule>>({});
  const [preview, setPreview] = useState<unknown>(null);
  useEffect(() => {
    if (!c) return;
    const base: Record<string, CustomColumnRule> = {};
    c.columns.forEach((col) => {
      base[col.name] = c.recipe?.columns?.[col.name] ?? { op: "blank", args: {}, required: col.required };
    });
    setRules(base);
  }, [c]);

  const saveRecipe = async () => {
    const recipe: CustomRecipe = { columns: rules };
    const env = await run("Applying custom recipe and building preview…", (t) => api.customRecipe(t, recipe));
    if (env) setPreview(env.preview);
  };

  return (
    <div className="card stack">
      <div>
        <div className="eyebrow">Destination 2</div>
        <h3>Custom destination</h3>
        <span className="badge b-amber">template-validated, importer compatibility unverified</span>
      </div>
      <Readiness r={view.export_readiness.custom} />
      <div className="stack" style={{ gap: 8 }}>
        <label className="field">Template name<input type="text" value={name} onChange={(e) => setName(e.target.value)} /></label>
        <div className="row">
          <input ref={fileRef} className="hidden-input" type="file" accept=".csv,.xlsx"
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (f) run(`Reading template ${f.name}…`, (t) => api.customTemplateFile(t, f, name));
            }} />
          <button className="btn-ghost btn-sm" disabled={!!busy} onClick={() => fileRef.current?.click()}>Upload template CSV/XLSX</button>
          <span className="small muted">or</span>
        </div>
        <label className="field">Column names, comma-separated
          <input type="text" value={colsText} onChange={(e) => setColsText(e.target.value)} placeholder="Date, Account, Memo, Debit, Credit" />
        </label>
        <button className="btn-sm" disabled={!!busy || !colsText.trim()}
          onClick={() => run("Registering template columns…", (t) => api.customTemplateColumns(t, colsText.split(",").map((s) => s.trim()).filter(Boolean), name))}>
          Use these columns
        </button>
      </div>
      {c && (
        <>
          <div className="small muted">Template <strong>{c.name}</strong> · hash <code>{c.template_hash.slice(0, 10)}</code> · {c.columns.length} columns</div>
          <div className="table-wrap">
            <table className="table-compact">
              <thead><tr><th>Template column</th><th>Op</th><th>Arguments</th><th>Required</th></tr></thead>
              <tbody>
                {c.columns.map((col) => {
                  const r = rules[col.name] ?? { op: "blank" as CustomOp, args: {}, required: col.required };
                  const set = (nr: CustomColumnRule) => setRules({ ...rules, [col.name]: nr });
                  return (
                    <tr key={col.name}>
                      <td><code>{col.name}</code>{col.sample && <div className="small muted">e.g. {col.sample}</div>}</td>
                      <td><select aria-label={`Operation for ${col.name}`} value={r.op} onChange={(e) => set({ ...r, op: e.target.value as CustomOp, args: {} })}>
                        {OPS.map((o) => <option key={o}>{o}</option>)}</select></td>
                      <td>{argInputs(r, set)}</td>
                      <td><input type="checkbox" aria-label={`${col.name} required`} checked={r.required} onChange={(e) => set({ ...r, required: e.target.checked })} /></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <button className="btn-sm" disabled={!!busy} onClick={saveRecipe}>Save recipe &amp; preview</button>
          {preview !== null && <div><h4>Preview</h4><PreviewTable preview={preview} /></div>}
        </>
      )}
      <ExportButtons target="custom" onDone={onDone} />
    </div>
  );
}

export default function ExportScreen() {
  const { view } = useSession();
  const [last, setLast] = useState<{ filename: string; manifest: ExportManifest; mode: string } | null>(null);
  if (!view.health) return <Empty title="Export is not available yet"><p>Commit the mapping and review findings first.</p></Empty>;
  return (
    <div>
      <div className="screen-title">
        <div>
          <div className="eyebrow">Step 6</div>
          <h2>Export studio</h2>
          <p className="muted" style={{ margin: 0 }}>Every export is re-parsed and reconciled against the corrected ledger. Draft ZIPs are clearly marked and may contain unresolved items.</p>
        </div>
      </div>

      {last && (
        <div className={`callout ${last.mode === "draft" ? "" : "callout-green"}`} style={{ marginBottom: 18 }} role="status">
          <strong>{last.mode === "draft" ? "DRAFT export downloaded" : "Export downloaded"}: {last.filename}</strong>
          <details><summary className="small">Manifest summary</summary><KV obj={last.manifest} /></details>
        </div>
      )}

      <div className="stack" style={{ gap: 20 }}>
        <QboCard onDone={setLast} />
        <CustomCard onDone={setLast} />
        <div className="card stack">
          <div>
            <div className="eyebrow">Destination 3</div>
            <h3>Generic canonical CSV</h3>
            <p className="small muted">Canonical accounts, journal lines, trial balance, bank and parties plus the reconciliation report, decision log and audit trail.</p>
          </div>
          <Readiness r={view.export_readiness.generic} />
          <ExportButtons target="generic" onDone={setLast} />
        </div>
      </div>

      <section className="section">
        <div className="section-head"><h3>Export history</h3></div>
        {view.exports.length === 0 ? <p className="small muted">No exports yet in this session.</p> : (
          <div className="table-wrap">
            <table className="table-compact">
              <thead><tr><th>Export</th><th>Target</th><th>Mode</th><th>When</th><th>Files</th></tr></thead>
              <tbody>{view.exports.map((x) => (
                <tr key={x.id}><td><code>{x.filename}</code></td><td>{x.target}</td><td>{x.mode === "draft" ? <span className="draft-stamp">DRAFT</span> : <StatusChip s="ready" />}</td><td className="small">{ts(x.ts)}</td><td className="small">{x.files.join(", ")}</td></tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
