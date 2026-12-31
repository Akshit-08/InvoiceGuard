export interface Workspace {
  id: string;
  name: string;
  roles?: string[];
  permissions?: string[];
}
export async function loadWorkspace(
  token: string,
  id: string | undefined,
  signal: AbortSignal,
): Promise<Workspace[]> {
  if (
    id !== undefined &&
    !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id)
  )
    throw new Error("Workspace unavailable.");
  const path = id ? "/api/v2/orgs/" + id : "/api/v2/me/workspaces";
  let response: Response;
  try {
    response = await fetch(path, {
      headers: { Authorization: "Bearer " + token },
      signal: AbortSignal.any([signal, AbortSignal.timeout(15000)]),
      cache: "no-store",
      redirect: "error",
    });
  } catch {
    throw new Error("Cannot reach LedgerFlow. Check the API connection.");
  }
  if (response.status === 401)
    throw new Error("Session expired. Sign out and sign in again.");
  if (response.status === 404)
    throw new Error(
      id
        ? "Workspace unavailable."
        : "Workspace discovery unavailable. Check the API version.",
    );
  if (
    !response.ok ||
    !response.headers.get("content-type")?.includes("application/json")
  )
    throw new Error(
      "Workspace service unavailable. Check that the API is running and upgraded.",
    );
  const data = await response.json();
  const rows = id ? [data] : data;
  if (
    !Array.isArray(rows) ||
    rows.some(
      (row) => typeof row?.name !== "string" || typeof row.id !== "string",
    ) ||
    (id && rows[0].id !== id)
  )
    throw new Error("Unexpected workspace response.");
  return rows;
}
