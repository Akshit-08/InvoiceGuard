import { afterEach, expect, it, vi } from "vitest";
import { api, orderBody } from "./procurementApi";
afterEach(() => vi.unstubAllGlobals());
it("preserves decimal strings and keeps lines separate", () => {
  const data = new FormData();
  data.set("revision", "1");
  data.set("unit_price0", "123456789012.9999");
  data.set("quantity1", "0.000001");
  const body = orderBody(data, 2);
  expect(body.expected_revision).toBe(1);
  expect(body.lines[0].unit_price).toBe("123456789012.9999");
  expect(body.lines[1].quantity).toBe("0.000001");
  expect(body).not.toHaveProperty("status");
});
it("binds writes to the session and replay key", async () => {
  const send = vi.fn().mockResolvedValue(Response.json({ id: "abc" }));
  vi.stubGlobal("fetch", send);
  await api("/org", "demo", "/vendors", { body: { code: "V" }, key: "key" });
  expect(send).toHaveBeenCalledWith(
    "/org/vendors",
    expect.objectContaining({
      method: "POST",
      headers: expect.objectContaining({
        "Idempotency-Key": "key",
        Authorization: "Bearer demo",
      }),
    }),
  );
});
it("shows stale approval errors", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValue(
        Response.json(
          { error: { message: "Stale revision" } },
          { status: 409 },
        ),
      ),
  );
  await expect(
    api("/org", "demo", "/purchase-orders/1/approve", {
      body: { expected_revision: 1 },
      key: "key",
    }),
  ).rejects.toThrow("Stale revision");
});
