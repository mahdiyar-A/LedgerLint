import { useRef, useState } from "react";
import { BrandMark } from "./ui";

function HeroArt() {
  // Original illustration: a ruled ledger sheet, a paper tag and a cobalt thread tying them together.
  const rows = Array.from({ length: 11 }, (_, i) => 70 + i * 26);
  return (
    <svg viewBox="0 0 520 400" role="img" aria-label="Illustration: a ledger sheet with an amount tag tied to it by a blue thread">
      <defs>
        <linearGradient id="pg" x1="0" x2="1" y1="0" y2="1">
          <stop offset="0" stopColor="#F6EEDC" />
          <stop offset="1" stopColor="#E7DABF" />
        </linearGradient>
        <linearGradient id="amb" x1="0" x2="1">
          <stop offset="0" stopColor="#E9B95A" stopOpacity=".85" />
          <stop offset="1" stopColor="#C98A22" stopOpacity=".75" />
        </linearGradient>
        <filter id="sh" x="-20%" y="-20%" width="140%" height="140%">
          <feDropShadow dx="0" dy="14" stdDeviation="14" floodColor="#000" floodOpacity=".45" />
        </filter>
      </defs>
      <g transform="rotate(-5 260 200)" filter="url(#sh)">
        <rect x="110" y="30" width="360" height="330" rx="4" fill="url(#pg)" />
        {rows.map((y) => (
          <line key={y} x1="110" x2="470" y1={y} y2={y} stroke="#9AA8C8" strokeOpacity=".45" strokeWidth="1" />
        ))}
        <line x1="150" x2="150" y1="30" y2="360" stroke="#C0504A" strokeOpacity=".5" />
        <line x1="360" x2="360" y1="30" y2="360" stroke="#C0504A" strokeOpacity=".35" />
        <line x1="415" x2="415" y1="30" y2="360" stroke="#C0504A" strokeOpacity=".35" />
        {rows.slice(0, 10).map((y, i) => (
          <g key={i} opacity=".55">
            <rect x="162" y={y + 8} width={60 + ((i * 37) % 110)} height="6" rx="3" fill="#6E685D" />
            <rect x={372} y={y + 8} width={30} height="6" rx="3" fill="#6E685D" />
          </g>
        ))}
        <rect x="150" y={70 + 26 * 5} width="320" height="26" fill="url(#amb)" />
        <circle cx="440" cy="52" r="6" fill="#1a1a1a" opacity=".55" />
      </g>
      <path d="M432 60 C 520 140, 300 160, 330 250 S 180 300, 120 330" fill="none" stroke="#2347C5" strokeWidth="6" strokeLinecap="round" />
      <path d="M432 60 C 520 140, 300 160, 330 250 S 180 300, 120 330" fill="none" stroke="#6F8CF0" strokeWidth="1.5" strokeDasharray="3 5" strokeLinecap="round" />
      <g transform="rotate(-9 90 330)" filter="url(#sh)">
        <path d="M30 300 h150 l6 8 -6 8 6 8 -6 8 6 8 -6 8 h-150 z" fill="#F1E6CF" />
        <line x1="40" x2="176" y1="312" y2="312" stroke="#C0504A" strokeOpacity=".45" />
        <line x1="40" x2="176" y1="342" y2="342" stroke="#C0504A" strokeOpacity=".45" />
        <circle cx="48" cy="327" r="6" fill="#0E1528" />
        <text x="66" y="334" fontFamily="Fraunces, Georgia, serif" fontSize="20" fontWeight="600" fill="#1B1A17">traced ✓</text>
      </g>
    </svg>
  );
}

const PROCESS: [string, string, string][] = [
  ["1. Collect exports", "Chart of accounts, general ledger detail, trial balances (closing, and opening if you have it), bank statements, vendors and bills. Every source row is counted and classified; files are hashed and never modified.", "You upload; engine counts"],
  ["2. Map columns", "Headers like 'Acct #', 'Dr', 'Txn Date' are matched to canonical fields. Signed amounts and ambiguous date formats always need your confirmation.", "Matcher and mapping agent propose; you confirm"],
  ["3. Chart integrity", "Duplicate or missing account IDs, unknown account types, accounts whose balance sits on the wrong side for their type, postings to parent (header) accounts.", "Engine"],
  ["4. Journals balance", "Every journal's debits equal its credits, dates fall inside the period, lines use accounts that exist, no line has both a debit and a credit.", "Engine"],
  ["5. Tie out the trial balance", "Opening balance plus period activity must equal the closing trial balance, account by account. If opening balances are missing, that is reported as its own finding instead of a wall of mismatches.", "Engine"],
  ["6. Clear holding accounts", "Balances left in suspense, clearing, 'Ask my accountant' or uncategorized accounts are surfaced, because they must be resolved before a migration.", "Engine flags; you decide"],
  ["7. Investigate", "For findings that need judgment (a possible duplicate, a misdated entry, an unknown account), the investigator pulls evidence from bank lines, bills and related journals.", "Investigator agent, read-only"],
  ["8. Approve corrections", "Typed changes (reclassify a line, set a date, exclude a proven duplicate representation, add an account backed by evidence) are simulated and verified before you approve them. Undo is exact.", "You approve; verifier checks"],
  ["9. Reconcile and export", "Before/after balances must agree except for approved changes. The export is re-parsed and compared to the corrected ledger before it is called ready.", "Engine; you download"],
];

