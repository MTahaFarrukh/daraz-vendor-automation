import assert from "node:assert/strict";
import { test } from "node:test";

import {
  canSelectCandidate,
  getCandidateEligibilityIssues,
  getSourceRecommendationReason,
  sourceDecisionCount,
} from "./matching-review.ts";

const review = {
  requested_quantity: 3,
  color_extraction_status: "present",
  variation_key: "Color Family=black",
};

function candidate(overrides = {}) {
  return {
    inventory_item_id: "inventory-id",
    source_id: "source-id",
    source_key: "evo_mtf",
    source_name: "EVO & MTF",
    name: "USB-C Charger",
    variation_text_raw: null,
    color_values_raw: ["Black"],
    color_values_normalized: ["black"],
    identity_status: "normal",
    duplicate_inventory_identity: false,
    owner_code: "vendor",
    owner_name: "Vendor",
    purchase_rate: "250.00",
    available_stock: 4,
    stock_sufficient: true,
    payable_eligible: true,
    prior_source_decisions: 2,
    confidence: 0.9,
    confidence_breakdown: {
      color_exact_match: true,
      variation_compatible: true,
      source_recommended: true,
    },
    ...overrides,
  };
}

test("candidate eligibility requires requested stock and a positive vendor price", () => {
  const unavailable = candidate({
    available_stock: 2,
    stock_sufficient: false,
    purchase_rate: null,
    payable_eligible: false,
  });

  assert.deepEqual(getCandidateEligibilityIssues(review, unavailable), [
    "Vendor Price is missing or not positive",
    "Insufficient stock (2/3 requested)",
  ]);
  assert.equal(canSelectCandidate(review, unavailable, "exact", ""), false);
});

test("SARLZ fallback explains EVO's insufficient stock", () => {
  const evo = candidate({
    available_stock: 1,
    stock_sufficient: false,
    confidence_breakdown: {
      color_exact_match: true,
      variation_compatible: true,
    },
  });
  const sarlz = candidate({
    inventory_item_id: "sarlz-item",
    source_id: "sarlz-source",
    source_key: "sarlz",
    source_name: "SARLZ",
    confidence_breakdown: {
      color_exact_match: true,
      variation_compatible: true,
      source_recommended: true,
    },
  });

  assert.match(
    getSourceRecommendationReason(review, "sarlz", [sarlz], [evo, sarlz]),
    /insufficient stock for the requested quantity/,
  );
});

test("EVO is marked recommended only when the candidate remains eligible", () => {
  const evo = candidate({
    confidence_breakdown: {
      color_exact_match: true,
      variation_compatible: true,
      source_recommended: true,
    },
  });
  const insufficient = candidate({
    available_stock: 1,
    stock_sufficient: false,
    confidence_breakdown: {
      color_exact_match: true,
      variation_compatible: true,
      source_recommended: true,
    },
  });

  assert.match(
    getSourceRecommendationReason(review, "evo_mtf", [evo], [evo]),
    /^EVO is recommended:/,
  );
  assert.doesNotMatch(
    getSourceRecommendationReason(
      review,
      "evo_mtf",
      [insufficient],
      [insufficient],
    ),
    /^EVO is recommended:/,
  );
});

test("learning counts are informational and do not recommend a source alone", () => {
  const learned = candidate({
    prior_source_decisions: 8,
    confidence_breakdown: {
      color_exact_match: true,
      variation_compatible: true,
    },
  });

  assert.equal(sourceDecisionCount([learned]), 8);
  assert.doesNotMatch(
    getSourceRecommendationReason(review, "evo_mtf", [learned], [learned]),
    /EVO is recommended/,
  );
});
