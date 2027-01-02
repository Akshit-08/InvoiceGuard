import { Context, useProcessing } from "./useProcessing";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import {
  labels,
  isSnapshot,
  nextDelay,
  type WorkerState,
  type Job,
} from "./processing";

export function ProcessingProvider({
  org,
  token,
  enabled,
  children,
}: {
  org: string;
  token: string;
  enabled: boolean;
  children: ReactNode;
}) {
  const [state, setState] = useState<WorkerState>("checking");
  const [jobs, setJobs] = useState(new Map<string, Job>());
  const [revision, bump] = useState(0);
  const refresh = useCallback(() => bump((n) => n + 1), []);

  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    let timer: number | undefined;
    let active = false;
    let delay = 2000;
    let retryDelay = 2000;
    let previous = "";
    async function check() {
      if (active || document.hidden || controller.signal.aborted) return;
      window.clearTimeout(timer);
      active = true;
      try {
        const response = await fetch(
          "/api/v2/orgs/" + org + "/processing/status",
          {
            headers: { Authorization: "Bearer " + token },
            cache: "no-store",
            redirect: "error",
            signal: AbortSignal.any([
              controller.signal,
              AbortSignal.timeout(10000),
            ]),
          },
        );
        if (!response.ok) throw new Error();
        const data: unknown = await response.json();
        if (!isSnapshot(data)) throw new Error();
        if (controller.signal.aborted) return;
        const signature = JSON.stringify(data);
        retryDelay = 2000;
        delay = nextDelay(data.jobs, delay, signature !== previous);
        if (signature !== previous) {
          setState(data.status);
          setJobs(new Map(data.jobs.map((job) => [job.document_id, job])));
          previous = signature;
        }
      } catch {
        if (!controller.signal.aborted) {
          setState("unknown");
          setJobs(new Map());
          previous = "";
          delay = retryDelay;
          retryDelay = Math.min(retryDelay * 2, 30000);
        }
      } finally {
        active = false;
        if (!controller.signal.aborted) timer = window.setTimeout(check, delay);
      }
    }
    void check();
    document.addEventListener("visibilitychange", check);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", check);
      controller.abort();
    };
  }, [org, token, enabled, revision]);

  return (
    <Context.Provider value={{ state, jobs, refresh }}>
      {children}
    </Context.Provider>
  );
}

export function WorkerAvailability() {
  const { state, refresh } = useProcessing();
  return (
    <div className="worker-availability">
      <span role="status" data-state={state}>
        {labels[state]}
      </span>
      <button type="button" disabled={state === "checking"} onClick={refresh}>
        Check worker
      </button>
      {state === "unknown" && <small>Checking again automatically.</small>}
    </div>
  );
}