const AGENTS = [
  {
    name: "Mapping agent",
    sees: "Headers and redacted value shapes (digits shown as 9, letters as a), plus parse rates. Never the actual values.",
    does: "Proposes a record type and a field for each column. Its proposal is validated exactly like a manual mapping and compared with the deterministic matcher.",
    cannot: "Auto-confirm on its own. If it disagrees with the matcher, confidence is capped at 0.7 and you decide.",
  },
  {
    name: "Investigator agent",
    sees: "One finding, the rule that raised it, and only what its read-only tools return (journal lines, bank matches, bills, account history).",
    does: "Must call at least one tool, then returns a typed resolution (for example EVIDENCE_SUPPORTS_FIX or NEEDS_HUMAN_JUDGMENT) and may recommend one of the options the rule's playbook allows.",
    cannot: "Change data, invent an option, or pick a forbidden action. The more conservative of its answer and the playbook's wins.",
  },
  {
    name: "Verifier agent",
    sees: "A proposed change, its simulated before/after effect, and the deterministic checks' results.",
    does: "Gives an independent second opinion before you approve a monetary change.",
    cannot: "Overrule a failed deterministic check. If it objects, approving needs a written override reason, which is logged.",
  },
  {
    name: "Rules engine and policy gate (not AI)",
    sees: "All canonical records.",
    does: "Runs 44 cited checks, decides which findings block a ready export, enforces the change-type allowlist, and marks an approval stale if the data changed underneath it.",
    cannot: "Be bypassed. Changing an amount, adding a balancing line or deleting a record is refused for everyone, with or without approval.",
  },
];

const ACCOUNTABILITY: [string, string, string][] = [
  ["Complete workflow, input to action", "Upload, map, check, investigate, approve, reconcile, export an import-ready ZIP. Any CSV or Excel export works, not only the demo files.", "The five screens; the export ZIP"],
  ["Typed, inspectable decisions", "Six decision types (mapping, finding classification, investigation resolution, human escalation, correction action, export eligibility), each with actor, model, confidence, evidence, alternatives and reason codes.", "Decision log; reports/decisions.json in every export"],
  ["Structured judgment", "Agents answer in strict JSON schemas with enumerated outcomes. Malformed output is retried, then falls back to the deterministic result.", "Investigation panel shows mode: live or fallback"],
  ["Appropriate use of LLMs", "Arithmetic, balancing and policy are deterministic. Models are used only where judgment helps: unusual headers and weighing evidence. AI only receives redacted or minimal context.", "Each decision names its actor"],
  ["Permissions", "Agents have read-only tools. A policy gate allowlists change types; three are forbidden for everyone.", "Proposal card: policy verdict"],
  ["Confidence thresholds", "Mappings auto-confirm only at 0.95 or above with nothing ambiguous; agent/matcher disagreement caps at 0.7. Only one non-monetary fix (trimming ID whitespace) can apply automatically.", "Mapping screen confidence pills"],
  ["Human escalation", "Signed amounts, ambiguous dates, monetary changes and any agent/playbook disagreement go to a person. Deferred blocking findings still block a ready export.", "Exception Desk"],
  ["Action tracking and undo", "Every change set records before/after, approver and note. Undo applies the exact inverse and refuses if records changed since.", "Changes list; audit trail"],
  ["Failure recovery", "Time budgets (20 s mapping, 50 s investigation), retries, provider fallbacks, stale-approval detection (409), and draft exports clearly prefixed DRAFT_.", "Fallback labels; export manifest"],
];

