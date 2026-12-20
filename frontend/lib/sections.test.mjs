import assert from "node:assert/strict";
import test from "node:test";

import { SECTIONS, locate } from "./sections.ts";

test("the sidebar has exactly the six requested areas, in order", () => {
  assert.deepEqual(
    SECTIONS.map((s) => s.label),
    ["Dashboard", "Orders", "Vendor Hisaab", "WhatsApp", "Inventory / Stock", "Settings"],
  );
});

test("every screen that existed before is still reachable from a tab", () => {
  const routes = [
    "/", "/orders", "/orders/abc", "/matching/review", "/matching/mappings", "/sourcing", "/sourcing/abc",
    "/vendors", "/vendors/abc", "/payments", "/ledger", "/whatsapp", "/inventory",
    "/inventory/reconciliation", "/settings", "/integrations/daraz", "/integrations/sheets",
  ];
  for (const route of routes) assert.ok(locate(route), `no tab owns ${route}`);
});

test("the most specific tab wins (reconciliation is not also 'Inventory')", () => {
  assert.equal(locate("/inventory/reconciliation")?.tab, "/inventory/reconciliation");
  assert.equal(locate("/inventory")?.tab, "/inventory");
  assert.equal(locate("/orders/some-id")?.section.key, "orders");
  assert.equal(locate("/vendors/some-id")?.section.key, "hisaab");
});

test("related screens sit under the area the admin expects", () => {
  assert.equal(locate("/matching/review")?.section.key, "orders");
  assert.equal(locate("/sourcing/x")?.section.key, "orders");
  assert.equal(locate("/payments")?.section.key, "hisaab");
  assert.equal(locate("/ledger")?.section.key, "hisaab");
  assert.equal(locate("/matching/mappings")?.section.key, "stock");
  assert.equal(locate("/integrations/daraz")?.section.key, "settings");
});
