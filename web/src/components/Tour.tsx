import { useEffect, useState } from "react";
import { api } from "../api";
import { useSession, type SessionCtx, type StepId } from "../context";
import type { Finding, View } from "../types";
import { money } from "../format";

const OPEN_KEY = "ledgerlint.tour.open";
const IDX_KEY = "ledgerlint.tour.idx";

export function readTourOpen(): boolean {
  try { return sessionStorage.getItem(OPEN_KEY) === "1"; } catch { return false; }
}
export function writeTourOpen(o: boolean) {
  try { if (o) sessionStorage.setItem(OPEN_KEY, "1"); else { sessionStorage.removeItem(OPEN_KEY); sessionStorage.removeItem(IDX_KEY); } } catch { /* memory only */ }
}
function readIdx(): number {
  try { return Number(sessionStorage.getItem(IDX_KEY) ?? 0) || 0; } catch { return 0; }
}
function writeIdx(i: number) {
  try { sessionStorage.setItem(IDX_KEY, String(i)); } catch { /* memory only */ }
}

const LIVE = new Set(["open", "needs_human", "deferred", "verified_legitimate", "blocked"]);
function find(view: View, rule: string, contains = ""): Finding | undefined {
  return view.findings.find((f) => f.rule_id === rule && f.message.includes(contains) && LIVE.has(f.status));
}
function gone(view: View, rule: string, contains = "") {
  return !find(view, rule, contains);
}
function sheet(view: View, name: string) {
  for (const f of view.files) for (const s of f.sheets) if (s.name === name) return s;
  return undefined;
}

/** Propose an investigated option and approve it, as the person would with two clicks. */
async function proposeAndApprove(c: SessionCtx, rule: string, contains: string, option: string, params?: Record<string, unknown>, note?: string) {
  const f = find(c.view, rule, contains);
  if (!f) return;
  const p = await c.run(`Simulating and verifying “${option}” for ${f.rule_id}…`, (t) => api.createProposal(t, f.id, option, params));
  if (!p?.proposal_id) return;
  await c.run(`Approving ${p.proposal_id}…`, (t) => api.approve(t, p.proposal_id, note ?? "Approved during the guided demo"));
}

type TourStep = {
  screen: StepId;
  title: string;
  body: (v: View) => React.ReactNode;
  proves: string;
  action?: { label: string; run: (c: SessionCtx) => Promise<unknown> };
  done?: (v: View) => boolean;
};

