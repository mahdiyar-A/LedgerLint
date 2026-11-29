import { useSession, type StepId } from "../context";
import { api } from "../api";
import { BrandMark } from "./ui";
import LineageDrawer from "./LineageDrawer";
import RulesDrawer from "./RulesDrawer";
import ImportScreen from "../screens/ImportScreen";
import MappingScreen from "../screens/MappingScreen";
import InspectionScreen from "../screens/InspectionScreen";
import ExceptionsScreen from "../screens/ExceptionsScreen";
import ReconciliationScreen from "../screens/ReconciliationScreen";
import ExportScreen from "../screens/ExportScreen";
import type { Stage } from "../types";

const STEPS: { id: StepId; label: string }[] = [
  { id: "import", label: "Import" },
  { id: "mapping", label: "Mapping" },
  { id: "inspection", label: "Inspection" },
  { id: "exceptions", label: "Exceptions" },
  { id: "reconciliation", label: "Reconciliation" },
  { id: "export", label: "Export" },
];

// stage progress at which each step counts as complete
const DONE_AT = [1, 2, 3, 5, 5, 6];

const STAGE_PROGRESS: Record<Stage, number> = { empty: 0, uploaded: 1, mapped: 2, inspected: 3, review: 4, reconciled: 5, exported: 6 };

export function isCommitted(stage: Stage) {
  return STAGE_PROGRESS[stage] >= 2;
}

export default function Workbench({
  step, setStep, onReset, lineageRid, closeLineage, rulesOpen, closeRules, tourOpen, setTourOpen,
}: {
  step: StepId; setStep: (s: StepId) => void; onReset: () => void;
  lineageRid: string | null; closeLineage: () => void; rulesOpen: boolean; closeRules: () => void;
  tourOpen: boolean; setTourOpen: (o: boolean) => void;
}) {
  const { view, busy, run } = useSession();
  const committed = isCommitted(view.stage);
  const progress = STAGE_PROGRESS[view.stage] ?? 0;
  const enabled = (id: StepId) => {
    if (id === "import") return true;
    if (id === "mapping") return view.files.length > 0;
    return committed;
  };
  const why = (id: StepId) =>
    id === "mapping" ? "Upload at least one file first" : "Commit the mapping first to run inspection";

  const models = Object.entries(view.ai.models ?? {});
  const aiLabel =
    view.ai.mode === "live"
      ? `Live AI: ${models.length ? models.map(([role, m]) => `${role} ${m}`).join(", ") : "configured"}`
      : "Deterministic mode — AI agents not configured";
  const sheetCount = view.files.reduce((n, f) => n + f.sheets.length, 0);

  const toggleConsent = (checked: boolean) =>
    run(checked ? "Enabling AI agents for this session…" : "Disabling AI agents…", (t) =>
      api.settings(t, { ...view.settings, ai_consent: checked }),
    );

  return (
    <div>
      <header className="wb-header">
        <div className="wrap">
          <span className="brand"><BrandMark light /> LedgerLint</span>
          <div className="meta" aria-label="Session details">
            <span className="badge" title={view.session_id}>Session {view.session_id.slice(0, 8)}</span>
            <span className="badge">{view.files.length} file{view.files.length === 1 ? "" : "s"} · {sheetCount} sheet{sheetCount === 1 ? "" : "s"}</span>
            <span className="badge">Stage: {view.stage}</span>
            <span className={`badge ${view.ai.mode === "live" ? "b-cobalt" : ""}`} title={view.ai.note}>{aiLabel}</span>
            {view.demo && <span className="badge b-amber">Synthetic demo</span>}
            {view.demo && !tourOpen && (
              <button className="btn-outline-light btn-sm" onClick={() => setTourOpen(true)}>Guided tour</button>
            )}
          </div>
          <div className="spacer" />
          <label className="toggle" title={view.ai.available ? "Send relevant excerpts of this session to the configured AI provider" : "No AI provider is configured on the server"}>
            <input type="checkbox" checked={!!view.ai.consent} disabled={!!busy || !view.ai.available}
              onChange={(e) => toggleConsent(e.target.checked)} />
            AI consent{!view.ai.available && " (unavailable)"}
          </label>
          <button className="btn-outline-light btn-sm" onClick={() => {
            if (window.confirm("Reset clears this session from the browser tab. Continue?")) onReset();
          }}>
            Reset
          </button>
        </div>
      </header>
      <nav className="stepper" aria-label="Workflow steps">
        <ol>
          {STEPS.map((s, i) => {
            const ok = enabled(s.id);
            const done = progress >= DONE_AT[i] && s.id !== step;
            return (
              <li key={s.id} className={done ? "done" : ""}>
                <button
                  aria-current={step === s.id ? "step" : undefined}
                  disabled={!ok}
                  title={ok ? undefined : why(s.id)}
                  onClick={() => setStep(s.id)}
                >
                  <span className="idx" aria-hidden>{done ? "✓" : i + 1}</span>
                  {s.label}
                  {done && <span style={{ position: "absolute", left: -9999 }}>(done)</span>}
                </button>
              </li>
            );
          })}
        </ol>
      </nav>
      {busy && (
        <div className="busy" role="status" aria-live="polite">
          <span className="bar" aria-hidden /> {busy}
        </div>
      )}
      <div className="wrap screen">
        {step === "import" && <ImportScreen />}
        {step === "mapping" && <MappingScreen />}
        {step === "inspection" && <InspectionScreen />}
        {step === "exceptions" && <ExceptionsScreen />}
        {step === "reconciliation" && <ReconciliationScreen />}
        {step === "export" && <ExportScreen />}
      </div>
      {lineageRid && <LineageDrawer rid={lineageRid} onClose={closeLineage} />}
      {rulesOpen && <RulesDrawer onClose={closeRules} />}
    </div>
  );
}
