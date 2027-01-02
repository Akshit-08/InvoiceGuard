import { useEffect, useState, useRef, type FormEvent } from "react";
import { api, type Records } from "./procurementApi";
import {
  toClaim,
  help,
  type Invoice,
  type Revision,
  type Comparison,
  type EvidenceField,
} from "./reviewModel";
import { useProcessing } from "./useProcessing";
import { stageLabel } from "./processing";
import "./review.css";

type Props = { base: string; roles: string[]; token: string };
type Move = {
  reference: string;
  period: string;
  kind: string;
  amount: string;
  order_id: string;
};
type Send = (path: string, body: unknown) => void;
const status = (s: string) => s.replaceAll("_", " ");
const money = (s?: string | null) =>
  s == null
    ? "Unknown"
    : "₹" +
      Number(s).toLocaleString("en-IN", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 4,
      });
const reason = () => (
  <label>
    Reason for the audit log
    <input
      required
      name="reason"
      minLength={3}
      maxLength={300}
      placeholder="Explain the correction, link or decision"
    />
  </label>
);

function Page({
  url,
  token,
  focus,
  pages,
}: {
  url: string;
  token: string;
  focus?: EvidenceField;
  pages: number;
}) {
  const [nav, go] = useState<{ field?: EvidenceField; page: number }>({
    page: 0,
  });
  const page = focus === nav.field ? nav.page : (focus?.page ?? nav.page);
  const [retry, setRetry] = useState(0);
  const [resource, setResource] = useState<{
    page: number;
    retry: number;
    src?: string;
  }>();
  const loaded = resource?.page === page && resource.retry === retry;
  const src = loaded ? resource.src : undefined;
  const failed = loaded && !src;
  useEffect(() => {
    const ctrl = new AbortController();
    let object = "";

    fetch(url + "/page?page=" + page, {
      headers: { Authorization: "Bearer " + token },
      signal: AbortSignal.any([ctrl.signal, AbortSignal.timeout(85000)]),
      cache: "no-store",
      redirect: "error",
    })
      .then(async (r) => {
        if (!r.ok) throw Error();
        const image = await r.blob();
        if (ctrl.signal.aborted) return;
        object = URL.createObjectURL(image);
        setResource({ page, retry, src: object });
      })
      .catch(() => {
        if (!ctrl.signal.aborted) setResource({ page, retry });
      });
    return () => {
      ctrl.abort();
      if (object) URL.revokeObjectURL(object);
    };
  }, [url, token, page, retry]);
  const box = focus?.page === page ? focus.bbox : undefined;
  return (
    <div className="rv-page">
      <div className="rv-bar">
        <button
          disabled={!page}
          onClick={() => go({ page: page - 1, field: focus })}
        >
          Previous
        </button>
        <b>
          Page {page + 1} / {pages}
        </b>
        <button
          disabled={page + 1 >= pages}
          onClick={() => go({ page: page + 1, field: focus })}
        >
          Next
        </button>
      </div>
      {failed ? (
        <p role="alert">
          Source unavailable.{" "}
          <button onClick={() => setRetry((n) => n + 1)}>Retry page</button>
        </p>
      ) : src ? (
        <div className="rv-paper">
          <img alt={"Original invoice page " + (page + 1)} src={src} />
          {box && (
            <mark
              style={{
                left: 100 * box[0] + "%",
                top: 100 * box[1] + "%",
                width: 100 * (box[2] - box[0]) + "%",
                height: 100 * (box[3] - box[1]) + "%",
              }}
            />
          )}
        </div>
      ) : (
        <p role="status">Rendering invoice…</p>
      )}
      {focus && (
        <p>
          Original text · {focus.raw} · {focus.source.toUpperCase()} ·{" "}
          {Math.round(focus.conf * 100)}% confidence
        </p>
      )}
    </div>
  );
}

