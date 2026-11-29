import { useEffect, useState } from "react";
import { api, ApiError } from "../api";
import { useSession } from "../context";
import type { Lineage } from "../types";
import { Drawer, KV, Money } from "./ui";

const STAGE_LABEL: Record<string, string> = {
  source: "Source row",
  normalized: "Normalized record",
  mapping: "Mapping recipe",
  change: "Change & approval",
  export: "Export row",
};

export default function LineageDrawer({ rid, onClose }: { rid: string; onClose: () => void }) {
  const { token } = useSession();
  const [lineage, setLineage] = useState<Lineage | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  // Lineage is read-only: we do not replace the session token/view with this response.
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setErr(null);
    api
      .lineage(token, rid)
      .then((env) => !cancelled && setLineage(env.lineage))
      .catch((e) => !cancelled && setErr(e instanceof ApiError ? `${e.code}: ${e.message}` : String(e)))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [token, rid]);

  return (
    <Drawer title="Follow the Dollar" eyebrow={`Lineage · ${rid}`} onClose={onClose} dark labelId="lineage-title">
      {loading && <p role="status">Tracing record {rid} through every stage…</p>}
      {err && <div className="callout callout-red" role="alert">Could not load lineage. {err}</div>}
      {lineage && lineage.stages.length === 0 && <p>No lineage stages were returned for this record.</p>}
      {lineage && lineage.stages.length > 0 && (
        <div className="thread" aria-label="Lineage stages, from source to export">
          {lineage.stages.map((s, i) => (
            <div className="thread-stage" key={i}>
              <span className="knot" aria-hidden />
              <div className="ticket">
                <div className="t-head">
                  <div>
                    <div className="eyebrow">{i + 1}. {STAGE_LABEL[s.stage] ?? s.stage}</div>
                    <strong style={{ fontFamily: "var(--serif)", fontSize: "1.05rem" }}>{s.title}</strong>
                  </div>
                  <div style={{ textAlign: "right" }}>
                    {typeof s.amount_cents === "number" && <div className="t-amt"><Money cents={s.amount_cents} /></div>}
                    {s.account_id && <div className="small">Account <code>{s.account_id}</code></div>}
                  </div>
                </div>
                <KV obj={s.detail} />
              </div>
            </div>
          ))}
        </div>
      )}
    </Drawer>
  );
}
