import { useEffect, useRef, type ReactNode } from "react";
import { display, humanize, money } from "../format";

export function Money({ cents, signed, className }: { cents: number | null | undefined; signed?: boolean; className?: string }) {
  return <span className={`money ${className ?? ""}`}>{money(cents, { signed })}</span>;
}

const SEV: Record<string, string> = { critical: "b-red", high: "b-red", medium: "b-amber", low: "b-cobalt", info: "b-grey" };
export function SeverityBadge({ s }: { s: string }) {
  return (
    <span className={`badge ${SEV[s] ?? "b-grey"}`}>
      <span className="dot" aria-hidden /> {s}
    </span>
  );
}

const STATUS: Record<string, string> = {
  open: "b-amber", needs_human: "b-amber", blocked: "b-red", deferred: "b-grey",
  auto_fixed: "b-green", resolved: "b-green", verified_legitimate: "b-green",
  passed: "b-green", pass: "b-green", match: "b-green", allowed: "b-green", applied: "b-green", ready: "b-green",
  failed: "b-red", fail: "b-red", mismatch: "b-red", forbidden: "b-red", rejected: "b-grey", stale: "b-amber",
  requires_approval: "b-amber", escalate: "b-amber", draft_only: "b-amber", proposed: "b-cobalt",
  not_applicable: "b-grey", not_tested: "b-violet", unverified: "b-amber", unavailable: "b-grey",
  no_tb: "b-grey", tb_only: "b-amber", low: "b-green", medium: "b-amber", high: "b-red",
  live: "b-cobalt", deterministic: "b-grey", fallback: "b-amber",
};
const ICON: Record<string, string> = {
  passed: "✓", pass: "✓", match: "✓", resolved: "✓", auto_fixed: "✓", verified_legitimate: "✓", applied: "✓", allowed: "✓", ready: "✓",
  failed: "✕", fail: "✕", mismatch: "✕", blocked: "⛔", forbidden: "⛔",
  not_applicable: "–", not_tested: "?", unverified: "!", open: "●", needs_human: "!", escalate: "!", stale: "⟲",
};
export function StatusChip({ s, label }: { s: string | null | undefined; label?: string }) {
  if (!s) return <span className="badge b-grey">—</span>;
  return (
    <span className={`badge ${STATUS[s] ?? "b-grey"}`}>
      {ICON[s] && <span aria-hidden>{ICON[s]}</span>}
      {label ?? humanize(s)}
    </span>
  );
}

export function ConfPill({ c }: { c: number | null | undefined }) {
  if (c === null || c === undefined) return null;
  const cls = c >= 0.85 ? "conf-hi" : c >= 0.6 ? "conf-mid" : "conf-lo";
  const word = c >= 0.85 ? "high" : c >= 0.6 ? "medium" : "low";
  return (
    <span className={`pill-conf ${cls}`} title={`Confidence ${word}`}>
      {Math.round(c * 100)}% {word}
    </span>
  );
}

export function KV({ obj, depth = 0 }: { obj: unknown; depth?: number }) {
  if (obj === null || obj === undefined) return <span className="muted">—</span>;
  if (typeof obj !== "object") return <>{display(obj)}</>;
  if (Array.isArray(obj)) {
    if (obj.length === 0) return <span className="muted">none</span>;
    if (obj.every((x) => typeof x !== "object" || x === null)) return <>{obj.map(display).join(", ")}</>;
    if (depth > 2) return <code>{display(obj)}</code>;
    return (
      <div className="stack" style={{ gap: 4 }}>
        {obj.map((x, i) => (
          <KV key={i} obj={x} depth={depth + 1} />
        ))}
      </div>
    );
  }
  const entries = Object.entries(obj as Record<string, unknown>);
  if (entries.length === 0) return <span className="muted">empty</span>;
  if (depth > 2) return <code>{display(obj)}</code>;
  return (
    <dl className="kv">
      {entries.map(([k, v]) => (
        <FragmentKV key={k} k={k} v={v} depth={depth} />
      ))}
    </dl>
  );
}
function FragmentKV({ k, v, depth }: { k: string; v: unknown; depth: number }) {
  const isMoney = /(_cents|^amount$|^debit$|^credit$|^total$|^opening$|^closing$)/.test(k) && typeof v === "number";
  return (
    <>
      <dt>{humanize(k)}</dt>
      <dd>{isMoney ? <Money cents={v as number} /> : <KV obj={v} depth={depth + 1} />}</dd>
    </>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty" role="status">
      <h3>{title}</h3>
      {children}
    </div>
  );
}

export function JsonDetails({ label = "Raw JSON", data }: { label?: string; data: unknown }) {
  return (
    <details>
      <summary>{label}</summary>
      <pre className="json">{JSON.stringify(data, null, 2)}</pre>
    </details>
  );
}

export function Drawer({
  title, eyebrow, onClose, dark, children, labelId,
}: { title: ReactNode; eyebrow?: string; onClose: () => void; dark?: boolean; children: ReactNode; labelId: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    ref.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      prev?.focus?.();
    };
  }, [onClose]);
  return (
    <>
      <div className="scrim" onClick={onClose} aria-hidden />
      <div className={`drawer ${dark ? "dark" : ""}`} role="dialog" aria-modal="true" aria-labelledby={labelId} tabIndex={-1} ref={ref}>
        <div className="drawer-head">
          <div>
            {eyebrow && <div className="eyebrow" style={dark ? { color: "rgba(246,243,235,.6)" } : undefined}>{eyebrow}</div>}
            <h2 id={labelId} style={{ margin: 0 }}>{title}</h2>
          </div>
          <button className={dark ? "btn-outline-light btn-sm" : "btn-ghost btn-sm"} onClick={onClose} aria-label="Close drawer">
            Close ✕
          </button>
        </div>
        <div className="drawer-body">{children}</div>
      </div>
    </>
  );
}

export function RidLink({ rid, onOpen }: { rid: string; onOpen: (rid: string) => void }) {
  return (
    <button className="btn-link mono" onClick={() => onOpen(rid)} title="Follow the Dollar: open lineage">
      {rid}
    </button>
  );
}

export function BrandMark({ light }: { light?: boolean }) {
  const fg = light ? "#F6F3EB" : "#1B1A17";
  return (
    <svg className="brand-mark" viewBox="0 0 32 32" aria-hidden>
      <rect x="1" y="1" width="30" height="30" rx="7" fill="none" stroke={fg} strokeWidth="2" />
      <path d="M10 8v16h13" stroke={fg} strokeWidth="3" fill="none" strokeLinecap="round" />
      <circle cx="22" cy="11" r="3.2" fill="#3B5FE0" />
    </svg>
  );
}
