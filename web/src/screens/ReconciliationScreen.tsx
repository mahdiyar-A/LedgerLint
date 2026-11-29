import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useSession } from "../context";
import { money, int } from "../format";
import { Empty, Money, StatusChip } from "../components/ui";

function Panes() {
  return (
    <svg className="panes" viewBox="0 0 260 170" aria-hidden>
      <defs>
        <linearGradient id="g1" x1="0" x2="1" y1="0" y2="1"><stop offset="0" stopColor="#E58FB8" stopOpacity=".35" /><stop offset="1" stopColor="#8E6BFF" stopOpacity=".15" /></linearGradient>
        <linearGradient id="g2" x1="0" x2="1" y1="0" y2="1"><stop offset="0" stopColor="#A9C2FF" stopOpacity=".45" /><stop offset="1" stopColor="#5B7CFF" stopOpacity=".12" /></linearGradient>
      </defs>
      <g transform="skewY(-6)">
        <rect x="20" y="30" width="170" height="120" rx="4" fill="url(#g1)" stroke="#F09BC0" strokeOpacity=".6" />
        {[0, 1, 2, 3, 4, 5].map((i) => <line key={i} x1="28" x2="182" y1={50 + i * 17} y2={50 + i * 17} stroke="#F09BC0" strokeOpacity=".45" />)}
      </g>
      <g transform="skewY(-6)">
        <rect x="70" y="50" width="180" height="125" rx="4" fill="url(#g2)" stroke="#BCD0FF" strokeOpacity=".8" />
        {[0, 1, 2, 3, 4, 5].map((i) => <line key={i} x1="78" x2="242" y1={70 + i * 17} y2={70 + i * 17} stroke="#BCD0FF" strokeOpacity=".7" />)}
        {[130, 190].map((x) => <line key={x} x1={x} x2={x} y1="58" y2="168" stroke="#BCD0FF" strokeOpacity=".6" />)}
      </g>
    </svg>
  );
}

