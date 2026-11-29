import { useMemo, useState } from "react";
import { useSession } from "../context";
import { Drawer, StatusChip } from "./ui";

export default function RulesDrawer({ onClose }: { onClose: () => void }) {
  const { view } = useSession();
  const [q, setQ] = useState("");
  const na = new Set(view.health?.not_applicable ?? []);
  const rules = useMemo(() => {
    const s = q.trim().toLowerCase();
    return view.rules.filter((r) => !s || `${r.id} ${r.title} ${r.group} ${r.basis}`.toLowerCase().includes(s));
  }, [view.rules, q]);
  return (
    <Drawer title="Rules catalog" eyebrow={`${view.rules.length} deterministic rules`} onClose={onClose} labelId="rules-title">
      <label className="field" style={{ marginBottom: 12 }}>
        Search rules
        <input type="text" value={q} onChange={(e) => setQ(e.target.value)} placeholder="id, title, group, basis" />
      </label>
      {rules.length === 0 && <p className="muted">No rules match.</p>}
      <div className="stack">
        {rules.map((r) => (
          <div key={r.id} className="card-flat">
            <div className="row-between">
              <strong><code>{r.id}</code> {r.title}</strong>
              <span className="row" style={{ gap: 6 }}>
                <span className="badge">{r.group}</span>
                <span className="badge b-cobalt">{r.basis_type.replace("_", " ")}</span>
                {na.has(r.id) && <StatusChip s="not_applicable" />}
              </span>
            </div>
            <p className="small" style={{ margin: "6px 0 2px" }}>{r.basis}</p>
            <div className="small muted">Source: {r.source || "—"} · default severity {r.severity}</div>
          </div>
        ))}
      </div>
    </Drawer>
  );
}