const STEPS: TourStep[] = [
  {
    screen: "import",
    title: "Six messy exports from one fictional studio",
    body: (v) => {
      const rows = v.files.reduce((n, f) => n + f.sheets.reduce((m, s) => m + s.n_rows, 0), 0);
      return <>Maple &amp; Pine Studio is a synthetic 15-person design studio. You have its chart of accounts, a full-year general ledger (Excel, two sheets), a trial balance with title and total rows, a bank statement, contacts and bills: <strong>{rows.toLocaleString()} raw rows</strong>, each fingerprinted with SHA-256.</>;
    },
    proves: "Nothing is cleaned silently: every file and row is accounted for from the first screen.",
  },
  {
    screen: "mapping",
    title: "Mapping: confident where it can be, asking where it must",
    body: () => <>Five sheets were mapped automatically because every column matched with confidence ≥ 0.95. The trial balance has a single signed <code>Ending Bal</code> column, so LedgerLint will not guess whether positive means debit. <em>Export Notes</em> is proposed as “ignore”, and its rows are still counted.</>,
    proves: "Ambiguous signs and date formats are confirmed by a person and never guessed.",
    action: {
      label: "Confirm: positive balance = debit",
      run: async (c) => {
        const s = sheet(c.view, "03_trial_balance.csv");
        if (!s?.recipe) return;
        await c.run("Validating the trial balance mapping…", (t) => api.updateMapping(t, s.sheet_id, { ...s.recipe!, sign_convention: "positive_is_debit", confirmed: true, source: "human" }));
      },
    },
    done: (v) => !!sheet(v, "03_trial_balance.csv")?.recipe?.confirmed,
  },
  {
    screen: "mapping",
    title: "Commit the mapping and inspect",
    body: () => <>Committing freezes a versioned mapping recipe and builds the canonical ledger. Then 44 deterministic rules run, each citing its source: double-entry, trial balance agreement, AS 2401 journal-entry testing, ISA 520 analytics, bank evidence and destination constraints.</>,
    proves: "Findings come from rules with cited sources. No AI is involved yet.",
    action: {
      label: "Commit & run inspection",
      run: async (c) => {
        const e = await c.run("Committing mapping and running 44 rules…", (t) => api.commitMapping(t));
        if (e) c.goto("inspection");
      },
    },
    done: (v) => !!v.health,
  },
  {
    screen: "inspection",
    title: "Inspection: what is wrong, with proof",
    body: (v) => {
      const auto = v.findings.filter((f) => f.status === "auto_fixed").length;
      const blocking = v.findings.filter((f) => f.blocking && f.status !== "resolved" && f.status !== "auto_fixed").length;
      return <><strong>{v.findings.length} findings</strong>, {blocking} of them blocking. {auto} trailing-space account ID was trimmed automatically. That is the only kind of fix allowed without a person, and it can be undone. Click any evidence link to <em>Follow the Dollar</em> from the source cell to its normalized record. Row conservation shows {v.conservation?.unaccounted ?? 0} unaccounted rows.</>;
    },
    proves: "Every finding links to its exact source rows, and every source row is accounted for.",
    action: {
      label: "Follow a dollar (account 5700)",
      run: async (c) => {
        const f = find(c.view, "R01");
        const rid = f?.evidence[0]?.rid ?? f?.affected[0];
        if (rid) c.openLineage(rid);
      },
    },
  },
  {
    screen: "exceptions",
    title: "The Exception Desk: agents investigate",
    body: () => <>The investigator works one finding at a time. It uses read-only tools (journal lookup, trial balance, bank, bills) and may only choose among options the policy allows. Without an AI key, the same deterministic playbooks run and the screen says so. Agents can never change a record.</>,
    proves: "Agents gather evidence and propose. They never write.",
    action: { label: "Run agents on all findings", run: (c) => c.run("Investigating findings…", (t) => api.investigate(t)) },
    done: (v) => Object.keys(v.investigations).length > 0,
  },
  {
    screen: "exceptions",
    title: "Same amount, twice: legitimate or not?",
    body: (v) => {
      const h = find(v, "A01", "418.50");
      return <>Two Hydro payments of $418.50 five days apart look like a duplicate. Each has its own bill and bank debit, so the investigator classed them <strong>{h ? v.investigations[h.id]?.classification?.replace(/_/g, " ").toLowerCase() ?? "…" : "verified"}</strong>. Nothing is deleted. Two $12,500 payments to Northwind have <em>one</em> bill, so that pair goes to a person.</>;
    },
    proves: "Identical amounts are not proof of a duplicate. Missing evidence escalates to a person.",
  },
  {
    screen: "exceptions",
    title: "Try to delete a payment (the engine will refuse)",
    body: () => <>Deleting a genuine record, editing an amount or adding a balancing line is forbidden, even with your approval. Try it: the server refuses and records the attempt in the decision log.</>,
    proves: "The policy gate runs on the server, and human approval cannot override an invariant.",
    action: {
      label: "Attempt the forbidden deletion",
      run: async (c) => {
        const f = find(c.view, "A01", "12,500");
        if (f) await c.run("Asking the engine to delete a payment…", (t) => api.createProposal(t, f.id, "delete_dup"));
      },
    },
  },
  {
    screen: "exceptions",
    title: "Approve the evidence-backed fixes",
    body: () => <>Each fix is simulated, re-checked by an independent verifier that never sees the investigator's reasoning, then waits for you. This applies four of them: exclude the duplicated export row (J-1023), add account 5700 from trial-balance evidence, set J-1055's impossible date 2026-02-30 to the bank-confirmed 2026-02-27, and withhold J-1077, whose tax line was lost. No line is made up. You can undo any of them.</>,
    proves: "A person approves every change that touches money, and each one can be undone exactly.",
    action: {
      label: "Approve the four fixes",
      run: async (c) => {
        await proposeAndApprove(c, "I02", "", "exclude_dup");
        await proposeAndApprove(c, "R01", "", "add_account");
        await proposeAndApprove(c, "P02", "", "set_date", { date: "2026-02-27" });
        await proposeAndApprove(c, "J01", "J-1077", "quarantine");
      },
    },
    done: (v) => gone(v, "I02") && gone(v, "R01") && gone(v, "P02") && gone(v, "J01", "J-1077"),
  },
  {
    screen: "exceptions",
    title: "Your judgment on the $12,500 pair",
    body: () => <>Only a person can say whether two milestone payments were intended. In this demo you record that you saw the signed contract. The note goes into the audit trail and the exception report.</>,
    proves: "Business intent is a human decision, recorded with its reason.",
    action: {
      label: "Accept with a note",
      run: (c) => proposeAndApprove(c, "A01", "12,500", "accept", { note: "Demo: signed contract shows two milestone invoices" }, "Reviewed contract"),
    },
    done: (v) => !v.findings.some((f) => f.rule_id === "A01" && f.message.includes("12,500") && ["open", "needs_human"].includes(f.status)),
  },
  {
    screen: "reconciliation",
    title: "Held to the Light: prove what changed",
    body: (v) => {
      const r = v.reconciliation;
      return <>Baseline plus approved changes equals current, account by account. The unexplained variance is <strong>{r ? money(r.baseline_vs_current.unexplained_variance) : "—"}</strong>. The one trial-balance difference left equals the withheld journal's missing tax line exactly, and it is disclosed, not plugged.</>;
    },
    proves: "Every cent between the original books and the export is explained by an approved change.",
  },
  {
    screen: "export",
    title: "Export: ready only when it is ready",
    body: () => <>QuickBooks needs an account type for <em>Payroll Clearing</em>, which the source never had. Pick one and the ready export unlocks. The ZIP holds import files, a manifest, the exception report, the change log, the decision log and reconciliation. The generated file is parsed back in and compared. It is labeled “documentation-validated; external import not tested”, because that is the truth.</>,
    proves: "Ready exports are validated, drafts are clearly marked, and claims match what was tested.",
    action: {
      label: "Set the type & export for QuickBooks",
      run: async (c) => {
        await c.run("Setting QuickBooks type for 0420…", (t) => api.qbo(t, { account_overrides: { "0420": { type: "Other Current Liabilities", detail: "Payroll liabilities" } } }));
        const e = await c.run("Building, re-parsing and packaging the QuickBooks export…", (t) => api.exportZip(t, "qbo", "ready"));
        if (e) {
          const { downloadBase64Zip } = await import("../api");
          downloadBase64Zip(e.zip_b64, e.filename);
        }
      },
    },
    done: (v) => v.exports.some((x) => x.target === "qbo" && x.mode === "ready"),
  },
];

