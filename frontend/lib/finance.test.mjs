import assert from "node:assert/strict";
import test from "node:test";

import {
  allocationState,
  balanceLabel,
  formatPkr,
  isMoneyValid,
  shortageFor,
  toCents,
  vendorKind,
} from "./finance.ts";

test("MTF personal stock is always distinct from external vendors", () => {
  assert.equal(vendorKind("MTF", true), "mtf");
  assert.equal(vendorKind("EVO", false), "evo");
  assert.equal(vendorKind("SARLZ", false), "sarlz");
  assert.equal(vendorKind("ALI_TRADERS", false), "other");
  assert.equal(vendorKind("EVO", true), "mtf"); // personal flag always wins
});

test("money is handled in integer cents, never floats", () => {
  assert.equal(toCents("0.1") + toCents("0.2"), 30);
  assert.equal(toCents("-250.50"), -25050);
  assert.equal(formatPkr("1234567.5"), "Rs 1,234,567.50");
  assert.equal(formatPkr("-5"), "-Rs 5.00");
  assert.equal(formatPkr(null), "Rs 0.00");
});

test("allocation state covers partial and over-allocation", () => {
  assert.equal(allocationState(0, 3), "unallocated");
  assert.equal(allocationState(2, 3), "partial");
  assert.equal(allocationState(3, 3), "allocated");
  assert.equal(allocationState(4, 3), "over_allocated");
});

test("shortage never goes negative", () => {
  assert.equal(shortageFor(5, 2), 3);
  assert.equal(shortageFor(2, 9), 0);
  assert.equal(shortageFor(2, -4), 2);
});

test("balance wording distinguishes owed, advance and settled", () => {
  assert.equal(balanceLabel("200.00").tone, "owe");
  assert.equal(balanceLabel("-10.00").tone, "advance");
  assert.equal(balanceLabel("0.00").text, "Settled");
});

test("amount validation rejects zero, negatives and >2 decimals", () => {
  for (const bad of ["", "0", "0.00", "-5", "1.234", "abc", "1e5"]) assert.equal(isMoneyValid(bad), false, bad);
  for (const good of ["1", "99.5", "1000.00"]) assert.equal(isMoneyValid(good), true, good);
});
