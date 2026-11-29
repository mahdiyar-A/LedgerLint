import { createContext, useContext } from "react";
import type { Envelope } from "./api";
import type { View } from "./types";

export type Runner = <T>(label: string, fn: (token: string) => Promise<Envelope<T>>) => Promise<Envelope<T> | null>;

export type StepId = "import" | "mapping" | "inspection" | "exceptions" | "reconciliation" | "export";

export interface SessionCtx {
  token: string;
  view: View;
  busy: string | null;
  run: Runner;
  openLineage: (rid: string) => void;
  closeLineage: () => void;
  openRules: () => void;
  goto: (step: StepId) => void;
  /** pre-set filter for the findings table (click-through from charts) */
  findingFilter: FindingFilter;
  setFindingFilter: (f: FindingFilter) => void;
}

export type FindingFilter = { severity?: string; group?: string; status?: string };

export const Ctx = createContext<SessionCtx | null>(null);

export function useSession(): SessionCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error("useSession outside provider");
  return c;
}
