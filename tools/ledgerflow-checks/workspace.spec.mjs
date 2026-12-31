import { test, expect } from "@playwright/test";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";

test("Policy editing, CSV import, upload, approval and restricted audit download with simulated services", async ({
  page,
  baseURL,
}) => {
  const org = "11111111-1111-1111-1111-111111111111";
  const api = "/api/v2/orgs/" + org;
  const host = "https://aaaaaaaaaaaaaaaaaaaa.supabase.co";
  const user = {
    id: "22222222-2222-2222-2222-222222222222",
    email: "reviewer@example.invalid",
    role: "authenticated",
    app_metadata: {},
    user_metadata: {},
  };
  const sample = readFileSync(
    new URL("../../data/samples/ledgerflow/atlas-INV-49.pdf", import.meta.url),
  );
  let uploaded = false,
    queued = false,
    approved = false;
  let policy;
  const workspace = {
    id: org,
    name: "Atlas Demo",
    roles: ["admin", "manager"],
    permissions: [
      "policies.read",
      "policies.draft",
      "policies.publish",
      "orders.approve",
      "orders.submit",
      "documents.upload",
      "documents.read",
      "members.audit",
    ],
  };
  const entry = {
    id: "document",
    name: "example.pdf",
    size: sample.length,
    state: "queued",
  };
  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    const json = (data) => route.fulfill({ json: data });
    if (url.origin === host) {
      if (path.startsWith("/auth/v1/token"))
        return json({
          access_token: "fixture",
          refresh_token: "fixture",
          token_type: "bearer",
          expires_in: 3600,
          user,
        });
      if (path.startsWith("/storage/")) {
        expect(request.method()).toBe("PUT");
        expect(request.headers().authorization).toBeUndefined();
        expect(request.postDataBuffer().equals(sample)).toBeTruthy();
        uploaded = true;
        return json({});
      }
      return route.abort();
    }
    if (url.origin !== baseURL) return route.abort();
    if (!path.startsWith("/api/")) return route.continue();
    expect(request.headers().authorization).toBe("Bearer fixture");
    if (path.endsWith("/me/workspaces")) return json([workspace]);
    if (path === api) return json(workspace);
    if (path === api + "/policies") {
      if (request.method() === "GET") return json(policy ? [policy] : []);
      const { rule } = request.postDataJSON();
      expect(rule).toMatchObject({
        threshold: "2.00",
        operator: ">",
        metric: "price_increase_pct",
        priority: 10,
        department: null,
        category: null,
        date_basis: "confirmed_invoice_date",
      });
      policy = {
        id: "version",
        actor: user.id,
        version: 1,
        status: "draft",
        rule,
        history: [],
        source_hash: "example",
        valid_until: null,
      };
      return json(policy);
    }
    if (
      path === api + "/policies/version/review" ||
      path === api + "/policies/version/publish"
    ) {
      policy.status = path.endsWith("/review") ? "reviewed" : "published";
      return json(policy);
    }
    if (path === api + "/policies/resolve") return json(policy);
    if (path === api + "/procurement")
      return json({
        vendors: [],
        receipts: [],
        allocations: [],
        orders: [
          {
            id: "po",
            actor: "buyer",
            number: "PO-101",
            revision: 1,
            status: approved ? "approved" : "submitted",
            lines: [],
          },
        ],
      });
    if (path.startsWith(api + "/imports/")) {
      const { mapping, source } = request.postDataJSON();
      expect(source).toContain("Supplier");
      if (mapping) expect(mapping).toEqual({ code: "ID", name: "Supplier" });
      return json({
        fields: ["code", "name"],
        headers: ["Supplier", "ID"],
        rows: mapping ? [{ code: "V-07", name: "Office Supplies" }] : [],
        errors: [],
        count: 1,
        batch_id: mapping ? "batch" : null,
        imported: path.endsWith("/batch/commit"),
      });
    }
    if (path === api + "/purchase-orders/po/approve") {
      expect(request.postDataJSON()).toEqual({ expected_revision: 1 });
      approved = true;
      return json({ status: "approved" });
    }
    if (path === api + "/documents" && request.method() === "POST") {
      expect(request.postDataJSON().digest).toBe(
        createHash("sha256").update(sample).digest("hex"),
      );
      return json({
        ...entry,
        state: "pending",
        upload_url:
          host +
          "/storage/v1/object/upload/sign/ledgerflow-documents/org/doc?token=demo",
      });
    }
    if (path === api + "/documents") return json(queued ? [entry] : []);
    if (path === api + "/documents/document/finalize") {
      expect(uploaded).toBeTruthy();
      queued = true;
      return json(entry);
    }
    if (path === api + "/audit.csv")
      return route.fulfill({
        contentType: "text/csv",
        body: "action\ndocument.verified",
      });
    return route.abort();
  });
  await page.goto("/login");
  await expect(page.locator("footer")).toHaveText(
    "InvoiceGuard flags anomalies for human review. It does not determine fraud.",
  );
  await page.locator("[name=email]").fill(user.email);
  await page.locator("[name=password]").fill("fixture-password");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByText("Atlas Demo").click();
  await page.getByText("Open policies").click();
  const dialog = page.getByRole("dialog");
  await dialog.getByText("New draft").click();
  for (const [label, value] of Object.entries({
    "Rule title": "Price review",
    Threshold: "2.00",
    "Effective from": "2027-01-01",
    "Source document": "Atlas procurement",
    Section: "4.2",
    "Source excerpt": "Review above 2%.",
    Reason: "First version",
  })) {
    await dialog.getByLabel(label, { exact: true }).fill(value);
  }
  await dialog.getByText("Save draft").click();
  await expect(dialog.getByText("Withdraw draft")).toBeVisible();
  await expect(dialog.getByText("Mark reviewed")).toHaveCount(0);
  // Simulate a different author's draft in the finance head's queue.
  policy.actor = "other";
  await dialog.getByText("Refresh policies").click();
  for (const action of ["Mark reviewed", "Publish rule"]) {
    const submit = dialog.getByRole("button", { name: action, exact: true });
    await expect(submit).toBeEnabled();
    await dialog.getByRole("checkbox").check();
    await dialog.getByLabel("Reason").fill("Clause checked");
    await submit.click();
  }
  await expect(dialog.getByText("Create next version")).toBeVisible();
  await dialog.getByText("Find the applicable rule").click();
  await dialog.getByLabel("Confirmed invoice date").fill("2027-01-15");
  await dialog.getByText("Check applicable rule").click();
  await expect(
    dialog.getByText("Price review \u00b7 v1", { exact: true }),
  ).toBeVisible();
  await dialog.getByText("Create next version").click();
  await expect(dialog.getByLabel("Threshold")).toHaveValue("2.00");
  await expect(dialog.getByLabel("Measure")).toBeDisabled();
  await expect(dialog.getByLabel("Effective from")).toHaveValue("");
  const desktop = page.viewportSize();
  await page.setViewportSize({ width: 375, height: 812 });
  await expect
    .poll(() => dialog.evaluate((el) => el.scrollWidth - el.clientWidth))
    .toBe(0);
  await page.setViewportSize(desktop);
  await dialog.getByText("Cancel").click();
  await dialog.getByText("Close", { exact: true }).click();
  await page.getByRole("button", { name: /Approve PO-101/ }).click();
  await expect(page.getByText("approved", { exact: true })).toBeVisible();
  await page.getByText("Import CSV", { exact: true }).click();
  await page.getByLabel("CSV file").setInputFiles({
    name: "vendors.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("Supplier,ID\nOffice Supplies,V-07"),
  });
  await page.locator(".csv-map select").nth(0).selectOption("ID");
  await page.locator(".csv-map select").nth(1).selectOption("Supplier");
  await page.getByText("Preview rows").click();
  await expect(page.locator(".csv-table")).toContainText("Office Supplies");
  await page.getByText("Confirm import").click();
  await expect(page.getByText(/Imported · 1 vendor/)).toBeVisible();
  await page.locator("input[type=file]:not(.csv-import input)").setInputFiles({
    name: entry.name,
    mimeType: "application/pdf",
    buffer: sample,
  });
  await page.getByRole("button", { name: "Upload privately" }).click();
  await expect(page.getByText(entry.name)).toBeVisible();
  const pending = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download audit CSV" }).click();
  expect((await pending).suggestedFilename()).toBe("ledgerflow-audit.csv");
});
