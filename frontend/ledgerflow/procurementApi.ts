import type { components } from "./contracts";
export type Line = {
  id: string;
  sku: string;
  description: string;
  unit: string;
  quantity: string;
  unit_price: string;
  net_accepted: string | null;
};
export type Order = {
  id: string;
  actor: string;
  vendor_id: string;
  number: string;
  revision: number;
  status: string;
  department: string;
  category: string;
  lines: Line[];
};
export type Records = {
  vendors: { id: string; code: string; name: string }[];
  orders: Order[];
  receipts: {
    id: string;
    number: string;
    order_id: string;
    line_id: string;
    kind: string;
    quantity: string;
    received_on: string;
  }[];
  allocations: {
    id: string;
    reference: string;
    amount: string;
    department: string;
    category: string;
    period: string;
  }[];
};
export function orderBody(
  data: FormData,
  count: number,
): components["schemas"]["Order"] {
  const get = (name: string) => String(data.get(name) ?? "").trim();
  return {
    number: get("number"),
    expected_revision: Number(get("revision")),
    vendor_id: get("vendor_id"),
    department: get("department"),
    category: get("category"),
    currency: "INR",
    lines: Array.from({ length: count }, (_, i) => ({
      sku: get("sku" + i),
      description: get("description" + i),
      unit: get("unit" + i),
      quantity: get("quantity" + i),
      unit_price: get("unit_price" + i),
    })),
  };
}
export async function api(
  base: string,
  token: string,
  path: string,
  change?: { body: unknown; key: string },
  signal?: AbortSignal,
) {
  const timeout = AbortSignal.timeout(
    path.startsWith("/invoices/") ? 90000 : 20000,
  );
  const response = await fetch(base + path, {
    method: !change
      ? "GET"
      : path.endsWith("/extraction")
        ? "PATCH"
        : path.startsWith("/members/")
          ? "PUT"
          : "POST",
    headers: {
      Authorization: "Bearer " + token,
      ...(change
        ? { "Content-Type": "application/json", "Idempotency-Key": change.key }
        : {}),
    },
    body: change ? JSON.stringify(change.body) : undefined,
    cache: "no-store",
    redirect: "error",
    signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
  });
  if (!response.ok) {
    const result = await response.json();
    throw new Error(
      response.status === 422 && result.error?.code === "INVALID_REQUEST"
        ? "Check dates, codes, required fields and decimal places."
        : result.error?.message || "Could not save the record.",
    );
  }
  return response.json();
}
