import { expect, test } from "@playwright/test";

test("admin filters the order queue by fulfilment and SKU", async ({ page }) => {
  const requests: string[] = [];
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/auth/me")) {
      return route.fulfill({ json: { username: "qa-admin", role: "admin" } });
    }
    if (url.pathname.endsWith("/fulfilment-counts")) {
      return route.fulfill({ json: { counts: { to_send: 1, attention: 0 } } });
    }
    if (url.pathname.endsWith("/orders")) {
      requests.push(url.search);
      const items = url.searchParams.has("search") ? [] : [{
        id: "qa-order", platform_order_id: "QA-5001", platform_created_at: null,
        first_item_title: "Hybrid Lamp", color_values_raw: ["White"], total_qty: 1,
        items_count: 1, fulfilment: "to_send", fulfilment_label: "Ready to send",
        fulfilment_vendors: [{ code: "EVO", is_personal: false }],
        total_amount: "500", currency: "PKR",
      }];
      return route.fulfill({ json: { items, total: items.length } });
    }
    return route.fulfill({ status: 404, json: {} });
  });
  await page.goto("/orders?fulfilment=to_send");
  await expect(page.getByRole("tab", { name: /Ready to send/ })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("link", { name: "QA-5001" })).toBeVisible();
  await page.getByRole("tab", { name: /Needs attention/ }).click();
  await page.getByRole("textbox", { name: "Search orders" }).fill("missing-sku");
  await expect.poll(() => {
    const query = new URLSearchParams(requests.at(-1));
    return [query.get("fulfilment"), query.get("search")];
  }).toEqual(["attention", "missing-sku"]);
  await expect(page.getByRole("link", { name: "QA-5001" })).toHaveCount(0);
});

test("rejected sign-in keeps the form available", async ({ page }) => {
  await page.route("**/api/v1/**", route => route.fulfill({
    status: 401, json: { error: { message: "Invalid credentials" } },
  }));
  await page.goto("/login");
  await page.getByLabel("Username").fill("qa-admin");
  await page.getByLabel("Password").fill("fixture-only");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("Invalid credentials")).toBeVisible();
  await expect(page.getByRole("button", { name: "Sign in" })).toBeEnabled();
});
