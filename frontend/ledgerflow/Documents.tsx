import { canReplay, type Job, guidance, stageLabel } from "./processing";
import { useProcessing } from "./useProcessing";
import { WorkerAvailability } from "./WorkerAvailability";
import { transfer } from "./transfer";
import { useEffect, useState } from "react";

type Entry = {
  id: string;
  name: string;
  size: number;
  state: "pending" | "queued" | "expired";
  expires_at: string;
  upload_url?: string;
};

export function Documents({
  org,
  token,
  canUpload,
}: {
  org: string;
  token: string;
  canUpload: boolean;
}) {
  const processing = useProcessing();
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 5000);
    return () => clearInterval(timer);
  }, []);
  const base = "/api/v2/orgs/" + org + "/documents";
  const [list, setList] = useState<Entry[]>();
  const [listError, setListError] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [inputId, setInputId] = useState(0);
  const [file, setFile] = useState<File>();
  const [key, setKey] = useState("");
  const [done, setDone] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    let timer: number | undefined;
    let delay = 2000;
    async function load() {
      try {
        const r = await fetch(base, {
          headers: { Authorization: "Bearer " + token },
          cache: "no-store",
          redirect: "error",
          signal: AbortSignal.any([
            controller.signal,
            AbortSignal.timeout(15000),
          ]),
        });
        if (controller.signal.aborted) return;
        if (!r.ok && r.status < 500 && r.status !== 408 && r.status !== 429) {
          setList(undefined);
          setListError(
            r.status === 401
              ? "Session expired. Sign in again."
              : "Cannot access documents. Check workspace access.",
          );
          return;
        }
        if (!r.ok) throw new Error();
        const rows = await r.json();
        if (!Array.isArray(rows)) throw new Error();
        if (controller.signal.aborted) return;
        setList(rows);
        setListError("");
      } catch {
        if (controller.signal.aborted) return;
        setListError(
          "Recent files temporarily unavailable. Retrying automatically.",
        );
        timer = window.setTimeout(load, delay);
        delay = Math.min(30000, delay * 2);
      }
    }
    void load();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [base, token, refresh]);

  async function request(path: string, method: string, body?: string) {
    const r = await fetch(base + path, {
      method,
      body,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(45000),
      headers: {
        Authorization: "Bearer " + token,
        ...(body
          ? { "Content-Type": "application/json", "Idempotency-Key": key }
          : {}),
      },
    });
    if (!r.ok)
      throw new Error((await r.json()).error?.message || "Request failed.");
    return r;
  }
  async function run(action: () => Promise<void>) {
    setError("");
    setDone("");
    setBusy("Checking…");
    try {
      await action();
    } catch (e) {
      setError(
        e instanceof Error && !(e instanceof TypeError)
          ? e.message
          : "Connection interrupted. Refresh and try Finish upload.",
      );
    } finally {
      setBusy("");
      setRefresh((n) => n + 1);
    }
  }
  async function retry(job: Job) {
    setBusy("Requesting retry...");
    try {
      const response = await fetch(
        "/api/v2/orgs/" +
          org +
          "/jobs/" +
          encodeURIComponent(job.job_id) +
          "/retry",
        {
          method: "POST",
          redirect: "error",
          signal: AbortSignal.timeout(15000),
          headers: {
            Authorization: "Bearer " + token,
            "Content-Type": "application/json",
            "Idempotency-Key": crypto.randomUUID(),
          },
          body: JSON.stringify({ expected_attempt: job.attempt_count }),
        },
      );
      if (!response.ok) throw new Error();
      setDone("Retry queued. You can follow progress below.");
    } catch {
      throw new Error(
        "Could not confirm the retry. Refresh processing status before trying again.",
      );
    } finally {
      processing.refresh();
    }
  }

  async function finish(id: string) {
    setBusy("Verifying file…");
    await request("/" + id + "/finalize", "POST");
    processing.refresh();
    setDone("Upload verified. Processing is tracked below.");
    setFile(undefined);
    setKey("");
    setInputId((n) => n + 1);
  }
  async function upload() {
    if (!file) return;
    if (
      file.size < 1 ||
      file.size > 10000000 ||
      !["application/pdf", "image/jpeg", "image/png"].includes(file.type) ||
      !/^[a-zA-Z0-9][a-zA-Z0-9 ._()-]{4,119}$/.test(file.name)
    )
      throw new Error(
        "Use a PDF, PNG or JPEG up to 10 MB. Start the name with a letter or number and use simple filenames up to 120 characters.",
      );
    const bytes = await crypto.subtle.digest(
      "SHA-256",
      await file.arrayBuffer(),
    );
    const digest = Array.from(new Uint8Array(bytes), (b) =>
      b.toString(16).padStart(2, "0"),
    ).join("");
    const entry: Entry = await (
      await request(
        "",
        "POST",
        JSON.stringify({
          name: file.name,
          size: file.size,
          mime: file.type,
          digest,
        }),
      )
    ).json();
    if (entry.state !== "queued") {
      if (!entry.upload_url) throw new Error("Private storage is unavailable.");
      setBusy("Uploading to private storage…");
      await transfer(entry.upload_url, file, import.meta.env.VITE_SUPABASE_URL);
    }
    await finish(entry.id);
  }
  async function download(row: Entry) {
    setBusy("Checking download access…");
    const blob = await (
      await request("/" + row.id + "/download", "GET")
    ).blob();
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = row.name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
  }
  return (
    <div className="documents">
      <h2>Private documents</h2>
      <WorkerAvailability />
      {canUpload && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void run(upload);
          }}
        >
          <label>
            Choose a sample invoice
            <input
              key={inputId}
              type="file"
              accept=".pdf,.png,.jpg,.jpeg"
              disabled={!!busy}
              onChange={(e) => {
                setFile(e.target.files?.[0]);
                setKey(crypto.randomUUID());
                setError("");
                setDone("");
              }}
            />
          </label>
          <small>
            Fictional data only · PDF up to 10 pages or PNG/JPEG up to 16 MP ·
            10 MB maximum
          </small>
          <button className="primary" disabled={!file || !!busy}>
            Upload privately
          </button>
        </form>
      )}
      {error && <p role="alert">{error}</p>}
      {listError && <p role="status">{listError}</p>}
      <p role="status">
        {busy ||
          done ||
          (!list && !error && !listError
            ? "Loading documents…"
            : !listError && list?.length === 0
              ? "No documents yet."
              : "")}
      </p>
      <button
        disabled={!!busy}
        onClick={() => {
          setError("");
          setDone("");
          processing.refresh();
          setRefresh((n) => n + 1);
        }}
      >
        Refresh recent files
      </button>
      {list?.map((row) => {
        const job = processing.jobs.get(row.id);
        const pending =
          row.state === "pending" && Date.parse(row.expires_at) > now;
        return (
          <div className="document" key={row.id}>
            <strong>{row.name}</strong>
            <small>
              {Math.ceil(row.size / 1000)} KB ·{" "}
              {row.state === "queued"
                ? "Verified"
                : pending
                  ? "Pending until " +
                    new Date(row.expires_at).toLocaleTimeString()
                  : "Expired · upload again"}
            </small>
            {row.state === "queued" && (
              <div
                className="job-progress"
                data-stage={job?.status}
                role="status"
              >
                <b>{stageLabel(job, processing.state)}</b>
                {job && (
                  <>
                    <small>
                      Updated {new Date(job.updated_at).toLocaleString()}
                      {job.attempt_count > 0 &&
                        " · Attempt " + job.attempt_count}
                    </small>
                    {guidance(job, processing.state) && (
                      <span>{guidance(job, processing.state)}</span>
                    )}
                  </>
                )}
              </div>
            )}
            {row.state === "queued" && canUpload && job && canReplay(job) && (
              <button
                disabled={!!busy}
                aria-label={"Retry processing " + row.name}
                onClick={() => void run(() => retry(job))}
              >
                Retry processing
              </button>
            )}
            {pending && canUpload && (
              <button
                disabled={!!busy}
                onClick={() => void run(() => finish(row.id))}
              >
                Finish upload
              </button>
            )}
            {row.state === "queued" && (
              <button
                disabled={!!busy}
                onClick={() => void run(() => download(row))}
              >
                Download
              </button>
            )}
          </div>
        );
      })}
    </div>
  );
}