export default function Tour({ step, onClose }: { step: StepId; onClose: () => void }) {
  const c = useSession();
  const [i, setI] = useState(() => Math.min(readIdx(), STEPS.length - 1));
  const [min, setMin] = useState(false);
  const s = STEPS[i];
  useEffect(() => writeIdx(i), [i]);
  const go = (n: number) => {
    const k = Math.max(0, Math.min(STEPS.length - 1, n));
    setI(k);
    c.closeLineage();
    c.goto(STEPS[k].screen);
  };
  useEffect(() => {
    if (step !== s.screen && (s.screen === "import" || s.screen === "mapping" || !!c.view.health)) c.goto(s.screen);
    // only when the tour step changes
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [i]);
  const done = s.done?.(c.view) ?? false;

  if (min) {
    return (
      <button className="tour-pill" onClick={() => setMin(false)} aria-label="Open guided tour">
        Guided tour · {i + 1}/{STEPS.length}
      </button>
    );
  }
  return (
    <aside className="tour" role="dialog" aria-label="Guided tour" aria-live="polite">
      <div className="tour-head">
        <span className="eyebrow">Guided tour · step {i + 1} of {STEPS.length}</span>
        <span className="row" style={{ gap: 4 }}>
          <button className="btn-link small" onClick={() => setMin(true)}>Minimise</button>
          <button className="btn-link small" onClick={onClose} aria-label="Close tour">Close</button>
        </span>
      </div>
      <div className="tour-progress" aria-hidden><span style={{ width: `${((i + 1) / STEPS.length) * 100}%` }} /></div>
      <h3>{s.title}</h3>
      <p className="small">{s.body(c.view)}</p>
      <p className="tour-proves small"><strong>What this proves:</strong> {s.proves}</p>
      <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
        {s.action && (
          <button className={done ? "btn-ghost btn-sm" : "btn-sm"} disabled={!!c.busy} onClick={() => s.action!.run(c)}>
            {done ? "✓ Done" : s.action.label}
          </button>
        )}
        <span className="spacer" />
        <button className="btn-ghost btn-sm" disabled={i === 0} onClick={() => go(i - 1)}>Back</button>
        {i < STEPS.length - 1 ? (
          <button className="btn-sm" onClick={() => go(i + 1)} disabled={!!c.busy || (!!s.done && !done)}
            title={s.done && !done ? "Do this step first (or use the screen yourself)" : undefined}>Next</button>
        ) : (
          <button className="btn-sm" onClick={onClose}>Finish</button>
        )}
      </div>
    </aside>
  );
}
