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
  let availability = "online";
  const busyOnce = new Set();
  let stage = "queued";
  let finalizations = 0;
  let uploaded = false,
    queued = false,
    approved = false;
  let revision = {
    revision: 0,
    status: "awaiting_data",
    extraction: {
      pages: 1,
      line_count: 1,
      fields: {
        number: {
          value: "INV-49",
          raw: "INV-49",
          page: 0,
          source: "pdf",
          conf: 0.95,
          bbox: [0.7, 0.2, 0.9, 0.3],
        },
        po_number: {
          value: "PO-101",
          raw: "PO-101",
          page: 0,
          source: "pdf",
          conf: 0.95,
          bbox: [0.4, 0.3, 0.6, 0.4],
        },
      },
    },
  };
  let policy;
  const workspace = {
    id: org,
    name: "Atlas Demo",
    roles: ["admin", "manager", "accountant"],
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
  const context = page.context();
  await context.route("**/*", async (route) => {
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
    if (request.method() === "GET" && busyOnce.delete(path))
      return route.fulfill({
        status: 503,
        headers: { "Retry-After": "2" },
        json: {
          error: { code: "DATABASE_BUSY", message: "Busy", details: null },
        },
      });
    expect(request.headers().authorization).toBe("Bearer fixture");
    if (path.endsWith("/me/workspaces")) return json([workspace]);
    if (path === api) return json(workspace);
    if (path === api + "/invoices")
      return json([
        {
          id: "document",
          name: entry.name,
          updated: "2027-01-15",
          status: revision.revision ? revision.status : "verified",
        },
      ]);
    if (path === api + "/invoices/document/page")
      return route.fulfill({
        contentType: "image/png",
        body: Buffer.from(
          "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aOZcAAAAASUVORK5CYII=",
          "base64",
        ),
      });
    if (path === api + "/invoices/document") return json(revision);
    if (path === api + "/invoices/document/runs")
      return json(revision.revision ? [revision] : []);
    if (path === api + "/invoices/document/extraction") {
      expect(request.method()).toBe("PATCH");
      const { claim, expected_revision } = request.postDataJSON();
      expect(expected_revision).toBe(0);
      expect(claim).toMatchObject({
        number: "INV-49",
        vendor_code: "V-07",
        po_number: "PO-101",
        tax_basis: "excluded",
        confirmed: true,
      });
      revision = {
        ...revision,
        revision: 1,
        claim,
        status: "matched",
        actor: user.id,
        action: "correct",
        created_at: "2027-01-15",
        result: {
          route: "MANAGER_REVIEW",
          role: "manager",
          codes: ["PRICE_ABOVE_TOLERANCE"],
          evidence: {},
          lines: [],
        },
      };
      return json(revision);
    }
    if (path === api + "/invoices/document/reconcile") {
      expect(request.postDataJSON()).toMatchObject({
        expected_revision: 1,
        submit: true,
      });
      revision = {
        ...revision,
        revision: 2,
        action: "submit",
        status: "pending_approval",
      };
      return json(revision);
    }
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
    if (path === api + "/jobs/job/retry") {
      expect(request.method()).toBe("POST");
      expect(request.headers()["idempotency-key"]).toBeTruthy();
      expect(request.postDataJSON()).toEqual({ expected_attempt: 3 });
      stage = "queued";
      return json({});
    }
    if (path === api + "/processing/status") {
      if (availability === "error") return route.abort();
      return json({
        status: availability,
        jobs: queued
          ? [
              {
                document_id: entry.id,
                job_id: "job",
                status: stage,
                attempt_count:
                  stage === "failed" ? 3 : stage === "queued" ? 0 : 1,
                updated_at: "2027-01-15T13:00:00Z",
                reason_code: stage === "failed" ? "TRANSIENT" : null,
              },
            ]
          : [],
      });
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
      finalizations++;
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
  await expect(page.getByText("Worker online", { exact: true })).toBeVisible();
  for (const [status, label] of [
    ["busy", "Worker busy"],
    ["offline", "Worker offline"],
    ["unregistered", "No worker registered"],
    ["error", "Worker status unknown"],
    ["online", "Worker online"],
  ]) {
    availability = status;
    await page.getByRole("button", { name: "Check worker" }).click();
    await expect(page.getByText(label, { exact: true })).toBeVisible();
  }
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
  availability = "offline";
  await page.getByRole("button", { name: "Upload privately" }).click();
  await expect(page.getByText(entry.name)).toBeVisible();
  await expect(page.locator(".job-progress")).toContainText(
    "Worker offline · Queued",
  );
  const workspaceURL = page.url();
  await page.close();
  const demo = await context.newPage();
  await demo.goto("/demo/");
  await demo.getByRole("button", { name: /Budget shortfall/ }).click();
  await expect(demo.locator("section")).toContainText("₹4,000");
  await demo.close();
  page = await context.newPage();
  busyOnce.add(api + "/documents");
  busyOnce.add(api + "/processing/status");
  await page.goto(workspaceURL);
  await expect(
    page.getByText(/Recent files temporarily unavailable/),
  ).toBeVisible();
  await expect(page.getByText("Worker status unknown")).toBeVisible();
  await expect(page.getByText(entry.name)).toBeVisible({ timeout: 8000 });
  await expect(
    page.getByText(/Recent files temporarily unavailable/),
  ).toHaveCount(0);
  expect(finalizations).toBe(1);
  const progress = page.locator(".job-progress");
  await expect(progress).toContainText("Worker offline · Queued");
  stage = "retry_wait";
  await page.reload();
  await expect(progress).toContainText("automatic retry");
  await expect(page.getByText("Retry processing")).toHaveCount(0);
  stage = "failed";
  await page.reload();
  await page.getByRole("button", { name: /Retry processing/ }).click();
  await expect(progress).toContainText("Worker offline · Queued");
  await page.getByText("Open inbox").click();
  const review = page.getByRole("dialog", { name: "Invoice review" });
  const invoice = review.getByRole("button", { name: /example.pdf/ });
  await expect(invoice).toBeDisabled();
  await expect(invoice).toContainText("Worker offline · Queued");
  availability = "busy";
  stage = "extracting";
  await expect(invoice).toContainText("Extracting fields and previews", {
    timeout: 8000,
  });
  await expect(invoice).toBeDisabled();
  availability = "online";
  stage = "complete";
  await expect(invoice).toContainText("Ready for review", { timeout: 8000 });
  expect(finalizations).toBe(1);
  await invoice.click();
  await review.locator('[name="po_number"]').focus();
  await expect(review.locator("mark")).toBeVisible();
  for (const [key, value] of Object.entries({
    invoice_date: "2027-01-15",
    vendor_code: "V-07",
    currency: "INR",
    total: "52000",
    "lines.0.sku": "CHAIR-1",
    "lines.0.unit": "each",
    "lines.0.quantity": "10",
    "lines.0.unit_price": "5200",
    "lines.0.amount": "52000",
    "lines.0.description": "Office chair",
    charges: "0",
    discount: "0",
    rounding: "0",
    reason: "Verified fields",
  })) {
    await review.locator('[name="' + key + '"]').fill(value);
  }
  await review.getByLabel("GST basis").selectOption("excluded");
  await review.getByRole("checkbox").check();
  await review.getByText("Save fields and reconcile").click();
  await expect(review.getByText("PRICE ABOVE TOLERANCE")).toBeVisible();
  await review.getByLabel("Next step").selectOption("submit");
  await review
    .locator('form:has([name="action"]) [name="reason"]')
    .fill("Submit verified claim");
  await review.getByText("Confirm action").click();
  await expect(
    review.getByRole("heading", { name: /pending approval/ }),
  ).toBeVisible();
  await review.getByText("Close", { exact: true }).click();
  const pending = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download audit CSV" }).click();
  expect((await pending).suggestedFilename()).toBe("ledgerflow-audit.csv");
});
