import { useMemo, useState } from "react";
import { api } from "../api";
import { useSession } from "../context";
import type { Finding, Investigation, InvestigationOption, Proposal } from "../types";
import { Empty, JsonDetails, KV, Money, SeverityBadge, StatusChip } from "../components/ui";
import { display, humanize, pct, ts } from "../format";

const OPEN_STATES = new Set(["open", "needs_human", "blocked"]);

function DeskTag({ n }: { n: number }) {
  return (
    <svg className="tag" viewBox="0 0 220 110" aria-hidden>
      <defs>
        <linearGradient id="amberglass" x1="0" x2="1" y1="0" y2="1">
          <stop offset="0" stopColor="#F7D48A" stopOpacity=".95" />
          <stop offset="1" stopColor="#C98A22" stopOpacity=".85" />
        </linearGradient>
      </defs>
      <rect x="8" y="10" width="204" height="88" rx="10" fill="url(#amberglass)" stroke="#9A6518" strokeOpacity=".5" />
      <rect x="16" y="18" width="188" height="72" rx="6" fill="none" stroke="#FFF6E0" strokeOpacity=".7" />
      <line x1="24" x2="196" y1="40" y2="40" stroke="#8A5A12" strokeOpacity=".5" />
      <line x1="24" x2="196" y1="72" y2="72" stroke="#8A5A12" strokeOpacity=".5" />
      <text x="110" y="64" textAnchor="middle" fontFamily="Fraunces, Georgia, serif" fontSize="26" fontWeight="600" fill="#1B1A17">
        {n} open
      </text>
    </svg>
  );
}

type Field = { key: string; kind: "date" | "account" | "enum" | "text" | "number"; options?: string[]; label: string };

/** params_schema is loosely specified; accept JSON-Schema-like {properties:{k:{type,format,enum}}} or a flat {k: "date"|"account"|...}. */
function schemaFields(schema: unknown): Field[] {
  if (!schema || typeof schema !== "object") return [];
  const s = schema as Record<string, unknown>;
  const props = (s.properties && typeof s.properties === "object" ? s.properties : s) as Record<string, unknown>;
  return Object.entries(props).map(([key, def]) => {
    const d = (typeof def === "object" && def ? def : { type: def }) as Record<string, unknown>;
    const t = String(d.format ?? d.type ?? "");
    const label = String(d.title ?? d.description ?? humanize(key));
    if (Array.isArray(d.enum)) return { key, kind: "enum", options: d.enum.map(String), label };
    if (t === "date" || /date/.test(key)) return { key, kind: "date", label };
    if (t === "account" || /account/.test(key)) return { key, kind: "account", label };
    if (t === "number" || t === "integer") return { key, kind: "number", label };
    return { key, kind: "text", label };
  });
}

