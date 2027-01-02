import { test, expect } from "@playwright/test";

test("demo works independently and never reads workspace storage", async ({
  page,
  baseURL,
}) => {
  const forbidden = [];
  await page.addInitScript(() => {
    if (!location.pathname.startsWith("/demo/")) return;
    localStorage.setItem("sb-example-auth-token", "private-session");
    window.storageReads = [];
    for (const property of ["localStorage", "sessionStorage"]) {
      const storage = window[property];
      Object.defineProperty(window, property, {
        get() {
          window.storageReads.push(property);
          return storage;
        },
      });
    }
  });
  await page.route("**/*", (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (
      url.origin !== baseURL ||
      request.method() !== "GET" ||
      /^\/(api|internal)\//.test(url.pathname) ||
      url.pathname.includes("supabase")
    ) {
      forbidden.push(url.pathname);
      return route.abort();
    }
    return route.continue();
  });
  await page.goto("/demo/");
  await expect(page.getByText(/Read-only demo/)).toBeVisible();
  await expect(page.locator("footer")).toContainText(
    "InvoiceGuard flags anomalies for human review. It does not determine fraud.",
  );
  await expect(
    page.locator("input,form,textarea,select,[contenteditable]"),
  ).toHaveCount(0);
  await expect(page.locator("section")).toContainText("Human review");
  await page.context().setOffline(true);
  for (const [name, route, amount] of [
    ["Quantity gap", "Hold", "₹12,000"],
    ["Price increase", "Manager review", "₹2,000"],
    ["Budget shortfall", "Hold", "₹4,000"],
  ]) {
    await page.getByRole("button", { name: new RegExp(name) }).click();
    await expect(page.locator("section")).toContainText(route);
    await expect(page.locator("section")).toContainText(amount);
  }
  await page.setViewportSize({ width: 360, height: 800 });
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(360);
  await page.getByRole("button", { name: "Reset demo" }).click();
  await expect(page.locator("section")).toContainText("Human review");
  expect(await page.evaluate(() => window.storageReads)).toEqual([]);
  expect(forbidden).toEqual([]);
});

test("login links to the independent demo", async ({ page }) => {
  await page.goto("/login");
  await page.getByRole("link", { name: "Explore demo" }).click();
  await expect(page).toHaveURL(/\/demo\/$/);
  await expect(
    page.getByRole("button", { name: /Clean match/ }),
  ).toHaveAttribute("aria-pressed", "true");
});
