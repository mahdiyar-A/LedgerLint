import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError, type Envelope } from "./api";
import type { View } from "./types";
import { Ctx, type FindingFilter, type Runner, type StepId, type SessionCtx } from "./context";
import Landing from "./components/Landing";
import Workbench from "./components/Workbench";
import ErrorBanner from "./components/ErrorBanner";
import Footer from "./components/Footer";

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

  const accept = useCallback((env: Envelope<unknown>, moveStep: boolean) => {
    setToken(env.token);
    setView(env.view);
    writeToken(env.token);
    if (moveStep) setStep(defaultStep(env.view));
  }, []);

  const fail = useCallback((e: unknown, context: string) => {
    if (e instanceof ApiError) setError({ status: e.status, code: e.code, message: e.message, context });
    else setError({ status: 0, code: "CLIENT_ERROR", message: (e as Error)?.message ?? String(e), context });
  }, []);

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
      if (!token) return null;
      setBusy(label);
      setError(null);
      try {
        const env = await fn(token);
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
    setToken(null);
    setView(null);
    setError(null);
    setStep("import");
    setLineageRid(null);
    setFindingFilter({});
  }, []);

  const ctx: SessionCtx | null = useMemo(
    () =>
      token && view
        ? {
            token,
            view,
            busy,
            run,
            openLineage: setLineageRid,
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
            />
          </Ctx.Provider>
        ) : (
          <Landing
            busy={busy ?? (resuming ? "Resuming your session…" : null)}
            onUpload={startUpload}
            onDemo={() => start("Loading synthetic demo files and proposing mappings…", api.demo)}
          />
        )}
      </main>
      <Footer />
    </div>
  );
}