function OptionCard({ f, opt, recommended }: { f: Finding; opt: InvestigationOption; recommended: boolean }) {
  const { view, run, busy } = useSession();
  const fields = schemaFields(opt.params_schema);
  const initial = (opt.params && typeof opt.params === "object" ? (opt.params as Record<string, unknown>) : {}) ?? {};
  const [vals, setVals] = useState<Record<string, string>>(() =>
    Object.fromEntries(fields.map((x) => [x.key, initial[x.key] === undefined || initial[x.key] === null ? "" : String(initial[x.key])])),
  );
  const accounts = useMemo(() => {
    const m = new Map<string, string>();
    view.qbo?.accounts.forEach((a) => m.set(a.account_id, a.name));
    view.reconciliation?.baseline_vs_current.rows.forEach((r) => !m.has(r.account_id) && m.set(r.account_id, r.name));
    return [...m.entries()].sort();
  }, [view.qbo, view.reconciliation]);
  const forbidden = opt.risk === "forbidden";
  const missing = fields.filter((x) => !vals[x.key]);

  const choose = () => {
    const params = fields.length
      ? { ...initial, ...Object.fromEntries(fields.map((x) => [x.key, x.kind === "number" ? Number(vals[x.key]) : vals[x.key]])) }
      : undefined;
    run(`Simulating “${opt.label}” and running independent verification…`, (t) => api.createProposal(t, f.id, opt.option_id, params));
  };

  return (
    <div className={`option ${recommended ? "recommended" : ""} ${forbidden ? "forbidden" : ""}`}>
      <div className="row-between">
        <span className="opt-label">{forbidden && <span aria-hidden>🔒 </span>}{opt.label}</span>
        <StatusChip s={opt.risk} label={forbidden ? "forbidden" : `${opt.risk} risk`} />
      </div>
      <div className="small">{opt.description}</div>
      <div className="small muted">
        <code>{opt.action}</code> · {opt.requires_approval ? "requires human approval" : "no approval needed"}
        {recommended && <> · <strong style={{ color: "var(--cobalt)" }}>agent recommendation</strong></>}
      </div>
      {!forbidden && fields.map((x) => (
        <label className="field" key={x.key}>{x.label}
          {x.kind === "date" && <input type="date" value={vals[x.key]} onChange={(e) => setVals({ ...vals, [x.key]: e.target.value })} />}
          {x.kind === "number" && <input type="number" value={vals[x.key]} onChange={(e) => setVals({ ...vals, [x.key]: e.target.value })} />}
          {x.kind === "text" && <input type="text" value={vals[x.key]} onChange={(e) => setVals({ ...vals, [x.key]: e.target.value })} />}
          {(x.kind === "account" || x.kind === "enum") && (
            <select value={vals[x.key]} onChange={(e) => setVals({ ...vals, [x.key]: e.target.value })}>
              <option value="">— choose —</option>
              {x.kind === "enum" && x.options!.map((o) => <option key={o}>{o}</option>)}
              {x.kind === "account" && accounts.map(([id, name]) => <option key={id} value={id}>{id} · {name}</option>)}
            </select>
          )}
        </label>
      ))}
      {forbidden ? (
        <div className="stack" style={{ gap: 4 }}>
          <button className="btn-ghost btn-sm" disabled>Locked by policy</button>
          <button className="btn-link small" disabled={!!busy} onClick={choose} title="Sends the request; the engine is expected to refuse it">
            Attempt anyway (the engine will refuse)
          </button>
        </div>
      ) : (
        <button className="btn-sm" disabled={!!busy || missing.length > 0} onClick={choose}
          title={missing.length ? `Fill in: ${missing.map((m) => m.label).join(", ")}` : undefined}>
          Propose this change
        </button>
      )}
    </div>
  );
}

