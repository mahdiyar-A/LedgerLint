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
                Try the interactive demo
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
