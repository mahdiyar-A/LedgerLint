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
    title: "Six messy exports",
    body: (v) => {
      const rows = v.files.reduce((n, f) => n + f.sheets.reduce((m, s) => m + s.n_rows, 0), 0);
      return <>A year of books from Maple &amp; Pine, a fictional design studio: chart of accounts, general ledger, trial balance, bank, vendors and bills. <strong>{rows.toLocaleString()} rows</strong>, all accounted for.</>;
    },
    proves: "Nothing is dropped or cleaned silently.",
  },
  {
    screen: "mapping",
    title: "Mapping: sure, or it asks",
    body: () => <>Five sheets mapped themselves. The trial balance has one signed balance column, so LedgerLint asks which sign means debit instead of guessing.</>,
    proves: "Ambiguous data is never guessed.",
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
    title: "Run the checks",
    body: () => <>44 accounting checks run on the whole ledger: balanced journals, trial balance tie-out, valid dates, unknown accounts, suspicious duplicates.</>,
    proves: "Problems are found by fixed rules, not by AI guesses.",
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
    title: "What's wrong, with proof",
    body: (v) => {
      const auto = v.findings.filter((f) => f.status === "auto_fixed").length;
      const blocking = v.findings.filter((f) => f.blocking && f.status !== "resolved" && f.status !== "auto_fixed").length;
      return <><strong>{v.findings.length} findings</strong>, {blocking} blocking export. {auto ? `${auto} trivial fix (a stray space in an account ID) was applied automatically. ` : ""}Click any evidence link to trace it back to the source row.</>;
    },
    proves: "Every finding points to the exact rows behind it.",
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
    title: "Agents investigate",
    body: () => <>For each finding, an agent looks up the journals, bank lines and bills, explains what happened and suggests a fix. It can read, not write.</>,
    proves: "Agents gather evidence. They can't change your books.",
    action: { label: "Run agents on all findings", run: (c) => c.run("Investigating findings…", (t) => api.investigate(t)) },
    done: (v) => Object.keys(v.investigations).length > 0,
  },
  {
    screen: "exceptions",
    title: "Same amount, twice: legitimate or not?",
    body: (v) => {
      const h = find(v, "A01", "418.50");
      return <>Two $418.50 Hydro payments each have their own bill and bank debit: <strong>{h ? v.investigations[h.id]?.classification?.replace(/_/g, " ").toLowerCase() ?? "…" : "verified"}</strong>. Two $12,500 Northwind payments share <em>one</em> bill, so that goes to you.</>;
    },
    proves: "Missing evidence goes to a person.",
  },
  {
    screen: "exceptions",
    title: "Try to delete a payment",
    body: () => <>Deleting records, editing amounts and plugging balances are blocked, even if you approve. Try it.</>,
    proves: "Some actions are off-limits for everyone.",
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
    body: () => <>Each fix is double-checked by a second agent, then waits for you: remove a duplicated row, add a missing account, correct an impossible date, and hold back a journal that lost its tax line.</>,
    proves: "You approve every money change, and can undo it.",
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
    body: () => <>Only you know whether two milestone payments were intended. Record why, and the note goes into the audit trail.</>,
    proves: "Judgment calls stay human, with a reason on record.",
    action: {
      label: "Accept with a note",
      run: (c) => proposeAndApprove(c, "A01", "12,500", "accept", { note: "Demo: signed contract shows two milestone invoices" }, "Reviewed contract"),
    },
    done: (v) => !v.findings.some((f) => f.rule_id === "A01" && f.message.includes("12,500") && ["open", "needs_human"].includes(f.status)),
  },
  {
    screen: "reconciliation",
    title: "Prove what changed",
    body: (v) => {
      const r = v.reconciliation;
      return <>Original books plus approved changes equal the result, account by account. Unexplained difference: <strong>{r ? money(r.baseline_vs_current.unexplained_variance) : "—"}</strong>.</>;
    },
    proves: "Every cent is explained.",
  },
  {
    screen: "export",
    title: "Export",
    body: () => <>QuickBooks needs a type for <em>Payroll Clearing</em>. Pick one and the export unlocks: import files plus the change log, decision log and reconciliation in one ZIP.</>,
    proves: "Nothing exports as ready until it is.",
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
      <p className="tour-proves small"><strong>Why it matters:</strong> {s.proves}</p>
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
