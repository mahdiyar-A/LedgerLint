import { useMemo } from "react";
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useSession } from "../context";
import { int } from "../format";
import { Empty, Money, SeverityBadge, StatusChip } from "../components/ui";
import type { Finding } from "../types";

export const STATUS_COLORS: Record<string, string> = {
  open: "#B7791F", needs_human: "#D9A441", blocked: "#B3261E", deferred: "#8C8578",
  auto_fixed: "#4F9A6E", resolved: "#2E7D4F", verified_legitimate: "#2347C5",
};
const SEV_ORDER = ["critical", "high", "medium", "low", "info"];

export function FindingsTable({ findings, compact }: { findings: Finding[]; compact?: boolean }) {
  const { openLineage } = useSession();
  if (findings.length === 0) return <Empty title="No findings match these filters" />;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Severity</th><th>Rule</th><th>Finding</th>{!compact && <th>Group</th>}
            <th className="num">Amount</th><th>Status</th><th>Blocking</th><th>Evidence</th>
          </tr>
        </thead>
        <tbody>
          {findings.map((f) => (
            <tr key={f.id}>
              <td><SeverityBadge s={f.severity} /></td>
              <td><code>{f.rule_id}</code></td>
              <td className="wrap-cell"><strong>{f.title}</strong><div className="small muted">{f.message}</div></td>
              {!compact && <td className="small">{f.group}</td>}
              <td className="num"><Money cents={f.amount_cents} /></td>
              <td><StatusChip s={f.status} /></td>
              <td>{f.blocking ? <span className="badge b-red">⛔ blocks export</span> : <span className="small muted">no</span>}</td>
              <td>
                {f.evidence.slice(0, 3).map((e, i) => (
                  <div key={i} className="small">
                    <button className="btn-link" onClick={() => openLineage(e.rid)} title="Follow the Dollar">
                      {e.file ?? e.rid}{e.row !== undefined ? ` row ${e.row}` : ""}{e.field ? ` · ${e.field}` : ""}
                    </button>
                    {e.value !== undefined && <span className="mono muted"> = {e.value}</span>}
                  </div>
                ))}
                {f.evidence.length === 0 && f.affected.slice(0, 2).map((rid) => (
                  <div key={rid}><button className="btn-link mono small" onClick={() => openLineage(rid)}>{rid}</button></div>
                ))}
                {f.evidence.length > 3 && <div className="small muted">+{f.evidence.length - 3} more</div>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function InspectionScreen() {
  const { view, openRules, findingFilter, setFindingFilter, goto } = useSession();
  const h = view.health;
  const c = view.conservation;
  const sheets = view.files.reduce((n, f) => n + f.sheets.length, 0);

  const filtered = useMemo(
    () =>
      view.findings
        .filter((f) => !findingFilter.severity || f.severity === findingFilter.severity)
        .filter((f) => !findingFilter.group || f.group === findingFilter.group)
        .filter((f) => !findingFilter.status || f.status === findingFilter.status)
        .sort((a, b) => SEV_ORDER.indexOf(a.severity) - SEV_ORDER.indexOf(b.severity)),
    [view.findings, findingFilter],
  );

  if (!h) {
    return <Empty title="Inspection has not run yet"><p>Commit the mapping to run the deterministic checks.</p></Empty>;
  }

  const statusEntries = Object.entries(h.by_status).filter(([, n]) => n > 0);
  const statusTotal = statusEntries.reduce((a, [, n]) => a + n, 0);
  const groupData = Object.entries(h.by_group).map(([group, n]) => ({ group, n })).sort((a, b) => b.n - a.n);
  const groups = [...new Set(view.findings.map((f) => f.group))];
  const statuses = [...new Set(view.findings.map((f) => f.status))];
  const toggle = (k: "severity" | "group" | "status", v: string) =>
    setFindingFilter({ ...findingFilter, [k]: findingFilter[k] === v ? undefined : v });

  return (
    <div>
      <div className="screen-title">
        <div>
          <div className="eyebrow">Step 3</div>
          <h2>Inspection</h2>
          <p className="muted" style={{ margin: 0 }}>Counts are computed from the canonical snapshot. There is deliberately no overall “health score”.</p>
        </div>
        <div className="row">
          <button className="btn-ghost" onClick={openRules}>Rules catalog ({view.rules.length})</button>
          <button className="btn-primary" onClick={() => goto("exceptions")}>Open the Exception Desk →</button>
        </div>
      </div>

      <div className="grid-4">
        <div className="stat"><div className="label">Files / sheets</div><div className="value">{int(view.files.length)} / {int(sheets)}</div></div>
        <div className="stat"><div className="label">Source rows</div><div className="value">{int(c?.source_rows)}</div><div className="sub">{int(c?.canonical)} canonical records</div></div>
        <div className="stat"><div className="label">Checks executed</div><div className="value">{int(h.checks_executed)} <span className="small muted">of {int(h.rules_total)} rules</span></div>
          <div className="sub">{h.not_applicable.length} not applicable{h.not_applicable.length ? `: ${h.not_applicable.join(", ")}` : ""}</div></div>
        <div className="stat"><div className="label">Findings</div><div className="value">{int(view.findings.length)}</div>
          <div className="sub">{view.findings.filter((f) => f.blocking && !["resolved", "verified_legitimate", "auto_fixed"].includes(f.status)).length} blocking export</div></div>
      </div>

      <div className="grid-2 section">
        <div className="card">
          <h3>Findings by status</h3>
          {statusTotal === 0 ? <p className="muted">No findings.</p> : (
            <>
              <div className="statusbar" role="group" aria-label="Findings by status; select to filter">
                {statusEntries.map(([s, n]) => (
                  <button key={s} style={{ flex: n, background: STATUS_COLORS[s] ?? "#8C8578" }}
                    aria-pressed={findingFilter.status === s} title={`${s}: ${n}`} onClick={() => toggle("status", s)}>
                    {n / statusTotal > 0.08 ? n : ""}
                  </button>
                ))}
              </div>
              <div className="legend">
                {statusEntries.map(([s, n]) => (
                  <button key={s} onClick={() => toggle("status", s)} aria-pressed={findingFilter.status === s}>
                    <span className="sw" style={{ background: STATUS_COLORS[s] ?? "#8C8578" }} />
                    {s.replace(/_/g, " ")} <strong className="num">{n}</strong>
                  </button>
                ))}
              </div>
            </>
          )}
          <h4 style={{ marginTop: 18 }}>By severity</h4>
          <div className="row" style={{ gap: 6 }}>
            {SEV_ORDER.filter((s) => h.by_severity[s]).map((s) => (
              <button key={s} className="chip-filter" aria-pressed={findingFilter.severity === s} onClick={() => toggle("severity", s)}>
                {s} · {h.by_severity[s]}
              </button>
            ))}
          </div>
        </div>
        <div className="card">
          <h3>Findings by group</h3>
          {groupData.length === 0 ? <p className="muted">No findings.</p> : (
            <div style={{ width: "100%", height: Math.max(140, groupData.length * 34) }}>
              <ResponsiveContainer>
                <BarChart data={groupData} layout="vertical" margin={{ left: 10, right: 20, top: 4, bottom: 4 }}>
                  <CartesianGrid horizontal={false} stroke="#E2DACA" />
                  <XAxis type="number" allowDecimals={false} tick={{ fontSize: 11 }} />
                  <YAxis type="category" dataKey="group" width={110} tick={{ fontSize: 12 }} />
                  <Tooltip cursor={{ fill: "#EFE9DC" }} />
                  <Bar dataKey="n" name="Findings" radius={[0, 4, 4, 0]} cursor="pointer"
                    onClick={(d: { group?: string }) => d?.group && toggle("group", d.group)}>
                    {groupData.map((d) => <Cell key={d.group} fill={findingFilter.group === d.group ? "#2347C5" : "#1B1A17"} />)}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
          <p className="small muted">Select a bar to filter the findings table.</p>
        </div>
      </div>

      {c && (
        <section className="section card">
          <div className="row-between"><h3>Row conservation</h3>
            {c.unaccounted === 0 ? <StatusChip s="passed" label="every source row accounted for" /> : <StatusChip s="failed" label={`${c.unaccounted} rows unaccounted`} />}</div>
          <div className="conservation-flow" aria-label="Source row conservation">
            <span className="node"><strong>{int(c.source_rows)}</strong> source rows</span>
            <span className="arrow" aria-hidden>→</span>
            {Object.entries(c.by_class).map(([k, n]) => <span className="node" key={k}>{int(n)} {k}</span>)}
            <span className="arrow" aria-hidden>→</span>
            <span className="node"><strong>{int(c.canonical)}</strong> canonical</span>
            <span className="node">{int(c.quarantined_rows)} quarantined</span>
            <span className={`node ${c.unaccounted ? "b-red" : ""}`} style={c.unaccounted ? { borderColor: "var(--red)", color: "var(--red)", fontWeight: 700 } : undefined}>
              {int(c.unaccounted)} unaccounted
            </span>
          </div>
        </section>
      )}

      <section className="section">
        <div className="section-head">
          <h3>Findings</h3>
          <div className="row" style={{ gap: 6 }}>
            <label className="field" style={{ flexDirection: "row", alignItems: "center" }}>Severity
              <select value={findingFilter.severity ?? ""} onChange={(e) => setFindingFilter({ ...findingFilter, severity: e.target.value || undefined })}>
                <option value="">all</option>{SEV_ORDER.map((s) => <option key={s}>{s}</option>)}
              </select></label>
            <label className="field" style={{ flexDirection: "row", alignItems: "center" }}>Group
              <select value={findingFilter.group ?? ""} onChange={(e) => setFindingFilter({ ...findingFilter, group: e.target.value || undefined })}>
                <option value="">all</option>{groups.map((s) => <option key={s}>{s}</option>)}
              </select></label>
            <label className="field" style={{ flexDirection: "row", alignItems: "center" }}>Status
              <select value={findingFilter.status ?? ""} onChange={(e) => setFindingFilter({ ...findingFilter, status: e.target.value || undefined })}>
                <option value="">all</option>{statuses.map((s) => <option key={s}>{s}</option>)}
              </select></label>
            {(findingFilter.severity || findingFilter.group || findingFilter.status) && (
              <button className="btn-link" onClick={() => setFindingFilter({})}>Clear filters</button>
            )}
          </div>
        </div>
        <p className="small muted">{filtered.length} of {view.findings.length} findings shown.</p>
        <FindingsTable findings={filtered} />
      </section>
    </div>
  );
}
