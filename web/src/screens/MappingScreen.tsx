import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { useSession } from "../context";
import type { Recipe, Sheet } from "../types";
import { ConfPill, Empty, KV, StatusChip } from "../components/ui";
import { pct } from "../format";

export const RECORD_TYPES = ["account", "journal_line", "trial_balance", "bank", "party", "bill", "ignore"] as const;

export const FIELDS: Record<string, string[]> = {
  account: ["account_id", "name", "category", "subtype", "parent_id", "active"],
  journal_line: ["line_id", "journal_id", "date", "account_id", "debit", "credit", "amount", "description", "party", "currency"],
  trial_balance: ["account_id", "account_name", "opening", "closing", "debit_balance", "credit_balance"],
  bank: ["bank_txn_id", "date", "amount", "withdrawal", "deposit", "description", "reference"],
  party: ["party_id", "name", "party_type"],
  bill: ["doc_id", "party", "date", "due_date", "total", "status_doc", "description"],
  ignore: [],
};

const DATE_FORMATS = ["YYYY-MM-DD", "YYYY/MM/DD", "DD/MM/YYYY", "MM/DD/YYYY", "DD-MM-YYYY", "MM-DD-YYYY", "DD-MMM-YYYY", "MMM DD, YYYY", "YYYYMMDD", "NATIVE"];

const SIGNS: Record<string, { v: string; label: string }[]> = {
  journal_line: [
    { v: "debit_credit_columns", label: "Separate debit / credit columns" },
    { v: "positive_is_debit", label: "Single amount: positive is debit" },
    { v: "positive_is_credit", label: "Single amount: positive is credit" },
  ],
  trial_balance: [
    { v: "debit_credit_columns", label: "Separate debit / credit balance columns" },
    { v: "positive_is_debit", label: "Single balance: positive is debit" },
    { v: "positive_is_credit", label: "Single balance: positive is credit" },
  ],
  bank: [
    { v: "deposit_positive", label: "Single amount: deposits positive" },
    { v: "withdrawal_positive", label: "Single amount: withdrawals positive" },
    { v: "debit_credit_columns", label: "Separate withdrawal / deposit columns" },
  ],
};

const IGNORE = "__ignore__";

function hasDates(rt: string) {
  return ["journal_line", "bank", "bill"].includes(rt);
}

function initialRecipe(sheet: Sheet, currency: string): Recipe {
  if (sheet.recipe) return { ...sheet.recipe, field_map: { ...sheet.recipe.field_map }, ignored: { ...(sheet.recipe.ignored ?? {}) } };
  const p = sheet.proposal;
  return {
    record_type: p?.record_type ?? "ignore",
    header_row: sheet.header_row,
    field_map: { ...(p?.field_map ?? {}) },
    ignored: {},
    date_format: p?.date_format_candidates?.[0] ?? null,
    sign_convention: null,
    currency,
    confirmed: false,
    source: p?.source ?? "human",
    confidence: { ...(p?.confidence ?? {}) },
    questions: [...(p?.needs ?? [])],
  };
}

export function sheetProblem(s: Sheet): string | null {
  const rt = s.recipe?.record_type ?? s.proposal?.record_type;
  if (rt === "ignore" && s.recipe) return null;
  if (!s.recipe) return "no saved mapping";
  if (!s.recipe.confirmed) return "mapping not confirmed";
  if (!s.validation) return "not validated";
  if (!s.validation.ok) return "validation failed";
  return null;
}

