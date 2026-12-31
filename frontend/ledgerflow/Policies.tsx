import { useEffect, useRef, useState, type FormEvent } from "react";
import { api } from "./procurementApi";
import type { components } from "./contracts";

type Schema = components["schemas"];
type Policy = Schema["Policy"];
type Rule = Schema["Rule"];
type Editor = { copy?: Policy; replace?: boolean; predecessor?: string };
const metrics = {
  price_increase_pct: "Unit price increase (%)",
  invoice_amount: "Invoice amount (INR)",
};
const routeName = (role: Rule["route"]) =>
  role === "manager" ? "Manager" : "Finance head";
function scope(r: Rule) {
  return (
    [
      r.department && "Department " + r.department,
      r.category && "Category " + r.category,
    ]
      .filter(Boolean)
      .join(" / ") || "Entire organization"
  );
}
function summary(r: Rule) {
  return (
    metrics[r.metric] +
    " " +
    r.operator +
    " " +
    r.threshold +
    " → " +
    routeName(r.route)
  );
}
function criteria(r?: Rule, locked = false) {
  return (
    <>
      <label>
        Measure
        <select name="metric" disabled={locked} defaultValue={r?.metric}>
          {Object.entries(metrics).map(([key, name]) => (
            <option key={key} value={key}>
              {name}
            </option>
          ))}
        </select>
      </label>
      <label>
        Department
        <input
          name="department"
          readOnly={locked}
          maxLength={120}
          defaultValue={r?.department ?? ""}
          placeholder="All departments"
        />
      </label>
      <label>
        Category
        <input
          name="category"
          readOnly={locked}
          maxLength={120}
          defaultValue={r?.category ?? ""}
          placeholder="All categories"
        />
      </label>
    </>
  );
}
function reason() {
  return (
    <label>
      Reason
      <input
        name="reason"
        required
        minLength={3}
        maxLength={300}
        placeholder="Explain this action for the audit log"
      />
    </label>
  );
}
function draftBody(data: FormData, editor: Editor): Schema["Draft"] {
  const get = (name: string) => String(data.get(name) ?? "").trim();
  return {
    reason: get("reason"),
    replaces: editor.replace ? editor.predecessor : null,
    rule: {
      title: get("title"),
      metric:
        editor.replace && editor.copy
          ? editor.copy.rule.metric
          : (get("metric") as Rule["metric"]),
      operator: get("operator") as Rule["operator"],
      threshold: get("threshold"),
      currency: "INR",
      date_basis: "confirmed_invoice_date",
      route: get("route") as Rule["route"],
      department: get("department") || null,
      category: get("category") || null,
      priority: Number(get("priority")),
      effective_from: get("effective_from"),
      effective_until: get("effective_until") || null,
      source: get("source"),
      section: get("section"),
      page: get("page") ? Number(get("page")) : null,
      excerpt: get("excerpt"),
    },
  };
}
function DraftForm({
  editor,
  cancel,
  save,
}: {
  editor: Editor;
  cancel: () => void;
  save: (body: Schema["Draft"]) => void;
}) {
  const r = editor.copy?.rule;
  const [start, setStart] = useState(
    editor.replace ? "" : (r?.effective_from ?? ""),
  );
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        save(draftBody(new FormData(e.currentTarget), editor));
      }}
    >
      <h3>
        {editor.replace ? "New version of " + r?.title : "New policy draft"}
      </h3>
      {editor.replace && (
        <p>
          Publishing this version ends the previous rule no later than the day
          before the new start date. Its original text stays in history.
        </p>
      )}
      <label>
        Rule title
        <input
          name="title"
          required
          maxLength={120}
          defaultValue={r?.title}
          placeholder="Unit price escalation"
        />
      </label>
      <div className="policy-grid">
        <div className="policy-fields">
          <strong>Review rule</strong>
          {criteria(r, editor.replace)}
          <small>
            Leave both scope fields blank for an organization-wide rule.
          </small>
          <div className="policy-grid">
            <label>
              Operator
              <select name="operator" defaultValue={r?.operator}>
                <option value=">">Above (&gt;)</option>
                <option value=">=">At least (≥)</option>
              </select>
            </label>
            <label>
              Threshold
              <input
                name="threshold"
                inputMode="decimal"
                required
                pattern="(0|[1-9][0-9]{0,13})([.][0-9]{1,2})?"
                title="Enter a non-negative number with up to two decimal places"
                defaultValue={r?.threshold}
                placeholder="2.00"
              />
            </label>
          </div>
          <label>
            Route for human review
            <select name="route" defaultValue={r?.route}>
              <option value="manager">Manager</option>
              <option value="finance_head">Finance head</option>
            </select>
          </label>
          <label>
            Priority (0–999)
            <input
              required
              name="priority"
              type="number"
              min={0}
              max={999}
              readOnly={editor.replace}
              defaultValue={r?.priority ?? 10}
            />
          </label>
          <small>
            More specific scopes win first. Higher numbers win within a scope.
          </small>
        </div>
        <div className="policy-fields">
          <strong>Validity and evidence</strong>
          <label>
            Effective from
            <input
              required
              type="date"
              name="effective_from"
              value={start}
              onChange={(e) => setStart(e.target.value)}
            />
          </label>
          <label>
            Through (inclusive, optional)
            <input
              type="date"
              name="effective_until"
              min={start || undefined}
              defaultValue={editor.replace ? "" : (r?.effective_until ?? "")}
            />
          </label>
          <small>
            Use the confirmed invoice date in the organization’s local time.
          </small>
          <label>
            Source document
            <input
              name="source"
              required
              maxLength={120}
              defaultValue={r?.source}
              placeholder="Procurement policy v1"
            />
          </label>
          <div className="policy-grid">
            <label>
              Section
              <input
                required
                name="section"
                maxLength={120}
                defaultValue={r?.section}
                placeholder="4.2"
              />
            </label>
            <label>
              Page (optional)
              <input
                name="page"
                type="number"
                min={1}
                max={99999}
                defaultValue={r?.page ?? ""}
              />
            </label>
          </div>
          <label>
            Source excerpt
            <textarea
              name="excerpt"
              required
              maxLength={4000}
              rows={5}
              defaultValue={r?.excerpt}
              placeholder="Paste the exact clause for the reviewer."
            />
          </label>
        </div>
      </div>
      {reason()}
      <div className="policy-actions">
        <button className="primary">Save draft</button>
        <button type="button" onClick={cancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function Evidence({ item }: { item: Policy }) {
  const r = item.rule;
  return (
    <div className="policy-grid">
      <div>
        <strong>{summary(r)}</strong>
        <p>
          {scope(r)} · Priority {r.priority}
          <br />
          Confirmed invoice date from {r.effective_from} through{" "}
          {item.valid_until ?? "open end"}
        </p>
        {item.status === "superseded" && (
          <small>Original end date {r.effective_until ?? "open end"}</small>
        )}
      </div>
      <div>
        <strong>
          {r.source} · § {r.section}
          {r.page ? " · p. " + r.page : ""}
        </strong>
        <blockquote>{r.excerpt}</blockquote>
      </div>
    </div>
  );
}
export function Policies({
  org,
  user,
  permissions,
  token,
}: {
  org: string;
  user: string;
  permissions: string[];
  token: string;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<Policy[]>();
  const [editor, setEditor] = useState<Editor>();
  const [lookup, setLookup] = useState<Policy>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);
  const retry = useRef({ signature: "", key: "" });
  const base = "/api/v2/orgs/" + org;
  const canDraft = permissions.includes("policies.draft");
  const canPublish = permissions.includes("policies.publish");
  useEffect(() => {
    if (!open) return;
    const ctrl = new AbortController();
    api(base, token, "/policies", undefined, ctrl.signal)
      .then((data) => {
        if (!ctrl.signal.aborted) setItems(data);
      })
      .catch(() => {
        if (!ctrl.signal.aborted) {
          setItems(undefined);
          setError("Could not load policies. Refresh or check your access.");
        }
      });
    return () => ctrl.abort();
  }, [base, token, reload, open]);
  function reset() {
    setLookup(undefined);
    setError("");
    setMessage("");
  }
  function edit(next?: Editor) {
    reset();
    setEditor(next);
    ref.current?.scrollTo(0, 0);
  }
  async function send(path: string, body: unknown) {
    reset();
    setBusy(true);
    const signature = JSON.stringify([path, body]);
    if (retry.current.signature !== signature)
      retry.current = { signature, key: crypto.randomUUID() };
    try {
      const item: Policy = await api(base, token, "/policies" + path, {
        body,
        key: retry.current.key,
      });
      retry.current = { signature: "", key: "" };
      if (path === "/resolve") {
        setLookup(item);
        return;
      }
      setMessage(item.rule.title + " · v" + item.version + " · " + item.status);
      setEditor(undefined);
      setItems(undefined);
      setReload((n) => n + 1);
    } catch (e) {
      setError(
        e instanceof Error &&
          !(e instanceof TypeError || e instanceof DOMException)
          ? e.message
          : "Connection interrupted. Refresh to check the last change.",
      );
    } finally {
      setBusy(false);
      ref.current?.scrollTo(0, 0);
    }
  }
  function resolve(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const values = Object.fromEntries(new FormData(e.currentTarget));
    void send("/resolve", {
      ...values,
      department: values.department || null,
      category: values.category || null,
    });
  }
  return (
    <div className="procurement policies">
      <div className="record-heading">
        <h2>Policies</h2>
        <button
          onClick={() => {
            reset();
            setOpen(true);
            ref.current?.showModal();
          }}
        >
          Open policies
        </button>
      </div>
      <dialog
        ref={ref}
        aria-labelledby="policy-title"
        onCancel={(e) => {
          if (busy) e.preventDefault();
        }}
        onClose={() => {
          setOpen(false);
          setItems(undefined);
          setEditor(undefined);
        }}
      >
        <div className="record-heading">
          <h2 id="policy-title">Workspace policies</h2>
          <button disabled={busy} onClick={() => ref.current?.close()}>
            Close
          </button>
        </div>
        <p>
          Rules route exceptions to people. Receipt checks, budget holds and
          human decisions remain mandatory.
        </p>
        {error && <p role="alert">{error}</p>}
        <p role="status">
          {busy
            ? "Working…"
            : message || (!items && !error ? "Loading policies…" : "")}
        </p>
        <fieldset disabled={busy}>
          {editor ? (
            <DraftForm
              editor={editor}
              cancel={() => edit()}
              save={(body) => void send("", body)}
            />
          ) : (
            <>
              <div className="policy-actions">
                {canDraft && items && (
                  <button className="primary" onClick={() => edit({})}>
                    New draft
                  </button>
                )}
                <button
                  onClick={() => {
                    reset();
                    setItems(undefined);
                    setReload((n) => n + 1);
                  }}
                >
                  Refresh policies
                </button>
              </div>
              {items && (
                <>
                  <details>
                    <summary>Find the applicable rule</summary>
                    <form
                      onSubmit={resolve}
                      onChange={() => setLookup(undefined)}
                    >
                      <div className="policy-grid">
                        {criteria()}
                        <label>
                          Confirmed invoice date
                          <input required type="date" name="invoice_date" />
                        </label>
                      </div>
                      <button>Check applicable rule</button>
                    </form>
                    {lookup && (
                      <article>
                        <h3>
                          {lookup.rule.title} · v{lookup.version}
                        </h3>
                        <Evidence item={lookup} />
                      </article>
                    )}
                  </details>
                  {!items.length && (
                    <p>
                      No policies yet. A draft needs independent finance review
                      before publication.
                    </p>
                  )}
                  {items.map((item) => {
                    const previous = item.replaces
                      ? items.find((row) => row.id === item.replaces)
                      : undefined;
                    const own = item.actor === user;
                    const pending =
                      item.status === "draft" || item.status === "reviewed";
                    const action = own
                      ? "withdraw"
                      : item.status === "draft"
                        ? "review"
                        : "publish";
                    return (
                      <article key={item.id}>
                        <span className="tag">
                          {item.status} · v{item.version}
                        </span>
                        <h3>{item.rule.title}</h3>
                        <Evidence item={item} />
                        {previous && (
                          <details>
                            <summary>
                              Compare with v{previous.version} �{" "}
                              {previous.rule.title}
                            </summary>
                            <Evidence item={previous} />
                          </details>
                        )}
                        <details>
                          <summary>
                            Version history and source fingerprint
                          </summary>
                          <p>Excerpt SHA-256 · {item.source_hash}</p>
                          {item.history.map((h) => (
                            <p key={h.action}>
                              <b>{h.action}</b> ·{" "}
                              {new Date(h.created_at).toLocaleString()} ·{" "}
                              {h.actor}
                              <br />
                              {h.reason}
                            </p>
                          ))}
                        </details>
                        {pending && own && (
                          <p>
                            A different finance head must review and publish
                            this draft. Withdraw it to make corrections.
                          </p>
                        )}
                        {pending && (own ? canDraft : canPublish) && (
                          <form
                            key={action}
                            onSubmit={(e) => {
                              e.preventDefault();
                              void send("/" + item.id + "/" + action, {
                                reason: new FormData(e.currentTarget).get(
                                  "reason",
                                ),
                              });
                            }}
                          >
                            {!own && (
                              <label className="choice">
                                <input type="checkbox" required />I checked the
                                threshold, scope and dates against the source.
                              </label>
                            )}
                            {reason()}
                            <button className="primary">
                              {
                                {
                                  review: "Mark reviewed",
                                  publish: "Publish rule",
                                  withdraw: "Withdraw draft",
                                }[action]
                              }
                            </button>
                          </form>
                        )}
                        {canDraft && item.status === "published" && (
                          <button
                            onClick={() =>
                              edit({
                                copy: item,
                                replace: true,
                                predecessor: item.id,
                              })
                            }
                          >
                            Create next version
                          </button>
                        )}
                        {canDraft && item.status === "withdrawn" && (
                          <button
                            onClick={() =>
                              edit({
                                copy: item,
                                replace: previous?.status === "published",
                                predecessor: previous?.id,
                              })
                            }
                          >
                            Copy into new draft
                          </button>
                        )}
                      </article>
                    );
                  })}
                </>
              )}
            </>
          )}
        </fieldset>
        <footer>
          InvoiceGuard flags anomalies for human review. It does not determine
          fraud.
        </footer>
      </dialog>
    </div>
  );
}
