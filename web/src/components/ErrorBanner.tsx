import type { UiError } from "../App";

export default function ErrorBanner({ error, onDismiss }: { error: UiError; onDismiss: () => void }) {
  const policy = error.code === "BLOCKED_BY_POLICY" || (error.status === 403 && error.code !== "BAD_TOKEN" && error.code.includes("POLICY"));
  const stale = error.code === "STALE_APPROVAL";
  const cls = policy ? "banner banner-policy" : stale ? "banner banner-stale" : "banner banner-error";
  const title = policy
    ? "⛔ Blocked by policy"
    : stale
      ? "⟲ Approval is stale"
      : error.code === "NETWORK_ERROR"
        ? "API unreachable"
        : "Request failed";
  return (
    <div className={cls} role="alert">
      <div className="b-body">
        <strong>{title}</strong>
        <div>{error.message || "No message from server."}</div>
        <div className="small" style={{ opacity: 0.8, marginTop: 4 }}>
          {error.context} · <code>{error.code}</code>
          {error.status ? ` · HTTP ${error.status}` : ""}
          {policy && " · The engine refused this change. Nothing was applied."}
          {stale && " · The data changed after this proposal was simulated. Re-run the proposal to approve against current data."}
        </div>
      </div>
      <button className="close btn-sm" onClick={onDismiss} aria-label="Dismiss error">
        Dismiss
      </button>
    </div>
  );
}
