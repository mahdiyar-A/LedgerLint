import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, type Envelope } from "./api";
import type { View } from "./types";
import { Ctx, type FindingFilter, type Runner, type StepId, type SessionCtx } from "./context";
import Landing from "./components/Landing";
import Workbench from "./components/Workbench";
import ErrorBanner from "./components/ErrorBanner";
import Footer from "./components/Footer";
import Tour, { readTourOpen, writeTourOpen } from "./components/Tour";

const TOKEN_KEY = "ledgerlint.token";

function readToken(): string | null {
  try {
    return sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}
function writeToken(t: string | null) {
  try {
    if (t) sessionStorage.setItem(TOKEN_KEY, t);
    else sessionStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage unavailable: session still lives in memory */
  }
}

export type UiError = { status: number; code: string; message: string; context: string };

export function defaultStep(view: View): StepId {
  switch (view.stage) {
    case "empty":
      return "import";
    case "uploaded":
      return view.files.length ? "mapping" : "import";
    case "mapped":
    case "inspected":
      return "inspection";
    case "review":
      return "exceptions";
    case "reconciled":
      return "reconciliation";
    case "exported":
      return "export";
    default:
      return "import";
  }
}

export default function App() {
  const [token, setToken] = useState<string | null>(null);
  const [view, setView] = useState<View | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<UiError | null>(null);
  const [step, setStep] = useState<StepId>("import");
  const [lineageRid, setLineageRid] = useState<string | null>(null);
  const [rulesOpen, setRulesOpen] = useState(false);
  const [findingFilter, setFindingFilter] = useState<FindingFilter>({});
  const [resuming, setResuming] = useState<boolean>(() => !!readToken());
  const [tourOpen, setTourOpenState] = useState<boolean>(() => readTourOpen());
  const setTourOpen = useCallback((o: boolean) => { setTourOpenState(o); writeTourOpen(o); }, []);
  const tokenRef = useRef<string | null>(null);

  const accept = useCallback((env: Envelope<unknown>, moveStep: boolean) => {
    tokenRef.current = env.token;
    setToken(env.token);
    setView(env.view);
    writeToken(env.token);
    if (moveStep) setStep(defaultStep(env.view));
  }, []);

  const fail = useCallback((e: unknown, context: string) => {
    // A refusal (policy block, stale approval, blocked export) is itself recorded in the audit trail:
    // the server returns the updated session alongside the error.
    if (e instanceof ApiError && e.envelope) accept(e.envelope, false);
    if (e instanceof ApiError) setError({ status: e.status, code: e.code, message: e.message, context });
    else setError({ status: 0, code: "CLIENT_ERROR", message: (e as Error)?.message ?? String(e), context });
  }, [accept]);

  // Resume from sessionStorage after a refresh.
  useEffect(() => {
    const saved = readToken();
    if (!saved) return;
    let cancelled = false;
    api
      .view(saved)
      .then((env) => {
        if (!cancelled) accept(env, true);
      })
      .catch((e) => {
        if (cancelled) return;
        writeToken(null);
        fail(e, "Resuming your previous session");
      })
      .finally(() => !cancelled && setResuming(false));
    return () => {
      cancelled = true;
    };
  }, [accept, fail]);

  const start = useCallback(
    async (label: string, fn: () => Promise<Envelope<unknown>>) => {
      setBusy(label);
      setError(null);
      try {
        const env = await fn();
        accept(env, true);
        return env;
      } catch (e) {
        fail(e, label);
        return null;
      } finally {
        setBusy(null);
      }
    },
    [accept, fail],
  );

  const run: Runner = useCallback(
    async <T,>(label: string, fn: (t: string) => Promise<Envelope<T>>) => {
      const current = tokenRef.current ?? token;
      if (!current) return null;
      setBusy(label);
      setError(null);
      try {
        const env = await fn(current);
        accept(env as Envelope<unknown>, false);
        return env;
      } catch (e) {
        fail(e, label);
        return null;
      } finally {
        setBusy(null);
      }
    },
    [token, accept, fail],
  ) as Runner;

  const startUpload = useCallback(
    (files: File[]) =>
      start(`Reading ${files.length} file${files.length === 1 ? "" : "s"}…`, async () => {
        const s = await api.newSession();
        return api.uploadFiles(s.token, files);
      }),
    [start],
  );

  const reset = useCallback(() => {
    writeToken(null);
    tokenRef.current = null;
    setTourOpen(false);
    setToken(null);
    setView(null);
    setError(null);
    setStep("import");
    setLineageRid(null);
    setFindingFilter({});
  }, [setTourOpen]);

  const ctx: SessionCtx | null = useMemo(
    () =>
      token && view
        ? {
            token,
            view,
            busy,
            run,
            openLineage: setLineageRid,
            closeLineage: () => setLineageRid(null),
            openRules: () => setRulesOpen(true),
            goto: setStep,
            findingFilter,
            setFindingFilter,
          }
        : null,
    [token, view, busy, run, findingFilter],
  );

  return (
    <div className="app">
      <a className="skip" href="#main">Skip to content</a>
      {error && <ErrorBanner error={error} onDismiss={() => setError(null)} />}
      <main id="main" className="main">
        {ctx ? (
          <Ctx.Provider value={ctx}>
            <Workbench
              step={step}
              setStep={setStep}
              onReset={reset}
              lineageRid={lineageRid}
              closeLineage={() => setLineageRid(null)}
              rulesOpen={rulesOpen}
              closeRules={() => setRulesOpen(false)}
              tourOpen={tourOpen}
              setTourOpen={setTourOpen}
            />
            {tourOpen && view?.demo && <Tour step={step} onClose={() => setTourOpen(false)} />}
          </Ctx.Provider>
        ) : (
          <Landing
            busy={busy ?? (resuming ? "Resuming your session…" : null)}
            onUpload={startUpload}
            onDemo={() => { setTourOpen(true); start("Loading synthetic demo files and proposing mappings…", api.demo).then(() => setStep("import")); }}
          />
        )}
      </main>
      <Footer />
    </div>
  );
}