function Findings({
  result: r,
  revision,
}: {
  result: Comparison;
  revision: Revision;
}) {
  const c = r.evidence;
  return (
    <div className="rv-findings">
      <h3>{status(r.route)}</h3>
      <p>
        {revision.status === "matched" || revision.status === "pending_approval"
          ? r.role
            ? "Next review by " + status(r.role)
            : "Resolve the findings before submitting."
          : "Saved evaluation at revision " + revision.revision}
      </p>
      {r.codes.map((code) => (
        <p className="rv-issue" key={code}>
          <b>{status(code)}</b>
          <br />
          {help[code] ??
            "Verify the adjustment against the order before proceeding."}
        </p>
      ))}
      {c.order && (
        <p>
          {c.order} · revision {c.revision} · {c.vendor} · {c.vendor_name}
        </p>
      )}
      {r.lines.map((match, i) => {
        const line = c.lines?.find((l) => l.id === match.line_id);
        if (!line)
          return (
            <p key={i}>
              Line {i + 1} · {match.candidates.length} possible matches
            </p>
          );
        return (
          <article key={i}>
            <b>
              Line {i + 1} → {line.sku} · {line.description}
            </b>
            <p>
              Billed {revision.claim?.lines[i]?.quantity}{" "}
              {revision.claim?.lines[i]?.unit} at{" "}
              {money(revision.claim?.lines[i]?.unit_price)} ={" "}
              {money(revision.claim?.lines[i]?.amount)}
              <br />
              Ordered {line.quantity} {line.unit} at {money(line.unit_price)}
              <br />
              Net received {line.accepted ?? "unknown"} · Committed{" "}
              {line.allocated}
              <br />
              Available {match.remaining ?? "unknown"} · Excess{" "}
              {match.excess ?? "unknown"}
            </p>
            {match.gap != null && (
              <p>
                Unit price change {match.increase_pct}%<br />
                Quantity gap {money(match.quantity_gap)} + price difference{" "}
                {money(match.price_gap)} = <b>{money(match.gap)}</b>
              </p>
            )}
            {line.receipts.map((m) => (
              <div key={m.number}>
                {m.number} · {m.date} · {m.kind} {m.quantity}
              </div>
            ))}
          </article>
        );
      })}
      {c.scope && (
        <article>
          <b>
            {c.scope.period} · {c.scope.department} / {c.scope.category}
          </b>
          <p>
            Allocated {money(c.allocation)} · Free {money(c.free)}
            <br />
            Posted invoices {money(c.posted)} · Pending {money(c.pending)}
            <br />
            Reserved for PO {money(c.reserved)} · Applied {money(r.covered)}
            <br />
            Additional funds needed {money(r.uncovered)} · Shortfall{" "}
            {money(r.shortfall)}
            <br />
            Billed {money(revision.claim?.total)} / calculated{" "}
            {money(r.expected_total)}
          </p>
          <details>
            <summary>Budget entries</summary>
            {c.sources?.map((source) => (
              <p key={source.id}>
                {source.reference} / {source.kind} / {money(source.amount)}
              </p>
            ))}
          </details>
        </article>
      )}
      {[c.price, c.amount].map(
        (rule) =>
          rule && (
            <article key={rule.id}>
              <b>
                {rule.title} · v{rule.version}
              </b>
              <p>
                {status(rule.metric)} {rule.operator} {rule.threshold} →{" "}
                {status(rule.route)}
                <br />
                {rule.source} § {rule.section}
                {rule.page ? " · page " + rule.page : ""}
              </p>
              {rule.excerpt}
            </article>
          ),
      )}
    </div>
  );
}

