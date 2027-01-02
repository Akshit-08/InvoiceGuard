import type { components } from "./contracts";

export type Job = components["schemas"]["ProcessingJob"];
export type Snapshot = components["schemas"]["ProcessingStatus"];
export type WorkerState = Snapshot["status"] | "checking";

export const labels: Record<WorkerState, string> = {
  checking: "Checking worker availability…",
  online: "Worker online",
  busy: "Worker busy",
  offline: "Worker offline",
  unregistered: "No worker registered",
  unknown: "Worker status unknown",
};

const stages: Record<Job["status"], string> = {
  queued: "Queued",
  claimed: "Preparing invoice",
  extracting: "Extracting fields and previews",
  analyzing: "Analyzing invoice",
  retry_wait: "Waiting to retry",
  failed: "Processing failed",
  complete: "Ready for review",
};

export function isSnapshot(value: unknown): value is Snapshot {
  if (
    !value ||
    typeof value !== "object" ||
    !("status" in value) ||
    typeof value.status !== "string" ||
    value.status === "checking" ||
    !Object.hasOwn(labels, value.status) ||
    !("jobs" in value) ||
    !Array.isArray(value.jobs)
  )
    return false;
  return value.jobs.every(
    (job) =>
      job &&
      typeof job.document_id === "string" &&
      typeof job.job_id === "string" &&
      typeof job.status === "string" &&
      Object.hasOwn(stages, job.status) &&
      typeof job.updated_at === "string" &&
      Number.isFinite(Date.parse(job.updated_at)) &&
      Number.isInteger(job.attempt_count) &&
      (job.reason_code === null || typeof job.reason_code === "string"),
  );
}

export function stageLabel(job: Job | undefined, state: WorkerState) {
  if (!job)
    return state === "checking"
      ? "Checking processing…"
      : "Processing status unavailable";
  if (job.status === "complete" || job.status === "failed")
    return stages[job.status];
  if (state === "offline" || state === "unregistered")
    return labels[state] + " · " + stages[job.status];
  return stages[job.status];
}

export function canReplay(job: Job) {
  return (
    job.status === "failed" &&
    ["TIMEOUT", "LEASE_EXPIRED", "TRANSIENT"].includes(job.reason_code ?? "")
  );
}

export function guidance(job: Job, state: WorkerState) {
  if (job.status === "retry_wait")
    return "An automatic retry is scheduled. Processing resumes when a worker is online.";
  if (job.status === "failed") {
    switch (job.reason_code) {
      case "SOURCE":
        return "The source could not be read. Check the original download and contact your workspace admin.";
      case "DECODE":
        return "Check that the file opens and upload a simpler PDF or image.";
      case "TIMEOUT":
        return "Processing timed out. Try a smaller export or ask an admin or accountant to retry.";
      case "LEASE_EXPIRED":
      case "TRANSIENT":
        return "Automatic retries ended. An admin or accountant can retry once the connection is stable.";
      default:
        return "Ask your workspace admin to check the processing job.";
    }
  }
  if (job.status === "complete") return "";
  if (state === "offline" && job.status !== "queued")
    return "Last recorded stage. The worker stopped reporting.";
  if (state === "unregistered")
    return "Ask your workspace admin to connect the worker.";
  if (job.status === "queued")
    return "Your upload is saved. You can close this page and return later.";
  return "";
}

export function nextDelay(jobs: Job[], previous: number, changed: boolean) {
  if (jobs.every((job) => job.status === "complete" || job.status === "failed"))
    return 30000;
  return changed ? 2000 : Math.min(previous * 2, 30000);
}
