import type { MatchingCandidate, MatchingReview } from "@/lib/types";

type ColorMatchMode =
  | "exact"
  | "inventory_color_not_listed"
  | "manual_override";

function isColorCompatible(candidate: MatchingCandidate): boolean {
  return candidate.confidence_breakdown.color_exact_match === true;
}

export function getCandidateEligibilityIssues(
  review: MatchingReview,
  candidate: MatchingCandidate,
): string[] {
  const issues: string[] = [];

  if (
    candidate.duplicate_inventory_identity ||
    candidate.identity_status !== "normal"
  ) {
    issues.push("Inventory identity requires review");
  }
  const price = candidate.purchase_rate;
  if (price === null || !Number.isFinite(Number(price)) || Number(price) <= 0) {
    issues.push("Vendor Price is missing or not positive");
  } else if (!candidate.payable_eligible) {
    issues.push("Not payable-eligible");
  }
  if (!candidate.stock_sufficient) {
    issues.push(
      `Insufficient stock (${candidate.available_stock}/${review.requested_quantity} requested)`,
    );
  }
  if (!isColorCompatible(candidate)) {
    issues.push("Color Family does not match exactly");
  }
  if (candidate.confidence_breakdown.variation_compatible === false) {
    issues.push("Variation attributes conflict");
  }

  return issues;
}

export function canSelectCandidate(
  review: MatchingReview,
  candidate: MatchingCandidate,
  colorMatchMode: ColorMatchMode,
  reason: string,
): boolean {
  const issues = getCandidateEligibilityIssues(review, candidate);
  const colorMismatch = !isColorCompatible(candidate);
  const manualOnly =
    review.color_extraction_status !== "present" ||
    Boolean(review.variation_key?.includes("__ambiguous__"));
  const mayOverrideColor =
    (colorMatchMode === "manual_override" && Boolean(reason.trim()) &&
      candidate.color_values_normalized.length === 0) ||
    (colorMatchMode === "inventory_color_not_listed" &&
      candidate.color_values_normalized.length === 0) ||
    manualOnly;
  const blockedIssues = issues.filter((issue) => {
    if (issue === "Color Family does not match exactly" && mayOverrideColor) {
      return false;
    }
    if (issue === "Variation attributes conflict" && manualOnly) {
      return false;
    }
    return true;
  });
  return blockedIssues.length === 0 && (!colorMismatch || mayOverrideColor);
}

export function getSourceRecommendationReason(
  review: MatchingReview,
  sourceKey: string,
  sourceCandidates: MatchingCandidate[],
  allCandidates: MatchingCandidate[],
): string {
  const recommended = sourceCandidates.find(
    (candidate) =>
      candidate.confidence_breakdown.source_recommended === true &&
      getCandidateEligibilityIssues(review, candidate).length === 0,
  );
  if (recommended && sourceKey === "evo_mtf") {
    return "EVO is recommended: this candidate passes identity, variation, Color Family, stock, and payable checks.";
  }

  if (sourceKey === "sarlz") {
    const evoCandidates = allCandidates.filter(
      (candidate) => candidate.source_key === "evo_mtf",
    );
    const evoRecommended = evoCandidates.some(
      (candidate) =>
        candidate.confidence_breakdown.source_recommended === true &&
        getCandidateEligibilityIssues(review, candidate).length === 0,
    );
    if (evoRecommended) {
      return "EVO is eligible and recommended; SARLZ is displayed as an alternative.";
    }
    if (evoCandidates.length === 0) {
      return recommended
        ? "SARLZ is eligible; no sufficiently confident EVO candidate was found."
        : "No sufficiently confident EVO candidate was found; review SARLZ candidates manually.";
    }
    const issues = [
      ...new Set(
        evoCandidates.flatMap((candidate) =>
        getCandidateEligibilityIssues(review, candidate).filter(
          (issue) => !issue.startsWith("Insufficient stock ("),
        ),
        ),
      ),
    ];
    const stockShort = evoCandidates.some(
      (candidate) => !candidate.stock_sufficient,
    );
    if (stockShort) {
      issues.push("insufficient stock for the requested quantity");
    }
    if (issues.length > 0) {
      return recommended
        ? `SARLZ fallback: EVO is not eligible (${issues.join("; ")}).`
        : `EVO is not eligible (${issues.join("; ")}); SARLZ also needs review.`;
    }
    return recommended
      ? "SARLZ is an eligible fallback; EVO did not pass the source recommendation checks."
      : "SARLZ is an eligible alternative; EVO was not recommended.";
  }

  if (recommended) {
    return "This source has an eligible candidate, but it is not the preferred source.";
  }

  return sourceKey === "evo_mtf"
    ? "EVO is preferred when an eligible candidate is available."
    : "No eligible recommendation is available for this source.";
}

export function sourceDecisionCount(
  candidates: MatchingCandidate[],
): number {
  return candidates.reduce(
    (count, candidate) =>
      Math.max(count, candidate.prior_source_decisions),
    0,
  );
}