function Fields({
  revision: v,
  save,
  focus,
  editable,
  dirty,
}: {
  revision: Revision;
  save: Send;
  focus: (field?: EvidenceField) => void;
  editable: boolean;
  dirty: () => void;
}) {
  const [indices, setIndices] = useState(() =>
    Array.from(
      { length: v.claim?.lines.length ?? v.extraction.line_count },
      (_, i) => i,
    ),
  );
  const next = useRef(indices.length);
  const [tax, setTax] = useState(v.claim?.tax_basis ?? "unknown");
  function field(name: string, label: string, type = "text", optional = false) {
    const original = v.extraction.fields[name];
    const [prefix, index, key] = name.split(".");
    const current =
      prefix === "lines" ? v.claim?.lines[Number(index)] : v.claim;
    const saved = current?.[(key ?? name) as keyof typeof current];
    const value = String(current ? (saved ?? "") : (original?.value ?? ""));
    return (
      <label>
        {label}
        {original && (
          <button
            className="rv-cite"
            type="button"
            onClick={() => focus({ ...original })}
          >
            p.{original.page + 1} · {Math.round(original.conf * 100)}%
            {current && value !== original.value ? " · edited" : ""}
          </button>
        )}
        <input
          name={name}
          type={type}
          onFocus={() => focus(original)}
          readOnly={!editable}
          required={!optional}
          defaultValue={value}
          maxLength={120}
        />
      </label>
    );
  }
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    save("/extraction", {
      expected_revision: v.revision,
      reason: data.get("reason"),
      claim: toClaim(data, indices),
    });
  }
  return (
    <form onSubmit={submit} onChange={dirty}>
      <h3>Invoice fields</h3>
      <small>
        Choose a page reference to see the source. Check unmarked fields
        manually.
      </small>
      <div className="rv-grid">
        {field("number", "Invoice number")}
        {field("invoice_date", "Invoice date", "date")}
        {field("po_number", "PO number", "text", true)}
        {field("vendor_code", "Verified vendor code")}
        {field("currency", "Currency")}
        {field("total", "Grand total")}
      </div>
      {v.extraction.fields.buyer_name && (
        <button
          type="button"
          onClick={() => focus(v.extraction.fields.buyer_name)}
        >
          Buyer text / {v.extraction.fields.buyer_name.raw}
        </button>
      )}
      {v.extraction.fields.vendor_name && (
        <button
          type="button"
          onClick={() => focus(v.extraction.fields.vendor_name)}
        >
          Supplier text · {v.extraction.fields.vendor_name.raw}
        </button>
      )}
      {indices.map((i, n) => {
        const line = (key: string, name: string, optional = false) =>
          field("lines." + i + "." + key, name, "text", optional);
        const choices = v.result?.evidence.lines;
        return (
          <article key={i}>
            <div className="rv-bar">
              <b>Invoice line {n + 1}</b>
              {editable && indices.length > 1 && (
                <button
                  type="button"
                  onClick={() => {
                    dirty();
                    setIndices((ids) => ids.filter((id) => id !== i));
                  }}
                >
                  Remove
                </button>
              )}
            </div>
            {line("description", "Description")}
            <div className="rv-grid">
              {line("sku", "SKU (optional)", true)}
              {line("position", "PO line (optional)", true)}
              {line("unit", "Unit")}
              {line("quantity", "Quantity")}
              {line("unit_price", "Unit price")}
              {line("amount", "Line total")}
            </div>
            {choices && (
              <label>
                Manual link
                <select
                  disabled={!editable}
                  name={"lines." + i + ".selected"}
                  defaultValue={v.claim?.lines[i]?.selected ?? ""}
                >
                  <option value="">Use matching rules</option>
                  {choices.map((l) => (
                    <option value={l.id} key={l.id}>
                      {l.position} · {l.sku} · {l.description}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </article>
        );
      })}
      {editable && indices.length < 100 && (
        <button
          type="button"
          onClick={() => {
            dirty();
            setIndices([...indices, next.current++]);
          }}
        >
          Add invoice line
        </button>
      )}
      <label>
        GST basis
        <select
          name="tax_basis"
          disabled={!editable}
          value={tax}
          onChange={(e) => setTax(e.target.value as typeof tax)}
        >
          <option value="unknown">Not confirmed</option>
          <option value="excluded">Excluded by source</option>
          <option value="itemized">Itemized GST</option>
        </select>
      </label>
      {tax === "itemized" && (
        <div className="rv-grid">
          {field("cgst", "CGST")}
          {field("sgst", "SGST")}
          {field("igst", "IGST")}
        </div>
      )}
      <small>
        Enter 0 only for confirmed zero amounts. Use plain decimals without
        commas.
      </small>
      <div className="rv-grid">
        {field("discount", "Discount")}
        {field("charges", "Charges")}
        {field("rounding", "Rounding")}
      </div>
      {editable && (
        <>
          <label className="choice">
            <input type="checkbox" name="confirmed" />I verified the buyer,
            supplier, dates, items, units and amounts against the source and
            buyer records.
          </label>
          {reason()}
          <button className="primary">Save fields and reconcile</button>
        </>
      )}
    </form>
  );
}

function Actions({
  v,
  roles,
  send,
  dirty,
}: {
  v: Revision;
  roles: string[];
  send: Send;
  dirty: boolean;
}) {
  const options: [string, string][] = [];
  if (roles.includes("accountant")) {
    if (
      [
        "matched",
        "held",
        "awaiting_data",
        "returned",
        "cancelled",
        "expired",
      ].includes(v.status) &&
      v.claim
    )
      options.push(["reconcile", "Recheck buyer records"]);
    if (v.status === "matched")
      options.push(["submit", "Submit for independent review"]);
    if (v.status === "pending_approval")
      options.push(["cancel", "Cancel submission"]);
  }
  if (v.status === "pending_approval" && roles.includes(v.result?.role ?? ""))
    options.push(
      ["return", "Return for clarification"],
      ["reject", "Reject"],
      ["approve", "Approve in simulation"],
    );
  if (v.status === "approved" && roles.includes("finance_head"))
    options.push(["reverse", "Reverse simulation posting"]);
  if (!options.length) return null;
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        const fields = new FormData(e.currentTarget);
        const action = fields.get("action");
        const base = {
          expected_revision: v.revision,
          reason: fields.get("reason"),
        };
        if (action === "reconcile" || action === "submit")
          send("/reconcile", { ...base, submit: action === "submit" });
        else send("/decisions", { ...base, decision: action });
      }}
    >
      {dirty && <p>Save your edited fields before continuing.</p>}
      <label>
        Next step
        <select name="action">
          {options.map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
      </label>
      {reason()}
      <button disabled={dirty} className="primary">
        Confirm action
      </button>
    </form>
  );
}

function Finance({
  records,
  moves,
  send,
}: {
  records: Records;
  moves: Move[];
  send: Send;
}) {
  return (
    <details>
      <summary>Simulation · prior spend and PO reservations</summary>
      <p>
        Only enter spending outside the invoices reviewed here. An approved
        order identifies the department and category. A reservation applies to
        that order only.
      </p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          send(
            "/shadow-entries",
            Object.fromEntries(new FormData(e.currentTarget)),
          );
        }}
      >
        <label>
          Approved order
          <select name="order_id" required>
            <option value="">Select an order</option>
            {records.orders
              .filter((o) => o.status === "approved")
              .map((o) => (
                <option value={o.id} key={o.id}>
                  {o.number} · {o.department} / {o.category}
                </option>
              ))}
          </select>
        </label>
        <label>
          Entry
          <select name="kind">
            <option value="spend">Prior spending</option>
            <option value="reserve">Reserve for order</option>
            <option value="release">Release unused reservation</option>
            <option value="increase">Increase budget</option>
            <option value="decrease">Decrease budget</option>
          </select>
        </label>
        <div className="rv-grid">
          <label>
            Unique reference
            <input required name="reference" />
          </label>
          <label>
            Month
            <input type="month" name="period" required />
          </label>
          <label>
            Amount in INR
            <input name="amount" required />
          </label>
        </div>
        {reason()}
        <button className="primary">Post simulation entry</button>
      </form>
      {moves.map((m) => (
        <p key={m.reference}>
          {m.period} · {m.reference} ·{" "}
          {records.orders.find((o) => o.id === m.order_id)?.number} · {m.kind} ·{" "}
          {money(m.amount)}
        </p>
      ))}
    </details>
  );
}