const LIMITS = [
  "Import files follow QuickBooks Online Canada's published CSV templates, but have not been imported into a live QuickBooks company as part of this project.",
  "One entity and one currency per session. No multi-currency revaluation, consolidation or intercompany eliminations.",
  "No accounts or sign-in: the session lives in your browser tab and is lost when you close it. Public demo, so use synthetic data only.",
  "Live model output varies between runs. The deterministic result is always shown alongside it, and the more conservative answer wins.",
  "Agents see redacted shapes and selected records, so they can miss context a person reading the full ledger would see.",
  "Rules check internal consistency, not whether a transaction is commercially right, tax treatment, or fraud.",
  "Some spec conventions are deliberately not enforced, such as account-number ranges per account class.",
  "Large files are limited by the serverless function's memory and time limits.",
];

const TESTED = [
  "80 automated tests, including failure cases: malformed agent output, time-outs, stale approvals, forbidden actions, tampered session tokens.",
  "Public sample ledgers (ZeraBooks, CC BY 4.0): six clean companies raise no false accounting findings; 15 of 17 deliberately broken sets are caught, and the two not caught are documented as out of scope.",
  "End-to-end runs against this live site with real model calls: mapping, investigation, verification, approval, undo and export.",
  "A recorded wrong decision is kept in the test report: the live mapping agent once under-reported its confidence and blocked a correct mapping, which led to the agreement rule above.",
];