export default function ReconciliationScreen() {
  const { view, goto, openLineage } = useSession();
  const r = view.reconciliation;
  if (!r) {
    return (
      <div>
        <section className="light-hero"><div className="content"><h2>Held to the Light</h2><p>Compare the books before and after every approved change.</p></div><Panes /></section>
        <Empty title="Reconciliation is not available yet"><p>It is computed after the mapping is committed and inspection has run.</p></Empty>
      </div>
    );
  }
  const b = r.baseline_vs_current;
  const uv = b.unexplained_variance;
  const chartData = b.by_category.filter((c) => c.base !== 0 || c.current !== 0).map((c) => ({ ...c, base: c.base / 100, current: c.current / 100 }));
  const changed = b.rows.filter((x) => x.delta !== 0 || x.explained_by.length);
  const niDelta = b.net_income.current - b.net_income.base;

  return (
    <div>
      <section className="light-hero">
        <div className="content">
          <div className="eyebrow" style={{ color: "rgba(244,241,255,.65)" }}>Step 5</div>
          <h2>Held to the Light</h2>
          <p style={{ margin: 0, color: "rgba(244,241,255,.85)" }}>
            Original normalized books against the corrected books. Any difference not explained by an approved change is unexplained variance.
          </p>
        </div>
        <Panes />
      </section>

      <div className="grid-3">
        <div className="glass">
          <div className="eyebrow">Unexplained variance</div>
          <div className={`variance ${uv === 0 ? "zero" : "nonzero"}`}>{money(uv)}</div>
          <div className="small">{uv === 0 ? "✓ Every difference is explained by an approved change" : "✕ Differences exist that no approved change explains"}</div>
        </div>
        <div className="glass">
          <div className="eyebrow">Net income</div>
          <div className="row" style={{ alignItems: "baseline", gap: 16 }}>
            <div><div className="small muted">Before</div><div style={{ fontFamily: "var(--serif)", fontSize: "1.5rem" }}><Money cents={b.net_income.base} /></div></div>
            <div><div className="small muted">After</div><div style={{ fontFamily: "var(--serif)", fontSize: "1.5rem" }}><Money cents={b.net_income.current} /></div></div>
          </div>
          <div className="small">Change <Money cents={niDelta} signed /> from {int(b.explained_changes)} approved change{b.explained_changes === 1 ? "" : "s"}</div>
        </div>
        <div className="glass">
          <div className="eyebrow">Scope</div>
          <div style={{ fontFamily: "var(--serif)", fontSize: "1.5rem" }}>{int(r.scope.included_journals)} journals included</div>
          <div className="small">{int(r.scope.withheld_journals)} withheld · Dr <Money cents={r.scope.withheld_debit} /> / Cr <Money cents={r.scope.withheld_credit} /></div>
          {Object.keys(r.scope.withheld_reasons).length > 0 && (
            <details><summary className="small">Withheld reasons</summary>
              <ul className="small">{Object.entries(r.scope.withheld_reasons).map(([j, why]) => <li key={j}><code>{j}</code>: {why}</li>)}</ul>
            </details>
          )}
        </div>
      </div>

      <section className="section grid-2">
        <div className="card">
          <h3>By category: before vs after</h3>
          {chartData.length === 0 ? <p className="muted small">No categorized balances available; chart omitted.</p> : (
            <div style={{ width: "100%", height: 280 }}>
              <ResponsiveContainer>
                <BarChart data={chartData} margin={{ left: 20, right: 10, top: 8 }}>
                  <CartesianGrid vertical={false} stroke="#E2DACA" />
                  <XAxis dataKey="category" tick={{ fontSize: 12 }} />
                  <YAxis tick={{ fontSize: 11 }} tickFormatter={(v: number) => money(Math.round(v * 100)).replace(".00", "")} width={90} />
                  <Tooltip formatter={(v: number) => money(Math.round(v * 100))} />
                  <Legend />
                  <Bar dataKey="base" name="Before" fill="#B9A6F0" radius={[3, 3, 0, 0]} />
                  <Bar dataKey="current" name="After" fill="#2347C5" radius={[3, 3, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
          <div className="table-wrap" style={{ marginTop: 10 }}>
            <table className="table-compact">
              <thead><tr><th>Category</th><th className="num">Before</th><th className="num">After</th><th className="num">Delta</th></tr></thead>
              <tbody>{b.by_category.map((c) => (
                <tr key={c.category}><td>{c.category}</td><td className="num"><Money cents={c.base} /></td><td className="num"><Money cents={c.current} /></td><td className="num"><Money cents={c.delta} signed /></td></tr>
              ))}</tbody>
            </table>
          </div>
        </div>
        <div className="card">
          <h3>Assurance checks</h3>
          {r.checks.length === 0 ? <p className="muted small">No checks reported.</p> : (
            <ul className="check-list">
              {r.checks.map((c, i) => (
                <li key={i}><StatusChip s={c.status} /><div><strong className="small">{c.name}</strong><div className="small muted">{c.detail}</div></div></li>
              ))}
            </ul>
          )}
          <h4 style={{ marginTop: 14 }}>Bank evidence</h4>
          {r.bank.available ? (
            <p className="small">Cash accounts {r.bank.cash_accounts.map((a) => <code key={a} style={{ marginRight: 4 }}>{a}</code>)} · {int(r.bank.matched)} matched · {int(r.bank.unmatched_bank)} bank lines unmatched · {int(r.bank.unmatched_gl)} GL cash lines unmatched</p>
          ) : <p className="small"><StatusChip s="not_applicable" /> No bank file mapped; bank matching not tested.</p>}
          <h4 style={{ marginTop: 14 }}>Last export re-parse</h4>
          {r.last_export_reparse ? (
            <p className="small"><StatusChip s={r.last_export_reparse.status} /> {r.last_export_reparse.target}: {r.last_export_reparse.detail} ({r.last_export_reparse.per_account_mismatches} per-account mismatches)</p>
          ) : <p className="small"><StatusChip s="not_tested" /> No export yet. <button className="btn-link" onClick={() => goto("export")}>Go to export</button></p>}
        </div>
      </section>

      <section className="section">
        <div className="section-head"><h3>Before / after by account</h3><span className="small muted">{changed.length} of {b.rows.length} accounts changed</span></div>
        {b.rows.length === 0 ? <Empty title="No account balances" /> : (
          <div className="table-wrap" style={{ maxHeight: 520 }}>
            <table className="table-compact">
              <thead><tr><th>Account</th><th>Category</th><th className="num">Before Dr</th><th className="num">Before Cr</th><th className="num">After Dr</th><th className="num">After Cr</th><th className="num">Delta</th><th>Explained by</th></tr></thead>
              <tbody>
                {b.rows.map((x) => (
                  <tr key={x.account_id} className={x.delta !== 0 ? "row-active" : ""}>
                    <td><code>{x.account_id}</code> {x.name}</td>
                    <td className="small">{x.category ?? <span className="muted">uncategorized</span>}</td>
                    <td className="num"><Money cents={x.base_debit} /></td><td className="num"><Money cents={x.base_credit} /></td>
                    <td className="num"><Money cents={x.cur_debit} /></td><td className="num"><Money cents={x.cur_credit} /></td>
                    <td className="num"><strong><Money cents={x.delta} signed /></strong></td>
                    <td className="small">{x.explained_by.length ? x.explained_by.map((c) => {
                      const ch = view.changes.find((y) => y.id === c);
                      return <div key={c}><code>{c}</code>{ch?.affected[0] && <> · <button className="btn-link" onClick={() => openLineage(ch.affected[0])}>trace</button></>}</div>;
                    }) : x.delta !== 0 ? <span className="badge b-red">unexplained</span> : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="section">
        <div className="section-head"><h3>GL vs trial balance</h3>
          {r.tb_comparison.available && <span className="small">{r.tb_comparison.matched} matched · {r.tb_comparison.mismatched} mismatched</span>}</div>
        {!r.tb_comparison.available ? <p className="small"><StatusChip s="not_applicable" /> No trial balance mapped; comparison not performed.</p> : (
          <div className="table-wrap" style={{ maxHeight: 420 }}>
            <table className="table-compact">
              <thead><tr><th>Account</th><th className="num">GL net</th><th className="num">TB closing</th><th className="num">Difference</th><th>Status</th></tr></thead>
              <tbody>{r.tb_comparison.rows.map((x) => (
                <tr key={x.account_id}><td><code>{x.account_id}</code></td><td className="num"><Money cents={x.gl_net} /></td><td className="num"><Money cents={x.tb_closing} /></td><td className="num"><Money cents={x.diff} signed /></td><td><StatusChip s={x.status} /></td></tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
