import assert from "node:assert/strict";
import test from "node:test";

import { availableQty, previewDecision } from "./stock.ts";

// Same numbers as backend/app/tests/test_stock_reconciliation.py (pool of 5).
const base = { imported: 5, accepted: 5, allocated: 0, reflected: 0, adjustments: 0 };

test("sheet not updated after allocations: they stay reserved", () => {
  assert.equal(availableQty({ ...base, allocated: 4 }), 1);
});

test("sheet lowered after allocating 2: counted twice until confirmed, then released by decision", () => {
  const p = { ...base, imported: 3, allocated: 2 };
  assert.equal(availableQty(p), 1);
  const d = previewDecision(p, 2);
  assert.equal(d.expectedSheet, 3);
  assert.equal(d.unexplained, 0);
  assert.equal(d.needsAcknowledgement, false);
  assert.equal(d.availableAfter, 3);
});

test("sheet lowered before allocating: drop is unexplained and must be acknowledged", () => {
  const p = { ...base, imported: 3, allocated: 1 };
  assert.equal(availableQty(p), 2);
  const d = previewDecision(p, 0);
  assert.equal(d.unexplained, -2);
  assert.equal(d.needsAcknowledgement, true);
  assert.equal(d.availableAfter, 2);
});

test("a higher sheet quantity is held until confirmed", () => {
  const p = { ...base, imported: 8, allocated: 1 };
  assert.equal(availableQty(p), 4);
  assert.equal(previewDecision(p, 0).availableAfter, 7);
});

test("adjustments are separate and available never goes negative", () => {
  assert.equal(availableQty({ ...base, adjustments: 2 }), 7);
  assert.equal(availableQty({ ...base, adjustments: -10 }), 0);
});