function ProposalPanel({ p }: { p: Proposal }) {
  const { run, busy } = useSession();
  const [note, setNote] = useState("");
  const [override, setOverride] = useState("");
  const needsOverride = p.verification.final === "fail";
  const pending = p.status === "proposed";
  return (
    <div className="proposal">
      <div className="row-between">
        <div>
          <div className="eyebrow">Proposal {p.id} · {p.type}</div>
          <h4 style={{ margin: 0 }}>{p.label}</h4>
          <div className="small muted">by {p.actor} · {ts(p.created)} · input version <code>{p.input_version.slice(0, 10)}</code></div>
        </div>
        <div className="row" style={{ gap: 6 }}>
          <StatusChip s={p.status} />
          <span className="small">Policy</span><StatusChip s={p.policy.verdict} />
        </div>
      </div>
      {p.policy.reasons.length > 0 && <ul className="small">{p.policy.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>}

      <div className="grid-2" style={{ marginTop: 10 }}>
        <div>
          <h4>Simulation: monetary impact</h4>
          {p.simulation.monetary_impact.length === 0 ? <p className="small muted">No monetary impact on the books (representation-only change).</p> : (
            <div className="table-wrap">
              <table className="table-compact">
                <thead><tr><th>Account</th><th className="num">Debit Δ</th><th className="num">Credit Δ</th></tr></thead>
                <tbody>
                  {p.simulation.monetary_impact.map((m, i) => (
                    <tr key={i}><td><code>{m.account_id}</code></td><td className="num"><Money cents={m.debit_delta} signed /></td><td className="num"><Money cents={m.credit_delta} signed /></td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="small" style={{ marginTop: 6 }}>
            Resolves: {p.simulation.resolved_findings.length ? p.simulation.resolved_findings.join(", ") : "none"}<br />
            New findings: {p.simulation.new_findings.length ? <strong style={{ color: "var(--red)" }}>{p.simulation.new_findings.join(", ")}</strong> : "none"}
          </p>
        </div>
        <div>
          <h4>Verification</h4>
          <div className="check-list">
            <div className="row" style={{ gap: 6 }}><span className="small">Deterministic</span><StatusChip s={p.verification.deterministic.verdict} /></div>
            <ul className="small">{p.verification.deterministic.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
            <div className="row" style={{ gap: 6 }}><span className="small">Verifier agent</span>
              {p.verification.agent ? <><StatusChip s={p.verification.agent.verdict} /><code className="small">{p.verification.agent.model}</code></> : <StatusChip s="unavailable" label="not run" />}
            </div>
            {p.verification.agent && <ul className="small">{p.verification.agent.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>}
            <div className="row" style={{ gap: 6 }}><strong className="small">Final</strong><StatusChip s={p.verification.final} /></div>
          </div>
        </div>
      </div>

      {pending && (
        <div className="stack" style={{ marginTop: 12 }}>
          <label className="field">Approval note
            <textarea value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why is this change authorized? (evidence, business intent)" />
          </label>
          {needsOverride && (
            <label className="field" style={{ color: "var(--red)" }}>Override reason (required: verification failed)
              <textarea value={override} onChange={(e) => setOverride(e.target.value)} />
            </label>
          )}
          <div className="row">
            <button className="btn-primary" disabled={!!busy || (needsOverride && !override.trim())}
              onClick={() => run(`Approving ${p.id}: re-checking policy, staleness and applying atomically…`, (t) => api.approve(t, p.id, note, needsOverride ? override : undefined))}>
              {p.policy.verdict === "blocked" ? "Attempt approval (policy: blocked)" : "Approve"}
            </button>
            <button className="btn-ghost" disabled={!!busy}
              onClick={() => run(`Rejecting ${p.id}…`, (t) => api.reject(t, p.id, note))}>
              Reject
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function InvestigationPanel({ inv, f }: { inv: Investigation; f: Finding }) {
  const { openLineage } = useSession();
  return (
    <div className="stack">
      <div className="row" style={{ gap: 6 }}>
        <span className="badge b-ink">{humanize(inv.classification)}</span>
        <StatusChip s={inv.mode} label={`${inv.mode} mode`} />
        <code className="small">{inv.model}</code>
        <span className="small muted">{inv.model_calls} model call{inv.model_calls === 1 ? "" : "s"} · {(inv.duration_ms / 1000).toFixed(1)}s · confidence {pct(inv.confidence)}</span>
        {inv.agreement !== null && <StatusChip s={inv.agreement ? "passed" : "escalate"} label={inv.agreement ? "agent agrees with rules" : "agent disagrees with rules"} />}
      </div>
      {inv.error && <div className="callout callout-red small">Agent error: {inv.error} — deterministic fallback shown.</div>}
      <p style={{ margin: 0 }}>{inv.summary}</p>
      <details className="agent-work">
        <summary className="small">Show the agent's work ({inv.checks.length} check{inv.checks.length === 1 ? "" : "s"})</summary>
      {inv.checks.length > 0 && (
        <div className="table-wrap">
          <table className="table-compact">
            <thead><tr><th>Check performed</th><th>Arguments</th><th>Result</th><th>Evidence</th></tr></thead>
            <tbody>
              {inv.checks.map((c, i) => (
                <tr key={i}>
                  <td><code>{c.tool}</code></td>
                  <td className="small mono">{display(c.args)}</td>
                  <td className="wrap-cell small">{c.result}</td>
                  <td>{c.evidence.map((rid) => <div key={rid}><button className="btn-link mono small" onClick={() => openLineage(rid)}>{rid}</button></div>)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="grid-2">
        <div><h4>Alternatives considered</h4>{inv.alternatives_considered.length ? <ul className="small">{inv.alternatives_considered.map((a, i) => <li key={i}>{a}</li>)}</ul> : <p className="small muted">none</p>}</div>
        <div><h4>Missing evidence</h4>{inv.missing_evidence.length ? <ul className="small">{inv.missing_evidence.map((a, i) => <li key={i}>{a}</li>)}</ul> : <p className="small muted">none</p>}</div>
      </div>
      </details>
      {inv.options.length > 0 && (
        <>
          <h4>Options</h4>
          <div className="option-grid">
            {inv.options.map((o) => <OptionCard key={o.option_id} f={f} opt={o} recommended={inv.recommended_option === o.option_id} />)}
          </div>
        </>
      )}
    </div>
  );
}

function DeferForm({ f }: { f: Finding }) {
  const { run, busy } = useSession();
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  if (!open) return <div className="row"><button className="btn-ghost btn-sm" onClick={() => setOpen(true)}>Defer…</button></div>;
  return (
    <div className="stack" style={{ gap: 6 }}>
      <label className="field">Defer note (what evidence is outstanding?)
        <textarea value={note} onChange={(e) => setNote(e.target.value)} />
      </label>
      <div className="row">
        <button className="btn-amber btn-sm" disabled={!!busy || !note.trim()}
          onClick={() => run(`Deferring ${f.id}…`, (t) => api.defer(t, f.id, note))}>Defer finding</button>
        <button className="btn-link" onClick={() => setOpen(false)}>Cancel</button>
      </div>
    </div>
  );
}

function FindingCard({ f }: { f: Finding }) {
  const { view, run, busy, openLineage } = useSession();
  const inv = view.investigations[f.id];
  const proposals = view.proposals.filter((p) => p.finding_id === f.id);
  const latest = proposals[proposals.length - 1];
  const history = proposals.slice(0, -1);
  return (
    <article className="finding-card" aria-labelledby={`f-${f.id}`}>
      <header>
        <SeverityBadge s={f.severity} />
        <code>{f.rule_id}</code>
        <strong id={`f-${f.id}`} style={{ fontFamily: "var(--serif)", fontSize: "1.1rem" }}>{f.title}</strong>
        <span style={{ flex: 1 }} />
        {f.amount_cents !== null && <strong className="money"><Money cents={f.amount_cents} /></strong>}
        <StatusChip s={f.status} />
        {f.blocking && <span className="badge b-red">⛔ blocks ready export</span>}
      </header>
      <div className="body">
        <p style={{ margin: 0 }}>{f.message}</p>
        {f.evidence.length > 0 && (
          <div className="small">
            Evidence:{" "}
            {f.evidence.map((e, i) => (
              <button key={i} className="btn-link" style={{ marginRight: 10 }} onClick={() => openLineage(e.rid)}>
                {e.file ?? ""} {e.sheet ? `/${e.sheet}` : ""} {e.row !== undefined ? `row ${e.row}` : e.rid}{e.field ? ` · ${e.field}=${e.value ?? ""}` : ""}
              </button>
            ))}
          </div>
        )}
        {inv ? <InvestigationPanel inv={inv} f={f} /> : f.investigable ? (
          <div className="row">
            <span className="small muted">Not investigated yet.</span>
            <button className="btn-sm" disabled={!!busy}
              onClick={() => run(`Agent investigating ${f.id} (${f.title})…`, (t) => api.investigate(t, [f.id]))}>Investigate this finding</button>
          </div>
        ) : <p className="small muted">Not investigable by agents; resolve with a human decision or defer.</p>}
        {latest && <ProposalPanel p={latest} />}
        {history.length > 0 && (
          <details><summary>Earlier proposals ({history.length})</summary>
            <ul className="small">{history.map((p) => <li key={p.id}><code>{p.id}</code> {p.label} — <StatusChip s={p.status} /></li>)}</ul>
          </details>
        )}
        {OPEN_STATES.has(f.status) && <DeferForm f={f} />}
      </div>
    </article>
  );
}

export default function ExceptionsScreen() {
  const { view, run, busy, goto, openLineage } = useSession();
  const [showAll, setShowAll] = useState(false);
  const desk = view.findings.filter((f) => f.investigable || OPEN_STATES.has(f.status) || view.investigations[f.id]);
  const open = desk.filter((f) => OPEN_STATES.has(f.status));
  const shown = showAll ? desk : open;
  const toInvestigate = view.findings.filter((f) => f.investigable && OPEN_STATES.has(f.status) && !view.investigations[f.id]);

  if (!view.health) return <Empty title="Nothing to review yet"><p>Commit the mapping first so the checks can run.</p></Empty>;

  return (
    <div>
      <section className="desk-hero">
        <div className="eyebrow" style={{ color: "#6b4a12" }}>Step 4</div>
        <h2>The Exception Desk</h2>
        <p className="sub" style={{ margin: 0 }}>
          {open.length === 0 ? "No findings need your judgment right now." : `${open.length} finding${open.length === 1 ? "" : "s"} need${open.length === 1 ? "s" : ""} your judgment.`}
        </p>
        <div className="row" style={{ marginTop: 16 }}>
          <button className="btn" disabled={!!busy || toInvestigate.length === 0}
            title={toInvestigate.length ? undefined : "Every investigable open finding already has an investigation"}
            onClick={() => run(`Agents investigating ${toInvestigate.length} finding${toInvestigate.length === 1 ? "" : "s"}…`, (t) => api.investigate(t, toInvestigate.map((f) => f.id)))}>
            Run agents{toInvestigate.length ? ` on ${toInvestigate.length}` : ""}
          </button>
          <button className="btn-ghost" style={{ background: "rgba(255,253,248,.5)" }} onClick={() => goto("reconciliation")}>Go to reconciliation →</button>
          <span className="small">{view.ai.mode === "live" ? "Live AI agents" : "Deterministic investigators (no AI configured)"}</span>
        </div>
        <DeskTag n={open.length} />
      </section>

      <div className="row-between" style={{ marginBottom: 12 }}>
        <span className="small muted">{shown.length} of {desk.length} desk items shown</span>
        <label className="toggle"><input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /> Include resolved / deferred</label>
      </div>
      {shown.length === 0 ? <Empty title="The desk is clear">{desk.length > 0 && <p>Tick “Include resolved / deferred” to review earlier decisions.</p>}</Empty> : shown.map((f) => <FindingCard key={f.id} f={f} />)}

      <section className="section">
        <div className="section-head"><h3>Changes log</h3><span className="small muted">{view.changes.length} change sets</span></div>
        {view.changes.length === 0 ? <p className="muted small">No changes applied yet.</p> : (
          <div className="table-wrap">
            <table className="table-compact">
              <thead><tr><th>Change</th><th>Type</th><th>Actor / approval</th><th>Affected</th><th>Monetary impact</th><th>When</th><th /></tr></thead>
              <tbody>
                {view.changes.map((c) => (
                  <tr key={c.id} style={c.undone ? { opacity: 0.55 } : undefined}>
                    <td><code>{c.id}</code>{c.undo_of && <div className="small">undo of <code>{c.undo_of}</code></div>}{c.undone && <div><span className="badge b-grey">undone</span></div>}</td>
                    <td><code>{c.type}</code></td>
                    <td className="small">{c.actor}{c.approval && <> · {c.approval.by}{c.approval.note && <div className="muted">“{c.approval.note}”</div>}</>}</td>
                    <td>{c.affected.slice(0, 3).map((rid) => <div key={rid}><button className="btn-link mono small" onClick={() => openLineage(rid)}>{rid}</button></div>)}
                      {c.affected.length > 3 && <span className="small muted">+{c.affected.length - 3}</span>}</td>
                    <td className="small">{c.monetary_impact.length === 0 ? "none" : c.monetary_impact.map((m, i) => (
                      <div key={i} className="money"><code>{m.account_id}</code> Dr <Money cents={m.debit_delta} signed /> Cr <Money cents={m.credit_delta} signed /></div>
                    ))}</td>
                    <td className="small">{ts(c.ts)}</td>
                    <td>{!c.undone && !c.undo_of && (
                      <button className="btn-ghost btn-sm" disabled={!!busy}
                        onClick={() => run(`Undoing ${c.id} and re-running affected checks…`, (t) => api.undo(t, c.id))}>Undo</button>
                    )}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="section">
        <div className="section-head"><h3>Decision log</h3><span className="small muted">Every automated and human decision, typed</span></div>
        {view.decisions.length === 0 ? <p className="muted small">No decisions recorded yet.</p> : (
          <div className="table-wrap">
            <table className="table-compact">
              <thead><tr><th>Type</th><th>Actor</th><th>Model</th><th>Subject</th><th>Outcome</th><th className="num">Confidence</th><th>Policy</th><th>Reason codes</th><th>Summary</th></tr></thead>
              <tbody>
                {[...view.decisions].reverse().map((d) => (
                  <tr key={d.id}>
                    <td><code>{d.type}</code><div className="small muted">{ts(d.ts)}</div></td>
                    <td className="small">{d.actor}</td>
                    <td className="small"><code>{d.model}</code></td>
                    <td className="small mono">{d.subject}</td>
                    <td className="small">{d.outcome}</td>
                    <td className="num small">{d.confidence === null ? "—" : pct(d.confidence)}</td>
                    <td><StatusChip s={d.policy_verdict} /></td>
                    <td className="small">{d.reason_codes.map((r) => <code key={r} style={{ marginRight: 4 }}>{r}</code>)}</td>
                    <td className="wrap-cell small">{d.summary}<JsonDetails label="JSON" data={d} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="section">
        <div className="section-head"><h3>Audit trail</h3><span className="small muted">{view.audit.length} events</span></div>
        {view.audit.length === 0 ? <p className="muted small">No events yet.</p> : (
          <ol className="check-list" style={{ maxHeight: 360, overflowY: "auto" }}>
            {[...view.audit].reverse().map((a, i) => {
              const { ts: t, actor, event, type, summary, message, ...rest } = a;
              return (
                <li key={i}>
                  <span className="small muted" style={{ minWidth: 150 }}>{ts(t as string | undefined)}</span>
                  <div style={{ minWidth: 0 }}>
                    <strong className="small">{String(event ?? type ?? "event")}</strong> <span className="small muted">{actor ? `by ${actor}` : ""}</span>
                    <div className="small">{String(summary ?? message ?? "")}</div>
                    {Object.keys(rest).length > 0 && <details><summary className="small">details</summary><KV obj={rest} /></details>}
                  </div>
                </li>
              );
            })}
          </ol>
        )}
      </section>
    </div>
  );
}
