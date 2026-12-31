import { useState } from "react";
import type { components } from "./contracts";
import { api } from "./procurementApi";

type Source = components["schemas"]["Source"];
type Preview = components["schemas"]["Preview"];
const normalize = (s: string) => s.toLowerCase().replace(/[ _-]/g, "");

export function CsvImport({
  base,
  token,
  refresh,
}: {
  base: string;
  token: string;
  refresh: () => void;
}) {
  const [kind, setKind] = useState<Source["kind"]>("vendors");
  const [source, setSource] = useState("");
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [columns, setColumns] = useState<Preview>();
  const [preview, setPreview] = useState<Preview>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState("");
  function clear() {
    setColumns(undefined);
    setSource("");
    setPreview(undefined);
    setError("");
    setNotice("");
    setMapping({});
  }
  async function send(body: Source, id?: string): Promise<Preview> {
    return api(
      base,
      token,
      id ? "/imports/" + id + "/commit" : "/imports/preview",
      { body, key: crypto.randomUUID() },
    );
  }
  async function read(file?: File) {
    clear();
    if (!file) return;
    if (
      !file.size ||
      file.size > 524288 ||
      !file.name.toLowerCase().endsWith(".csv")
    ) {
      setError("Choose a non-empty CSV up to 512 KiB.");
      return;
    }
    setBusy("Reading columns…");
    try {
      const text = new TextDecoder("utf-8", {
        fatal: true,
        ignoreBOM: true,
      }).decode(await file.arrayBuffer());
      const data = await send({ kind, source: text });
      setColumns(data);
      setSource(text);
      setMapping(
        Object.fromEntries(
          data.fields.map((field) => [
            field,
            data.headers.find((h) => normalize(h) === normalize(field)) ?? "",
          ]),
        ),
      );
    } catch (e) {
      setError(
        e instanceof TypeError
          ? "Check your connection and save the file as UTF-8 CSV."
          : (e as Error).message,
      );
    } finally {
      setBusy("");
    }
  }
  async function check(id?: string) {
    setBusy(id ? "Importing…" : "Checking rows…");
    setError("");
    setNotice("");
    try {
      const result = await send({ kind, source, mapping }, id);
      setPreview(result);
      if (result.imported) {
        setNotice(
          (id ? "Imported" : "Already imported") +
            " · " +
            result.count +
            " " +
            (kind === "vendors"
              ? "vendor(s)."
              : "order(s) submitted for independent approval."),
        );
        refresh();
      }
    } catch (e) {
      setError(
        e instanceof TypeError || e instanceof DOMException
          ? "Connection interrupted. Retry with the same file and mapping to check its status."
          : (e as Error).message,
      );
    } finally {
      setBusy("");
    }
  }
  const selected = columns?.fields.map((f) => mapping[f]) ?? [];
  const duplicate =
    selected.filter(Boolean).length !== new Set(selected.filter(Boolean)).size;
  return (
    <details className="csv-import">
      <summary>Import CSV</summary>
      <p>
        Import vendors first, then new purchase orders. Use a comma-separated
        UTF-8 file with headers, up to 500 rows and 512 KiB. Only include data
        for this workspace.
      </p>
      <fieldset disabled={!!busy}>
        <label>
          Record type
          <select
            value={kind}
            onChange={(e) => {
              clear();
              setKind(e.target.value as Source["kind"]);
            }}
          >
            <option value="vendors">Vendors</option>
            <option value="orders">Purchase orders</option>
          </select>
        </label>
        {kind === "orders" && (
          <p>
            Use one row per line and repeat the order number. Include INR in the
            currency column. A different manager must approve each order.
          </p>
        )}
        <label>
          CSV file
          <input
            key={kind}
            type="file"
            accept=".csv"
            onChange={(e) => void read(e.target.files?.[0])}
          />
        </label>
        {columns && (
          <>
            <strong>Match each field to a column</strong>
            <div className="csv-map">
              {columns.fields.map((f) => (
                <label key={f}>
                  {f.replaceAll("_", " ")}
                  <select
                    value={mapping[f]}
                    onChange={(e) => {
                      setMapping({ ...mapping, [f]: e.target.value });
                      setPreview(undefined);
                      setError("");
                      setNotice("");
                    }}
                  >
                    <option value="">Choose column</option>
                    {columns.headers.map((h) => (
                      <option key={h} value={h}>
                        {h}
                      </option>
                    ))}
                  </select>
                </label>
              ))}
            </div>
            {duplicate && (
              <span role="alert">
                Choose a different column for each field.
              </span>
            )}
            <button
              disabled={duplicate || selected.includes("")}
              onClick={() => void check()}
            >
              Preview rows
            </button>
          </>
        )}
        {preview &&
          !preview.imported &&
          (preview.errors.length ? (
            <div role="alert">
              <strong>
                Fix the file and select it again. No records saved.
              </strong>
              <ul>
                {preview.errors.map((msg, i) => (
                  <li key={i}>{msg}</li>
                ))}
              </ul>
            </div>
          ) : (
            preview.batch_id && (
              <>
                <strong>
                  {preview.rows.length} rows · {preview.count} new {kind}
                </strong>
                <div className="csv-table" tabIndex={0}>
                  <table>
                    <thead>
                      <tr>
                        {preview.fields.map((f) => (
                          <th key={f}>{f.replaceAll("_", " ")}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {preview.rows.map((r, i) => (
                        <tr key={i}>
                          {preview.fields.map((f) => (
                            <td key={f}>{r[f]}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <button onClick={() => void check(preview.batch_id!)}>
                  Confirm import
                </button>
              </>
            )
          ))}
      </fieldset>
      {error && <p role="alert">{error}</p>}
      <p role="status">{busy || notice}</p>
    </details>
  );
}
