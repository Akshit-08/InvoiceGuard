import { describe, expect, it } from "vitest";
import {
  guidance,
  isSnapshot,
  nextDelay,
  stageLabel,
  type Job,
} from "./processing";

const queued: Job = {
  job_id: "job",
  document_id: "doc",
  attempt_count: 0,
  status: "queued",
  updated_at: "2027-01-01T00:00:00Z",
  reason_code: null,
};
const complete: Job = { ...queued, status: "complete" };

describe("processing status", () => {
  it("separates durable acceptance from readiness", () => {
    expect(stageLabel(queued, "offline")).toBe("Worker offline · Queued");
    expect(stageLabel(complete, "offline")).toBe("Ready for review");
    expect(stageLabel(undefined, "unknown")).toBe(
      "Processing status unavailable",
    );
    expect(guidance(queued, "offline")).toContain("close this page");
  });
  it("retains the last stage and provides actionable failures", () => {
    expect(
      stageLabel({ ...queued, status: "extracting" }, "offline"),
    ).toContain("Extracting");
    expect(
      guidance(
        { ...queued, status: "failed", reason_code: "SOURCE" },
        "online",
      ),
    ).toContain("original download");
    expect(
      guidance(
        { ...queued, status: "failed", reason_code: "private" },
        "online",
      ),
    ).not.toContain("private");
  });
  it("backs off between unchanged stages and resets after progress", () => {
    expect(nextDelay([queued], 16000, false)).toBe(30000);
    expect(nextDelay([queued], 4000, false)).toBe(8000);
    expect(nextDelay([queued], 30000, true)).toBe(2000);
    expect(nextDelay([complete], 2000, true)).toBe(30000);
  });
  it("rejects unexpected stages and timestamps", () => {
    expect(isSnapshot({ status: "busy", jobs: [queued] })).toBe(true);
    expect(
      isSnapshot({
        status: "online",
        jobs: [{ ...queued, status: "pending" }],
      }),
    ).toBe(false);
    expect(
      isSnapshot({
        status: "online",
        jobs: [{ ...queued, updated_at: "invalid" }],
      }),
    ).toBe(false);
  });
});
