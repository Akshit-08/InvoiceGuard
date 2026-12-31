import { CsvImport } from "./CsvImport";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, orderBody, type Records } from "./procurementApi";

function field(name: string, title: string, placeholder = "", type = "text") {
  return (
    <label>
      {title}
      <input
        name={name}
        required
        type={type}
        placeholder={placeholder}
        maxLength={120}
      />
    </label>
  );
}
function scope() {
  return (
    <>
      {field("department", "Department", "Operations")}
      {field("category", "Category", "Furniture")}
    </>
  );
}
function plain(value: string) {
  return value.includes(".")
    ? value.replace(/0+$/, "").replace(/\.$/, "")
    : value;
}
export function Procurement({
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
  const base = "/api/v2/orgs/" + org;
  const can = (p: string) => permissions.includes(p);
  const [records, setRecords] = useState<Records>();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [reload, setReload] = useState(0);
  const [count, setCount] = useState(1);
  const retry = useRef({ signature: "", key: "" });
  useEffect(() => {
    const ctrl = new AbortController();
    api(base, token, "/procurement", undefined, ctrl.signal)
      .then((data) => {
        if (!ctrl.signal.aborted) setRecords(data);
      })
      .catch(() => {
        if (!ctrl.signal.aborted) {
          setRecords(undefined);
          setError(
            "Unable to load records. Check the API and your workspace access.",
          );
        }
      });
    return () => ctrl.abort();
  }, [base, token, reload]);
  async function save(
    path: string,
    body: unknown,
    message: string,
    form?: HTMLFormElement,
  ) {
    const signature = JSON.stringify([path, body]);
    if (retry.current.signature !== signature)
      retry.current = { signature, key: crypto.randomUUID() };
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api(base, token, path, { body, key: retry.current.key });
      retry.current = { signature: "", key: "" };
      form?.reset();
      if (path === "/purchase-orders") setCount(1);
      setNotice(message);
      setReload((n) => n + 1);
    } catch (e) {
      setError(
        e instanceof Error && !(e instanceof TypeError)
          ? e.message
          : "Connection interrupted. Refresh to check whether the change was saved.",
      );
    } finally {
      setBusy(false);
    }
  }
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const data = new FormData(form);
    const values = Object.fromEntries(data.entries());
    switch (form.getAttribute("name")) {
      case "member": {
        const id = String(values.id).trim();
        if (
          !/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i.test(
            id,
          ) ||
          !data.getAll("roles").length
        ) {
          setError("Enter a user UUID and choose at least one role.");
          return;
        }
        void save(
          "/members/" + id,
          {
            roles: data.getAll("roles"),
            reason: values.reason,
            active: true,
            expected_revision: 0,
          },
          "New member added. Ask them to refresh their workspace.",
          form,
        );
        break;
      }
      case "vendor":
        void save("/vendors", values, "Vendor added.", form);
        break;
      case "order":
        void save(
          "/purchase-orders",
          orderBody(data, count),
          "Submitted for independent manager approval.",
          form,
        );
        break;
      case "receipt": {
        const order = records?.orders.find((o) =>
          o.lines.some((l) => l.id === values.line_id),
        );
        if (order)
          void save(
            "/receipts",
            {
              ...values,
              order_id: order.id,
              expected_revision: order.revision,
            },
            "Goods movement recorded.",
            form,
          );
        break;
      }
      case "budget":
        void save(
          "/budgets/entries",
          { ...values, currency: "INR" },
          "Allocation posted.",
          form,
        );
    }
  }
  const approved = records?.orders.filter((o) => o.status === "approved") ?? [];
  return (
    <div className="procurement">
      <div className="record-heading">
        <h2>Procurement</h2>
        <button
          disabled={busy}
          onClick={() => {
            setError("");
            setNotice("");
            setReload((n) => n + 1);
          }}
        >
          Refresh
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      <p role="status">
        {busy
          ? "Saving…"
          : notice || (!records && !error ? "Loading records…" : "")}
      </p>
      {records && (
        <>
          {can("members.manage") && (
            <details>
              <summary>Add a workspace member</summary>
              <form name="member" onSubmit={submit}>
                <small>
                  New members only. Verify the user ID in Supabase
                  Authentication before granting access.
                </small>
                {field("id", "Supabase user UUID")}
                {[
                  "buyer",
                  "manager",
                  "receiving",
                  "finance_head",
                  "accountant",
                ].map((role) => (
                  <label className="choice" key={role}>
                    <input type="checkbox" name="roles" value={role} />
                    {role.replace("_", " ")}
                  </label>
                ))}
                {field("reason", "Reason for access")}
                <button className="primary" disabled={busy}>
                  Grant selected roles
                </button>
              </form>
            </details>
          )}
          {can("orders.submit") && (
            <>
              <CsvImport
                key={org + user}
                base={base}
                token={token}
                refresh={() => setReload((n) => n + 1)}
              />
              <details>
                <summary>Add vendor</summary>
                <form name="vendor" onSubmit={submit}>
                  {field("code", "Vendor code", "V-07")}
                  {field("name", "Vendor name", "Office Supplies")}
                  <button className="primary" disabled={busy}>
                    Save vendor
                  </button>
                </form>
              </details>
              <details>
                <summary>Submit purchase order</summary>
                {!records.vendors.length ? (
                  <p>Add a vendor first.</p>
                ) : (
                  <form name="order" onSubmit={submit}>
                    <label>
                      Vendor
                      <select name="vendor_id" required>
                        {records.vendors.map((v) => (
                          <option key={v.id} value={v.id}>
                            {v.code} · {v.name}
                          </option>
                        ))}
                      </select>
                    </label>
                    {field("number", "Order number", "PO-101")}
                    <label>
                      Current revision · 0 for new orders
                      <input
                        type="number"
                        name="revision"
                        min="0"
                        defaultValue="0"
                        required
                      />
                    </label>
                    {scope()}
                    {Array.from({ length: count }, (_, i) => (
                      <fieldset key={i}>
                        <legend>Line {i + 1}</legend>
                        {field("sku" + i, "SKU", "CHAIR-1")}
                        {field(
                          "description" + i,
                          "Description",
                          "Office chair",
                        )}
                        {field("unit" + i, "Unit", "each")}
                        {field("quantity" + i, "Quantity", "10")}
                        {field("unit_price" + i, "Unit price (INR)", "5000.00")}
                      </fieldset>
                    ))}
                    {count < 100 && (
                      <button type="button" onClick={() => setCount(count + 1)}>
                        + Add line
                      </button>
                    )}
                    {count > 1 && (
                      <button type="button" onClick={() => setCount(count - 1)}>
                        Remove last line
                      </button>
                    )}
                    <button className="primary" disabled={busy}>
                      Submit for approval
                    </button>
                  </form>
                )}
              </details>
            </>
          )}
          {can("receipts.confirm") && (
            <details>
              <summary>Record delivery or return</summary>
              {!approved.length ? (
                <p>An approved order is required.</p>
              ) : (
                <form name="receipt" onSubmit={submit}>
                  <label>
                    Order line
                    <select name="line_id" required>
                      {approved.flatMap((o) =>
                        o.lines.map((l, i) => (
                          <option key={l.id} value={l.id}>
                            {o.number} · {i + 1} · {l.sku} ({l.unit})
                          </option>
                        )),
                      )}
                    </select>
                  </label>
                  {field("number", "Receipt or return number", "GRN-98")}
                  {field("received_on", "Movement date", "", "date")}
                  <label>
                    Movement
                    <select name="kind">
                      <option value="accept">Accepted</option>
                      <option value="return">Returned</option>
                    </select>
                  </label>
                  {field("quantity", "Quantity", "8")}
                  <button className="primary" disabled={busy}>
                    Post movement
                  </button>
                </form>
              )}
            </details>
          )}
          {can("budgets.allocate") && (
            <details>
              <summary>Allocate budget</summary>
              <form name="budget" onSubmit={submit}>
                {field("reference", "Finance reference", "FIN-01")}
                {scope()}
                {field("period", "Month", "2027-01", "month")}
                {field("amount", "Allocation (INR)", "100000.00")}
                <button className="primary" disabled={busy}>
                  Post allocation
                </button>
              </form>
            </details>
          )}
          <h2>Purchase orders · {records.orders.length}</h2>
          {!records.orders.length && <p>No orders submitted yet.</p>}
          {records.orders.map((o) => (
            <article key={o.id}>
              <strong>
                {o.number} · Rev {o.revision}
              </strong>{" "}
              <span>{o.status}</span>
              <div>
                {records.vendors.find((v) => v.id === o.vendor_id)?.name} ·{" "}
                {o.department} / {o.category}
              </div>
              {o.lines.map((l, i) => (
                <div className="po-line" key={l.id}>
                  {i + 1}. {l.description} ({l.sku})<br />
                  {plain(l.quantity)} {l.unit} × ₹{plain(l.unit_price)}
                  <br />
                  {l.net_accepted === null
                    ? "No receipt recorded"
                    : "Net received · " + plain(l.net_accepted)}
                </div>
              ))}
              {can("orders.approve") &&
                o.status === "submitted" &&
                (o.actor === user ? (
                  <small>Another manager must approve your submission.</small>
                ) : (
                  <button
                    className="primary"
                    disabled={busy}
                    onClick={() =>
                      void save(
                        "/purchase-orders/" + o.id + "/approve",
                        { expected_revision: o.revision },
                        "Order approved.",
                      )
                    }
                  >
                    Approve {o.number} · Rev {o.revision}
                  </button>
                ))}
            </article>
          ))}
          <details>
            <summary>Goods movements · {records.receipts.length}</summary>
            {records.receipts.map((r) => {
              const order = approved.find((o) => o.id === r.order_id);
              return (
                <article key={r.id}>
                  {r.number} · {r.received_on}
                  <br />
                  {order?.number} ·{" "}
                  {order?.lines.find((l) => l.id === r.line_id)?.sku} ·{" "}
                  {r.kind === "accept" ? "+" : "−"}
                  {plain(r.quantity)}
                </article>
              );
            })}
          </details>
          <details>
            <summary>Budget allocations · {records.allocations.length}</summary>
            {records.allocations.map((b) => (
              <article key={b.id}>
                <strong>₹{b.amount}</strong> · {b.period}
                <br />
                {b.department} / {b.category} · {b.reference}
              </article>
            ))}
          </details>
        </>
      )}
    </div>
  );
}
