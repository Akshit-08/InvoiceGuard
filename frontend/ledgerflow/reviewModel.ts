import type { components } from "./contracts";
type S = components["schemas"];
export type Claim = S["Claim"];
export type EvidenceField = {
  value: string;
  raw: string;
  bbox: number[];
  page: number;
  conf: number;
  source: string;
};
export type Invoice = {
  id: string;
  name: string;
  status: string;
  updated: string;
  expires_at?: string;
};
type Rule = S["Rule"] & { id: string; version: number };
type OrderLine = {
  id: string;
  position: number;
  description: string;
  sku: string;
  quantity: string;
  unit_price: string;
  unit: string;
  accepted: string | null;
  allocated: string;
  receipts: { number: string; quantity: string; kind: string; date: string }[];
};
export type Comparison = {
  route: string;
  codes: string[];
  role: string | null;
  expected_total?: string;
  uncovered?: string;
  covered?: string;
  shortfall?: string;
  evidence: {
    order?: string;
    revision?: number;
    vendor_name?: string;
    vendor?: string;
    lines?: OrderLine[];
    price?: Rule;
    amount?: Rule;
    free?: string;
    allocation?: string;
    sources?: { id: string; reference: string; kind: string; amount: string }[];
    reserved?: string;
    posted?: string;
    pending?: string;
    scope?: { department: string; category: string; period: string };
  };
  lines: {
    candidates: string[];
    line_id?: string;
    remaining?: string;
    excess?: string;
    increase_pct?: string;
    gap?: string;
    price_gap?: string;
    quantity_gap?: string;
  }[];
};
export type Revision = {
  revision: number;
  status: string;
  extraction: {
    fields: Record<string, EvidenceField>;
    pages: number;
    line_count: number;
  };
  claim?: Claim;
  result?: Comparison;
  actor?: string;
  reason?: string;
  action?: string;
  created_at?: string;
  expires_at?: string;
  notice: string;
};
export function toClaim(data: FormData, indices: number[]): Claim {
  const get = (k: string) => String(data.get(k) ?? "").trim();
  const tax = get("tax_basis") as Claim["tax_basis"];
  return {
    number: get("number"),
    po_number: get("po_number") || null,
    invoice_date: get("invoice_date"),
    currency: get("currency"),
    vendor_code: get("vendor_code"),
    total: get("total"),
    charges: get("charges"),
    discount: get("discount"),
    rounding: get("rounding"),
    tax_basis: tax,
    confirmed: data.has("confirmed"),
    cgst: get("cgst") || null,
    sgst: get("sgst") || null,
    igst: get("igst") || null,
    lines: indices.map((i) => {
      const line = (k: string) => get("lines." + i + "." + k);
      return {
        description: line("description"),
        sku: line("sku") || null,
        unit: line("unit"),
        quantity: line("quantity"),
        unit_price: line("unit_price"),
        amount: line("amount"),
        position: line("position") ? Number(line("position")) : null,
        selected: line("selected") || null,
      };
    }),
  };
}
export const help: Record<string, string> = {
  EXTRACTION_UNVERIFIED: "Verify the fields against the original document.",
  PO_MISSING: "Check the PO number or ask the buyer for the order.",
  PO_UNAPPROVED: "A different manager must approve the order.",
  VENDOR_MISMATCH: "Check the supplier against the approved order.",
  CURRENCY_MISMATCH: "Only INR orders are supported. Request clarification.",
  INVOICE_DUPLICATE:
    "This vendor and invoice number are already reserved or posted.",
  POLICY_UNRESOLVED: "Ask finance for an applicable published price rule.",
  LINE_AMBIGUOUS: "Select the correct order line and explain why.",
  LINE_UNMATCHED:
    "Verify the SKU and line number. A conflicting SKU blocks linking.",
  UNIT_UNRESOLVED:
    "The units differ. Confirm comparable units before proceeding.",
  RECEIPT_MISSING: "Ask receiving to record the delivery.",
  ZERO_ORDER_RATE: "Ask the buyer to clarify the zero unit rate.",
  QUANTITY_EXCESS:
    "Request evidence of the outstanding delivery or a corrected bill.",
  NEGATIVE_AVAILABILITY: "Investigate returns against committed quantities.",
  PRICE_ABOVE_TOLERANCE:
    "The price increase triggers the published escalation rule.",
  AMOUNT_THRESHOLD: "The invoice amount triggers additional review.",
  BUDGET_MISSING: "Ask finance for a matching monthly allocation.",
  BUDGET_SHORTFALL: "Ask finance to resolve the funding gap.",
  TAX_UNRESOLVED:
    "Check whether tax is excluded or provide all three GST components.",
  TAX_COMPONENT_CONFLICT: "Check the tax basis and GST components.",
  TOTAL_MISMATCH: "Check the invoice arithmetic, charges and tax.",
  LINE_TOTAL_MISMATCH: "A line amount differs from quantity times price.",
};
