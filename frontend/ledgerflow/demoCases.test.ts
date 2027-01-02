import { expect, it } from "vitest";
import { examples } from "./demoCases";
import records from "../../data/samples/ledgerflow/records.json";
import expected from "../../data/samples/ledgerflow/expected.csv?raw";

it("keeps the clean example at the agreed rate with full receipt and sufficient funds", () => {
  const clean = examples[0];
  expect(clean.accepted).toBe(records.order.quantity);
  expect(clean.price).toBe(Number(records.order.unit_price));
  expect(clean.available).toBeGreaterThanOrEqual(Number(records.order.total));
  expect(clean.findings).toEqual([]);
  expect(clean.route).toBe("Human review");
});

it.each([
  [1, "partial", "birch", "QUANTITY_EXCESS"],
  [2, "full", "atlas", "PRICE_ABOVE_TOLERANCE"],
  [3, "limited", "atlas", "BUDGET_SHORTFALL"],
] as const)(
  "matches the LF-002 outcome for example %i",
  (index, scenario, org, code) => {
    const item = examples[index];
    const buyer = records.organizations[org];
    expect(item.buyer).toBe(buyer.name);
    expect(item.tolerance).toBe(Number(buyer.policy.price_increase_pct_gt));
    const total = item.price * records.invoice.quantity;
    const row = [
      scenario,
      org,
      item.accepted,
      records.invoice.quantity - item.accepted,
      item.available.toFixed(2),
      total.toFixed(2),
      Math.max(0, total - item.available).toFixed(2),
      item.route.toUpperCase().replace(" ", "_"),
      code,
    ];
    expect(expected.split(/\r?\n/)).toContain(row.join(","));
    expect(item.findings).toEqual([code.split("_")[0].toLowerCase()]);
  },
);