export default function Review({ base, token, roles }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const processing = useProcessing();
  const [inbox, setInbox] = useState<Invoice[]>([]);
  const [records, setRecords] = useState<Records>();
  const [moves, setMoves] = useState<Move[]>([]);
  const [id, setId] = useState("");
  const [current, setCurrent] = useState<Revision>();
  const [history, setHistory] = useState<Revision[]>([]);
  const [past, setPast] = useState<Revision>();
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 15000);
    return () => clearInterval(timer);
  }, []);
  const [focus, setFocus] = useState<EvidenceField>();
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [dirty, setDirty] = useState(false);
  const [notice, setNotice] = useState("");
  const retry = useRef({ signature: "", key: "" });
  const selection = past ?? current;
  const accountant = roles.includes("accountant");
  const finance = roles.includes("finance_head");
  function message(e: unknown) {
    setError(
      e instanceof Error &&
        !(e instanceof TypeError || e instanceof DOMException)
        ? e.message
        : "Request interrupted. Refresh to check the saved state.",
    );
  }
  async function load(target: string) {
    setBusy(
      target ? "Loading invoice and source evidence…" : "Loading invoices…",
    );
    setError("");
    setNotice("");
    setPast(undefined);
    setFocus(undefined);
    setDirty(false);
    setCurrent(undefined);
    setId(target);
    try {
      if (!target) {
        processing.refresh();
        setInbox(await api(base, token, "/invoices"));
        if (finance) {
          setRecords(await api(base, token, "/procurement"));
          setMoves(await api(base, token, "/shadow-entries"));
        }
      } else {
        const url = "/invoices/" + target;
        const latest: Revision = await api(base, token, url);
        const list: Revision[] = await api(base, token, url + "/runs");
        setHistory(list);
        setCurrent(list[0] ?? latest);
      }
    } catch (e) {
      message(e);
    } finally {
      setBusy("");
      dialog.current?.scrollTo(0, 0);
    }
  }
  async function send(path: string, body: unknown) {
    const url =
      path === "/shadow-entries"
        ? path
        : (path === "/decisions" ? "/approvals/" : "/invoices/") + id + path;
    const signature = JSON.stringify([url, body]);
    if (signature !== retry.current.signature)
      retry.current = { signature, key: crypto.randomUUID() };
    setBusy("Saving and checking the latest records…");
    setError("");
    setNotice("");
    try {
      const saved = await api(base, token, url, {
        body,
        key: retry.current.key,
      });
      retry.current = { signature: "", key: "" };
      await load(id);
      setNotice(
        id
          ? "Saved revision " + saved.revision + " · " + status(saved.status)
          : "Simulation entry posted.",
      );
    } catch (e) {
      message(e);
    } finally {
      setBusy("");
      dialog.current?.scrollTo(0, 0);
    }
  }
  function download() {
    const href = URL.createObjectURL(
      new Blob(
        [
          JSON.stringify(
            { notice: current?.notice, document: id, history },
            null,
            2,
          ),
        ],
        { type: "application/json" },
      ),
    );
    const link = document.createElement("a");
    link.href = href;
    link.download = "invoice-review-" + id + ".json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(href), 10000);
  }
  const expired =
    selection?.expires_at && Date.parse(selection.expires_at) <= now;
  const v =
    selection && expired ? { ...selection, status: "expired" } : selection;
  const editable =
    !!v &&
    accountant &&
    !past &&
    [
      "matched",
      "held",
      "awaiting_data",
      "returned",
      "cancelled",
      "expired",
    ].includes(v.status);
  return (
    <div className="procurement rv">
      <div className="record-heading">
        <h2>Invoice review</h2>
        <button
          onClick={() => {
            dialog.current?.showModal();
            void load("");
          }}
        >
          Open inbox
        </button>
      </div>
      <dialog
        ref={dialog}
        aria-label="Invoice review"
        onCancel={(e) => {
          if (busy) e.preventDefault();
        }}
        onClose={() => {
          setId("");
          setCurrent(undefined);
          setPast(undefined);
          setHistory([]);
          setInbox([]);
          setRecords(undefined);
          setMoves([]);
        }}
      >
        <div className="rv-bar">
          <b>Invoice review · Simulation only</b>
          <button disabled={!!busy} onClick={() => dialog.current?.close()}>
            Close
          </button>
        </div>
        <p>
          InvoiceGuard flags anomalies for human review. It does not determine
          fraud.
        </p>
        <div className="rv-bar">
          {id && (
            <button disabled={!!busy} onClick={() => void load("")}>
              ← Inbox
            </button>
          )}
          <button disabled={!!busy} onClick={() => void load(id)}>
            Refresh
          </button>
        </div>
        <p role="status">{busy || notice}</p>
        {error && <p role="alert">{error}</p>}
        <fieldset disabled={!!busy}>
          {!id ? (
            <>
              {finance && records && (
                <Finance records={records} moves={moves} send={send} />
              )}
              {!busy && !error && !inbox.length && (
                <p>
                  {accountant
                    ? "No verified uploads. Use Documents in the workspace to upload a bill."
                    : "No invoices available for review."}
                </p>
              )}
              {inbox.map((row) => {
                const job = processing.jobs.get(row.id);
                const awaiting = row.status === "verified";
                return (
                  <button
                    className="rv-row"
                    disabled={awaiting && job?.status !== "complete"}
                    key={row.id}
                    onClick={() => void load(row.id)}
                  >
                    <b>{row.name}</b>
                    <span>
                      {awaiting
                        ? stageLabel(job, processing.state)
                        : row.expires_at && Date.parse(row.expires_at) <= now
                          ? "expired"
                          : status(row.status)}
                    </span>
                    <time>
                      {new Date(
                        awaiting && job ? job.updated_at : row.updated,
                      ).toLocaleString()}
                    </time>
                  </button>
                );
              })}
            </>
          ) : (
            v && (
              <>
                <div className="rv-bar">
                  <h3>
                    {inbox.find((row) => row.id === id)?.name} ·{" "}
                    {status(v.status)} · r{v.revision}
                  </h3>
                  {history.length > 0 && (
                    <button onClick={download}>Download history JSON</button>
                  )}
                </div>
                {v.expires_at && (
                  <p>
                    Reservation expires{" "}
                    {new Date(v.expires_at).toLocaleString()}. Expired requests
                    need a fresh evaluation.
                  </p>
                )}
                {history.length > 0 && (
                  <details>
                    <summary>Evidence and decisions · {history.length}</summary>
                    {history.map((h) => (
                      <p key={h.revision}>
                        <button
                          onClick={() => {
                            if (h.revision === v.revision) return;
                            setPast(h === history[0] ? undefined : h);
                            setFocus(undefined);
                            setDirty(false);
                          }}
                        >
                          r{h.revision} · {h.action} · {status(h.status)}
                        </button>{" "}
                        · {new Date(h.created_at!).toLocaleString()} · {h.actor}
                        <br />
                        {h.reason}
                      </p>
                    ))}
                  </details>
                )}
                {past && (
                  <button
                    onClick={() => {
                      setPast(undefined);
                      setFocus(undefined);
                      setDirty(false);
                    }}
                  >
                    Viewing history · Return to current revision
                  </button>
                )}
                <div className="rv-layout">
                  <Page
                    url={base + "/invoices/" + id}
                    token={token}
                    focus={focus}
                    pages={v.extraction.pages}
                  />
                  <div key={v.revision}>
                    {v.result && <Findings result={v.result} revision={v} />}
                    {!past && (
                      <Actions v={v} roles={roles} dirty={dirty} send={send} />
                    )}
                    <Fields
                      revision={v}
                      save={send}
                      focus={setFocus}
                      editable={editable}
                      dirty={() => setDirty(true)}
                    />
                  </div>
                </div>
              </>
            )
          )}
        </fieldset>
      </dialog>
    </div>
  );
}