export default function Landing({
  busy, onUpload, onDemo,
}: { busy: string | null; onUpload: (files: File[]) => void; onDemo: () => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const pick = (list: FileList | null) => {
    const files = list ? Array.from(list) : [];
    if (files.length) onUpload(files);
  };
  return (
    <div>
      {busy && (
        <div className="busy" role="status" aria-live="polite">
          <span className="bar" aria-hidden /> {busy}
        </div>
      )}
      <section className="hero">
        <div className="wrap hero-inner">
          <div>
            <span className="brand"><BrandMark light /> LedgerLint</span>
            <h1>
              The debugger for your books. <em>Know what changed. Know why.</em>
            </h1>
            <p className="lede">
              Upload chart of accounts, general ledger, trial balance, bank, vendor and bill exports. LedgerLint maps the columns,
              runs deterministic accounting checks, lets AI agents investigate what looks wrong, and puts every change in front of
              you before it reaches an import file.
            </p>
            <div
              className={`cta ${over ? "over" : ""}`}
              onDragOver={(e) => { e.preventDefault(); setOver(true); }}
              onDragLeave={() => setOver(false)}
              onDrop={(e) => { e.preventDefault(); setOver(false); pick(e.dataTransfer.files); }}
            >
              <input
                ref={input} id="landing-upload" className="hidden-input" type="file" multiple accept=".csv,.xlsx"
                onChange={(e) => { pick(e.target.files); e.target.value = ""; }}
              />
              <button className="btn-primary" onClick={() => input.current?.click()} disabled={!!busy}>
                Upload financial files
              </button>
              <button className="btn-outline-light" onClick={onDemo} disabled={!!busy}>
                Take the guided demo
              </button>
            </div>
            <p className="warn">
              Public demo: synthetic data only. Do not upload confidential data. Nothing is stored on the server; your session lives in this browser tab.
            </p>
          </div>
          <div className="hero-art"><HeroArt /></div>
        </div>
      </section>

      <section className="wrap section">
        <div className="eyebrow">How it works</div>
        <h2>Three steps, every one inspectable</h2>
        <div className="steps3" style={{ marginTop: 16 }}>
          <div>
            <div className="n">1</div>
            <h3>Map</h3>
            <p className="muted">Unusual headers, ambiguous sign conventions and date formats are proposed, explained with confidence, and confirmed by you before anything is parsed.</p>
          </div>
          <div>
            <div className="n">2</div>
            <h3>Inspect &amp; investigate</h3>
            <p className="muted">Deterministic rules check chart of accounts, journals and trial balance. Agents gather evidence from bank and bills and propose typed, reversible changes for your approval.</p>
          </div>
          <div>
            <div className="n">3</div>
            <h3>Reconcile &amp; export</h3>
            <p className="muted">Before/after balances must agree except for changes you approved. Then export QuickBooks Online Canada CSVs, a generic canonical CSV, or your own template as a ZIP.</p>
          </div>
        </div>
      </section>

      <section className="wrap section" id="process">
        <div className="eyebrow">The work it supports</div>
        <h2>The cleanup an accountant already does, in the same order</h2>
        <p className="muted" style={{ maxWidth: 760 }}>
          Before books move to a new system, or before a period is closed, someone has to prove the exports are complete and
          internally consistent. Practitioner cleanup checklists describe the same steps again and again. LedgerLint follows them
          and says at each step who acts: the deterministic engine, an agent, or you.
        </p>
        <div className="card land-table" style={{ marginTop: 12 }}>
          <table>
            <thead>
              <tr><th>Step</th><th>What is checked or done</th><th>Who acts</th></tr>
            </thead>
            <tbody>
              {PROCESS.map(([step, what, who]) => (
                <tr key={step}><td><strong>{step}</strong></td><td>{what}</td><td>{who}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="muted" style={{ marginTop: 8, fontSize: ".85rem" }}>
          Each of the 44 rules names its source (accounting principle, destination import rule, or practitioner guidance) in the rule catalogue.
        </p>
      </section>

      <section className="wrap section" id="agents">
        <div className="eyebrow">Agents</div>
        <h2>Three agents, each with a narrow job and no write access</h2>
        <p className="muted" style={{ maxWidth: 760 }}>
          Agents read, compare and recommend. Only typed change sets that you approve can change a record, and the policy gate
          checks every one. Every step also runs without AI: if no model is configured, or a model fails, the deterministic
          result is shown and labelled as such.
        </p>
        <div className="grid-2" style={{ marginTop: 12 }}>
          {AGENTS.map((a) => (
            <div className="card" key={a.name}>
              <h3>{a.name}</h3>
              <p><strong>Sees:</strong> {a.sees}</p>
              <p><strong>Does:</strong> {a.does}</p>
              <p className="muted"><strong>Cannot:</strong> {a.cannot}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="wrap section" id="accountable-ai">
        <div className="eyebrow">Accountable AI</div>
        <h2>How each accountability requirement is met</h2>
        <p className="muted" style={{ maxWidth: 760 }}>
          The hackathon asks for agents that act inside a complete workflow, make typed and inspectable decisions, respect
          permissions and confidence thresholds, escalate to people, and recover from failure. This is where each one lives in
          LedgerLint, so you can check it in the app rather than take our word for it.
        </p>
        <div className="card land-table" style={{ marginTop: 12 }}>
          <table>
            <thead>
              <tr><th>Requirement</th><th>How LedgerLint does it</th><th>Where to see it</th></tr>
            </thead>
            <tbody>
              {ACCOUNTABILITY.map(([req, how, where]) => (
                <tr key={req}><td><strong>{req}</strong></td><td>{how}</td><td className="muted">{where}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="wrap section grid-2" id="limits">
        <div className="card">
          <h3>Known limitations</h3>
          <ul className="proof">
            {LIMITS.map((l) => <li key={l}>{l}</li>)}
          </ul>
        </div>
        <div className="card">
          <h3>How it was tested</h3>
          <ul className="proof">
            {TESTED.map((l) => <li key={l}>{l}</li>)}
          </ul>
        </div>
      </section>

      <section className="wrap section">
        <div className="motifs">
          <div className="motif motif-desk">
            <h3>The Exception Desk</h3>
            <p>Findings that need judgment, with evidence, options and risk. Forbidden actions stay locked even with approval.</p>
          </div>
          <div className="motif motif-dollar">
            <h3>Follow the Dollar</h3>
            <p style={{ color: "rgba(246,243,235,.8)" }}>Trace any amount from source file and row, through mapping and approved changes, to the exact export row.</p>
          </div>
          <div className="motif motif-light">
            <h3>Held to the Light</h3>
            <p style={{ color: "rgba(244,241,255,.8)" }}>Compare the books before and after. Every difference must be explained by an approved change.</p>
          </div>
        </div>
      </section>

      <section className="wrap section grid-2">
        <div className="card">
          <h3>Proof of integrity</h3>
          <ul className="proof">
            <li>Every source row is accounted for: data, header, blank, total, title or quarantined. Unaccounted rows are reported, never hidden.</li>
            <li>Raw files are hashed (SHA-256) and never modified; corrections are typed change sets with before/after and undo.</li>
            <li>Monetary changes need human approval, pass independent verification, and go stale if the data changes underneath them.</li>
            <li>Exports are re-parsed and compared to the corrected ledger, account by account.</li>
            <li>Every automated decision is logged with actor, model, confidence and reason codes.</li>
          </ul>
        </div>
        <div className="card">
          <h3>Supported formats</h3>
          <p>CSV and Excel (.xlsx), multiple files and sheets per session: chart of accounts, general ledger / journal lines, trial balance, bank transactions, vendors/customers, bills.</p>
          <h3 style={{ marginTop: 16 }}>What LedgerLint is not</h3>
          <p className="muted">
            Not an accounting system, an auditor, a tax adviser or a guaranteed fraud detector. It never touches live books: it reads exports and writes import files you review.
            Independent product, no affiliation with Intuit.
          </p>
        </div>
      </section>
    </div>
  );
}