function SheetCard({ sheet, fileName }: { sheet: Sheet; fileName: string }) {
  const { view, run, busy } = useSession();
  const [r, setR] = useState<Recipe>(() => initialRecipe(sheet, view.settings.currency));
  const [dirty, setDirty] = useState(false);
  useEffect(() => {
    setR(initialRecipe(sheet, view.settings.currency));
    setDirty(false);
  }, [sheet, view.settings.currency]);

  const upd = (patch: Partial<Recipe>) => {
    setR((x) => ({ ...x, ...patch }));
    setDirty(true);
  };
  const fields = FIELDS[r.record_type] ?? [];
  const signs = SIGNS[r.record_type];
  const needs = [...new Set([...(sheet.proposal?.needs ?? []), ...(sheet.recipe?.questions ?? [])])];
  const v = sheet.validation;
  const problem = sheetProblem(sheet);

  const setCol = (col: string, value: string) => {
    const field_map = { ...r.field_map };
    const ignored = { ...r.ignored };
    delete field_map[col];
    delete ignored[col];
    if (value === IGNORE) ignored[col] = "not needed";
    else if (value) {
      // a canonical field maps from one column only
      for (const [k, f] of Object.entries(field_map)) if (f === value) delete field_map[k];
      field_map[col] = value;
    }
    upd({ field_map, ignored });
  };

  const save = () =>
    run(`Validating mapping for ${sheet.name}…`, (t) =>
      api.updateMapping(t, sheet.sheet_id, { ...r, confirmed: true, source: "human" }),
    );

  const headerIdx = r.header_row;
  const proposalAgent = sheet.proposal?.agent;

  return (
    <article className="sheet-card" aria-labelledby={`sh-${sheet.sheet_id}`}>
      <header className="row-between">
        <div>
          <div className="eyebrow">{fileName}</div>
          <h3 id={`sh-${sheet.sheet_id}`} style={{ margin: 0 }}>{sheet.name}</h3>
          <div className="small muted">{sheet.n_rows} rows · {sheet.headers.length} columns</div>
        </div>
        <div className="row">
          {problem ? <StatusChip s="needs_human" label={problem} /> : <StatusChip s="passed" label={r.record_type === "ignore" ? "ignored" : "valid"} />}
          {sheet.recipe?.source && <span className="badge">source: {sheet.recipe.source}</span>}
          {dirty && <span className="badge b-amber">unsaved edits</span>}
        </div>
      </header>
      <div className="body">
        {needs.length > 0 && (
          <div className="callout" role="note">
            <strong>Needs your confirmation</strong>
            <ul>{needs.map((n, i) => <li key={i}>{n}</li>)}</ul>
          </div>
        )}

        <div className="row" style={{ alignItems: "flex-end" }}>
          <label className="field">Record type
            <select value={r.record_type} onChange={(e) => upd({ record_type: e.target.value })}>
              {RECORD_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
          </label>
          {sheet.proposal && <span className="small">Proposed <code>{sheet.proposal.record_type}</code> <ConfPill c={sheet.proposal.record_type_confidence} /></span>}
          <label className="field">Header row (1 = first row)
            <input type="number" min={1} style={{ width: 90 }} value={r.header_row + 1}
              onChange={(e) => upd({ header_row: Math.max(0, (parseInt(e.target.value, 10) || 1) - 1) })} />
          </label>
          {hasDates(r.record_type) && (
            <label className="field">Date format
              <select value={r.date_format ?? ""} onChange={(e) => upd({ date_format: e.target.value || null })}>
                <option value="">— choose —</option>
                {DATE_FORMATS.map((d) => (
                  <option key={d} value={d}>{d}{sheet.proposal?.date_format_candidates?.includes(d) ? " (candidate)" : ""}</option>
                ))}
              </select>
            </label>
          )}
          {signs && (
            <label className="field">Sign convention
              <select value={r.sign_convention ?? ""} onChange={(e) => upd({ sign_convention: e.target.value || null })}>
                <option value="">— confirm —</option>
                {signs.map((s) => <option key={s.v} value={s.v}>{s.label}</option>)}
              </select>
            </label>
          )}
          {r.record_type === "trial_balance" && (
            <label className="field">Trial balance role
              <select value={r.tb_role ?? "closing"} onChange={(e) => upd({ tb_role: e.target.value })}>
                <option value="closing">closing (reconciled against the ledger)</option>
                <option value="opening">opening (balances before the first entry)</option>
                <option value="interim">interim (kept, not reconciled)</option>
              </select>
            </label>
          )}
          <label className="field">Currency
            <input type="text" style={{ width: 70 }} value={r.currency ?? ""} onChange={(e) => upd({ currency: e.target.value.toUpperCase() })} />
          </label>
        </div>

        {proposalAgent && (
          <div className="callout callout-cobalt small">
            <strong>Mapping agent</strong> · mode <code>{proposalAgent.mode}</code> · model <code>{proposalAgent.model}</code>
            {proposalAgent.agreed_with_deterministic !== null && (
              <> · {proposalAgent.agreed_with_deterministic ? "agreed with deterministic proposal" : "disagreed with deterministic proposal"}</>
            )}
            {proposalAgent.notes && <div style={{ marginTop: 4 }}>{proposalAgent.notes}</div>}
          </div>
        )}

        {r.record_type !== "ignore" && (
          <div className="table-wrap">
            <table className="table-compact">
              <thead>
                <tr><th>Source column</th><th>Canonical field</th><th>Confidence</th><th>Ignore reason</th></tr>
              </thead>
              <tbody>
                {sheet.headers.map((h, i) => {
                  const val = r.ignored[h] !== undefined ? IGNORE : r.field_map[h] ?? "";
                  return (
                    <tr key={`${h}-${i}`}>
                      <td><code>{h || `(column ${i + 1})`}</code></td>
                      <td>
                        <select aria-label={`Map column ${h}`} value={val} onChange={(e) => setCol(h, e.target.value)}>
                          <option value="">— unmapped —</option>
                          {fields.map((f) => <option key={f} value={f}>{f}</option>)}
                          <option value={IGNORE}>ignore (with reason)</option>
                          {val && val !== IGNORE && !fields.includes(val) && <option value={val}>{val} (not valid for type)</option>}
                        </select>
                      </td>
                      <td><ConfPill c={r.confidence?.[h] ?? sheet.proposal?.confidence?.[h]} /></td>
                      <td>
                        {val === IGNORE && (
                          <input type="text" aria-label={`Reason for ignoring ${h}`} value={r.ignored[h]}
                            onChange={(e) => upd({ ignored: { ...r.ignored, [h]: e.target.value } })} />
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {sheet.sample.length > 0 && (
          <details open={!sheet.validation}>
            <summary>Sample rows ({sheet.sample.length})</summary>
            <div className="table-wrap" style={{ marginTop: 8, maxHeight: 280 }}>
              <table className="table-compact">
                <tbody>
                  {sheet.sample.map((row, i) => (
                    <tr key={i} className={i === headerIdx ? "row-active" : ""}>
                      <td className="muted num">{i + 1}{i === headerIdx ? " · header" : ""}</td>
                      {row.map((c, j) => <td key={j} className="mono">{c}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        )}

        <div className="row">
          <button className="btn-primary" onClick={save} disabled={!!busy}>Save &amp; validate</button>
          <button className="btn-ghost" disabled={!!busy}
            onClick={() => run(`Proposing mapping for ${sheet.name}…`, (t) => api.proposeMapping(t, [sheet.sheet_id]))}>
            Re-propose this sheet
          </button>
          {dirty && <button className="btn-link" onClick={() => { setR(initialRecipe(sheet, view.settings.currency)); setDirty(false); }}>Discard edits</button>}
        </div>

        {v && (
          <div className={`callout ${v.ok ? "callout-green" : "callout-red"}`}>
            <div className="row-between">
              <strong>{v.ok ? "✓ Validation passed" : "✕ Validation failed"}</strong>
              <span className="small">
                {Object.entries(v.parse_rates ?? {}).map(([k, x]) => <span key={k} style={{ marginLeft: 10 }}>{k}: {pct(x, 1)} parsed</span>)}
              </span>
            </div>
            {v.missing_required.length > 0 && <div>Missing required: {v.missing_required.map((m) => <code key={m} style={{ marginRight: 6 }}>{m}</code>)}</div>}
            {v.errors.length > 0 && <ul>{v.errors.map((e, i) => <li key={i}>{e}</li>)}</ul>}
            {v.warnings.length > 0 && <div style={{ marginTop: 4 }}><em>Warnings:</em><ul>{v.warnings.map((e, i) => <li key={i}>{e}</li>)}</ul></div>}
          </div>
        )}
        {v && v.preview.length > 0 && (
          <details>
            <summary>Raw vs normalized preview ({v.preview.length} rows)</summary>
            <div className="table-wrap" style={{ marginTop: 8 }}>
              <table className="table-compact">
                <thead><tr><th>Raw</th><th>Normalized</th></tr></thead>
                <tbody>
                  {v.preview.map((p, i) => (
                    <tr key={i}><td><KV obj={p.raw} /></td><td><KV obj={p.normalized} /></td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        )}
      </div>
    </article>
  );
}

export default function MappingScreen() {
  const { view, run, busy } = useSession();
  const sheets = useMemo(() => view.files.flatMap((f) => f.sheets.map((s) => ({ s, file: f.name }))), [view.files]);
  const problems = sheets.map(({ s }) => ({ s, p: sheetProblem(s) })).filter((x) => x.p);
  const committed = !["empty", "uploaded"].includes(view.stage);

  return (
    <div>
      <div className="screen-title">
        <div>
          <div className="eyebrow">Step 2</div>
          <h2>Mapping Studio</h2>
          <p className="muted" style={{ margin: 0 }}>Every source column is either mapped to a canonical field or ignored with a reason. Nothing is parsed until you confirm.</p>
        </div>
        <div className="row">
          <button className="btn-ghost" disabled={!!busy || sheets.length === 0}
            onClick={() => run(`Proposing mappings for ${sheets.length} sheet${sheets.length === 1 ? "" : "s"}…`, (t) => api.proposeMapping(t))}>
            Propose mapping
          </button>
          <button className="btn-primary" disabled={!!busy || problems.length > 0 || sheets.length === 0}
            title={problems.length ? `Fix first: ${problems.map((x) => `${x.s.name} (${x.p})`).join("; ")}` : undefined}
            onClick={() => run("Committing mapping, running deterministic checks and safe auto-fixes…", (t) => api.commitMapping(t))}>
            Commit mapping &amp; run inspection
          </button>
        </div>
      </div>
      {committed && (
        <div className="callout" style={{ marginBottom: 16 }}>
          Mapping is committed. Re-committing invalidates downstream work: findings, investigations, pending approvals and reconciliation are recomputed.
        </div>
      )}
      {problems.length > 0 && sheets.length > 0 && (
        <div className="callout callout-red" style={{ marginBottom: 16 }} role="status">
          <strong>Commit is disabled until every sheet is valid or ignored:</strong>
          <ul>{problems.map((x) => <li key={x.s.sheet_id}>{x.s.name}: {x.p}</li>)}</ul>
        </div>
      )}
      {sheets.length === 0 ? (
        <Empty title="No sheets to map"><p>Upload files on the Import step first.</p></Empty>
      ) : (
        sheets.map(({ s, file }) => <SheetCard key={s.sheet_id} sheet={s} fileName={file} />)
      )}
    </div>
  );
}
