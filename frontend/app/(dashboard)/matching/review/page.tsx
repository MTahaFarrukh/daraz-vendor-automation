"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { StatusBadge } from "@/components/status-badge";
import { ApiError, apiFetch, formatDateTime, humanize } from "@/lib/api";
import {
  canSelectCandidate,
  getCandidateEligibilityIssues,
  getSourceRecommendationReason,
  sourceDecisionCount,
} from "@/lib/matching-review";
import type {
  EvaluateMatchingResult,
  InventoryItem,
  InventorySource,
  MatchingReview,
  MatchingReviewList,
} from "@/lib/types";

type InventoryListResponse = {
  items: InventoryItem[];
  total: number;
};

export default function MatchingReviewPage() {
  const [reviews, setReviews] = useState<MatchingReview[]>([]);
  const [total, setTotal] = useState(0);
  const [inventoryItems, setInventoryItems] = useState<InventoryItem[]>([]);
  const [inventorySources, setInventorySources] = useState<InventorySource[]>([]);
  const [statusFilter, setStatusFilter] = useState("open");
  const [loading, setLoading] = useState(true);
  const [evaluating, setEvaluating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [banner, setBanner] = useState<string | null>(null);

  const [selectedReviewId, setSelectedReviewId] = useState<string | null>(null);
  const [selectedInventoryId, setSelectedInventoryId] = useState("");
  const [selectedSourceId, setSelectedSourceId] = useState("");
  const [inventorySearch, setInventorySearch] = useState("");
  const [colorMatchMode, setColorMatchMode] = useState<
    "exact" | "inventory_color_not_listed" | "manual_override"
  >("exact");
  const [reason, setReason] = useState("");
  const [notes, setNotes] = useState("");
  const [keywordsText, setKeywordsText] = useState("");
  const [saveAlias, setSaveAlias] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = statusFilter ? `?status=${encodeURIComponent(statusFilter)}` : "";
      const [reviewRes, invRes, sourceRes] = await Promise.all([
        apiFetch<MatchingReviewList>(`/matching/reviews${qs}`),
        apiFetch<InventoryListResponse>("/inventory/items?limit=200"),
        apiFetch<InventorySource[]>("/inventory/sources"),
      ]);
      setReviews(reviewRes.items);
      setTotal(reviewRes.total);
      setInventoryItems(invRes.items);
      setInventorySources(sourceRes.filter((source) => source.active));
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? caught.message
          : "Failed to load matching review queue.",
      );
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const activeReview =
    reviews.find((r) => r.id === selectedReviewId) ?? reviews[0] ?? null;

  useEffect(() => {
    if (!activeReview) {
      setSelectedInventoryId("");
      setSelectedSourceId("");
      return;
    }
    const recommended = activeReview.candidates.find(
      (candidate) =>
        candidate.confidence_breakdown.source_recommended === true &&
        canSelectCandidate(activeReview, candidate, "exact", ""),
    );
    setSelectedSourceId(recommended?.source_id ?? "");
    setSelectedInventoryId(recommended?.inventory_item_id ?? "");
    setColorMatchMode("exact");
    setReason("");
    setNotes("");
    setKeywordsText("");
    setSaveAlias(false);
  }, [activeReview, inventorySources]);

  async function runEvaluate() {
    setEvaluating(true);
    setError(null);
    setBanner(null);
    try {
      const result = await apiFetch<EvaluateMatchingResult>("/matching/evaluate", {
        method: "POST",
      });
      setBanner(
        `Evaluated ${result.evaluated} item(s): ${result.matched} auto-matched, ${result.needs_review} queued for review.`,
      );
      await loadData();
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "Evaluation failed.",
      );
    } finally {
      setEvaluating(false);
    }
  }

  async function handleConfirm() {
    if (!activeReview || !selectedInventoryId || !selectedSourceId) {
      return;
    }
    setSubmitting(true);
    setError(null);
    setBanner(null);
    try {
      const keywords = keywordsText
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await apiFetch<{ review: MatchingReview; mapping: unknown }>(
        `/matching/reviews/${activeReview.id}/resolve`,
        {
          method: "POST",
          body: JSON.stringify({
            inventory_item_id: selectedInventoryId,
            inventory_source_id: selectedSourceId,
            color_match_mode: colorMatchMode,
            reason: reason.trim() || null,
            notes: notes.trim() || null,
            keywords,
            aliases: [],
            save_inventory_alias: saveAlias,
          }),
        },
      );
      setBanner(
        res.mapping
          ? `Confirmed mapping for "${activeReview.title}" (${activeReview.color_family_raw ?? "No color"}).`
          : `Resolved single item manually (${res.review.match_status}).`,
      );
      setSelectedReviewId(null);
      await loadData();
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? caught.message
          : "Could not confirm mapping.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  async function handleDismiss() {
    if (!activeReview) {
      return;
    }
    setSubmitting(true);
    setError(null);
    setBanner(null);
    try {
      await apiFetch<MatchingReview>(
        `/matching/reviews/${activeReview.id}/dismiss`,
        {
          method: "POST",
          body: JSON.stringify({ notes: notes.trim() || "Dismissed by admin" }),
        },
      );
      setBanner(`Dismissed review for "${activeReview.title}".`);
      setSelectedReviewId(null);
      await loadData();
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "Could not dismiss review.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  const filteredInventory = inventoryItems.filter((item) => {
    if (item.source_id !== selectedSourceId) {
      return false;
    }
    if (!inventorySearch.trim()) {
      return true;
    }
    const q = inventorySearch.trim().toLowerCase();
    return (
      item.normalized_name.toLowerCase().includes(q) ||
      (item.variation_text_raw ?? "").toLowerCase().includes(q) ||
      item.color_values_raw.some((c) => c.toLowerCase().includes(q))
    );
  });
  const candidateGroups = inventorySources.map((source) => ({
    source,
    candidates: activeReview?.candidates.filter(
      (candidate) => candidate.source_id === source.id,
    ) ?? [],
  }));
  const selectedCandidate = activeReview?.candidates.find(
    (candidate) => candidate.inventory_item_id === selectedInventoryId,
  );
  const canSelectInventoryItem = (item: InventoryItem): boolean => {
    if (!activeReview || !item.active || item.identity_status !== "normal") {
      return false;
    }
    if (!item.payable_eligible) {
      return false;
    }
    const availableStock = item.stock_levels.reduce(
      (totalStock, level) => totalStock + level.qty,
      0,
    );
    if (availableStock < activeReview.requested_quantity) {
      return false;
    }
    const candidate = activeReview.candidates.find(
      (entry) => entry.inventory_item_id === item.id,
    );
    if (candidate) {
      return canSelectCandidate(activeReview, candidate, colorMatchMode, reason);
    }
    if (activeReview.color_extraction_status !== "present") {
      return true;
    }
    const exactColorAvailable = item.color_values_normalized.includes(
      activeReview.color_family_normalized ?? "",
    );
    if (colorMatchMode === "manual_override") {
      return Boolean(reason.trim());
    }
    if (colorMatchMode === "inventory_color_not_listed") {
      return item.color_values_normalized.length === 0;
    }
    return exactColorAvailable;
  };
  const selectedInventoryItem = inventoryItems.find(
    (item) => item.id === selectedInventoryId,
  );
  const selectedCandidateCanBeConfirmed =
    activeReview !== null &&
    (selectedCandidate !== undefined
      ? canSelectCandidate(activeReview, selectedCandidate, colorMatchMode, reason)
      : selectedInventoryItem !== undefined &&
        canSelectInventoryItem(selectedInventoryItem));
  const reasonText: Record<string, string> = {
    no_match: "No confirmed mapping or sufficiently confident candidate was found.",
    low_confidence: "Candidates are suggestions only and did not meet safe automatic-match conditions.",
    mapping_conflict: "A mapping conflict exists and needs an administrator decision.",
    variation_ambiguous: "Variation attributes are missing, ambiguous, or conflicting.",
    missing_color: "Color Family is missing from the order item.",
    unknown_color: "The order item has an unknown Color Family value.",
    color_ambiguous: "The order item contains multiple possible Color Family values.",
    color_conflict: "The listed inventory Color Family does not match the order.",
    missing_rate: "A payable Vendor Price is missing for the mapped inventory item.",
    ai_uncertain: "The suggestion is uncertain and requires human review.",
    source_unspecified: "Choose an inventory source; matching does not infer a source automatically.",
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-semibold text-white">Matching Review</h2>
          <p className="mt-1 text-sm text-slate-400">
            Deterministic Color Family &amp; variation matching queue. AI/fuzzy
            scores suggest candidates only and never auto-confirm.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <select
            className="field w-40"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="open">Open ({total})</option>
            <option value="resolved">Resolved</option>
            <option value="dismissed">Dismissed</option>
            <option value="">All</option>
          </select>
          <button
            type="button"
            className="button-primary"
            onClick={() => void runEvaluate()}
            disabled={evaluating}
          >
            {evaluating ? "Evaluating..." : "Re-evaluate Unmatched"}
          </button>
        </div>
      </div>

      {error ? (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">
          {error}
        </div>
      ) : null}

      {banner ? (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-200">
          {banner}
        </div>
      ) : null}

      {loading ? (
        <div className="card text-sm text-slate-400">Loading matching reviews...</div>
      ) : reviews.length === 0 ? (
        <div className="card text-sm text-slate-400">
          No matching reviews found for filter &ldquo;{statusFilter || "all"}&rdquo;.
        </div>
      ) : (
        <div className="grid gap-6 lg:grid-cols-12">
          <div className="space-y-3 lg:col-span-5">
            {reviews.map((review) => {
              const isSelected = activeReview?.id === review.id;
              return (
                <button
                  key={review.id}
                  type="button"
                  onClick={() => setSelectedReviewId(review.id)}
                  className={`w-full rounded-xl border p-4 text-left transition ${
                    isSelected
                      ? "border-amber-400/60 bg-slate-900/90"
                      : "border-slate-800 bg-slate-900/50 hover:border-slate-700"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="text-sm font-medium text-white">
                      {review.title}
                    </div>
                    <StatusBadge value={review.reason} />
                  </div>
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-400">
                    <span>Order #{review.platform_order_id}</span>
                    <span>•</span>
                    <span className="rounded bg-slate-800 px-2 py-0.5 font-medium text-amber-200">
                      Color Family: {review.color_family_raw ?? "MISSING"}
                    </span>
                    <StatusBadge value={review.color_extraction_status} />
                  </div>
                  {review.variation_key ? (
                    <div className="mt-1 text-xs text-slate-500">
                      Variation: {review.variation_key}
                    </div>
                  ) : null}
                  <div className="mt-2 text-xs text-slate-500">
                    {review.candidates.length} candidate(s) •{" "}
                    {formatDateTime(review.created_at)}
                  </div>
                </button>
              );
            })}
          </div>

          {activeReview ? (
            <div className="card space-y-5 lg:col-span-7">
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-800 pb-4">
                <div>
                  <div className="text-xs uppercase tracking-wider text-slate-400">
                    Order{" "}
                    <Link
                      href={`/orders/${activeReview.order_id}`}
                      className="text-sky-300 hover:underline"
                    >
                      #{activeReview.platform_order_id}
                    </Link>
                  </div>
                  <h3 className="mt-1 text-lg font-semibold text-white">
                    {activeReview.title}
                  </h3>
                  <div className="mt-2 flex flex-wrap gap-2 text-xs">
                    <span className="rounded border border-amber-400/30 bg-amber-400/10 px-2.5 py-1 font-medium text-amber-200">
                      Raw Color Family:{" "}
                      {activeReview.color_family_raw ?? "MISSING"}
                    </span>
                    <span className="rounded border border-slate-700 bg-slate-800/80 px-2.5 py-1 text-slate-300">
                      Normalized:{" "}
                      {activeReview.color_family_normalized ?? "—"}
                    </span>
                    <StatusBadge value={activeReview.reason} />
                    <StatusBadge value={activeReview.status} />
                  </div>
                  {activeReview.seller_sku ? (
                    <div className="mt-2 text-xs text-slate-400">
                      Seller SKU: {activeReview.seller_sku}
                    </div>
                  ) : null}
                </div>
              </div>

              {activeReview.color_extraction_status !== "present" ? (
                <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-200">
                  Color Family is{" "}
                  <strong>{humanize(activeReview.color_extraction_status)}</strong>.
                  Confirming this review resolves this single order item manually
                  without creating a reusable auto-matching rule.
                </div>
              ) : null}
              <div className="rounded-lg border border-sky-500/30 bg-sky-500/5 px-3 py-2 text-xs text-slate-300">
                <strong className="text-white">Why this needs review:</strong>{" "}
                {reasonText[activeReview.reason] ??
                  humanize(activeReview.reason)}
                <span className="ml-2 text-slate-400">
                  Requested quantity: {activeReview.requested_quantity}
                </span>
              </div>

              <div>
                <div className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Inventory Sources &amp; Candidates
                </div>
                {activeReview.candidates.length === 0 ? (
                  <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs text-slate-400">
                    No automatic candidates scored. Sources are listed below;
                    you can search for an eligible inventory item manually.
                  </div>
                ) : null}
                <div className="mt-3 space-y-3">
                  {candidateGroups.map(({ source, candidates }) => {
                    const recommended = candidates.some(
                      (candidate) =>
                        candidate.confidence_breakdown.source_recommended === true &&
                        canSelectCandidate(activeReview, candidate, "exact", ""),
                    );
                    const learningCount = sourceDecisionCount(candidates);
                    return (
                      <section
                        key={source.id}
                        className="rounded-lg border border-slate-800 bg-slate-950/40 p-3"
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          <h4 className="font-medium text-white">
                            {source.name}
                          </h4>
                          {source.key === "evo_mtf" ? (
                            <span className="rounded bg-slate-800 px-2 py-0.5 text-[11px] text-sky-200">
                              Preferred when eligible
                            </span>
                          ) : null}
                          {recommended ? (
                            <span className="rounded bg-emerald-500/20 px-2 py-0.5 text-[11px] text-emerald-200">
                              {source.key === "evo_mtf"
                                ? "EVO recommended"
                                : "Eligible fallback"}
                            </span>
                          ) : null}
                        </div>
                        <p className="mt-1 text-xs text-slate-400">
                          {getSourceRecommendationReason(
                            activeReview,
                            source.key,
                            candidates,
                            activeReview.candidates,
                          )}
                        </p>
                        <p className="mt-1 text-xs text-slate-500">
                          {candidates.length > 0
                            ? `Prior admin source selections: ${learningCount}.`
                            : "No candidate-specific learning count is available."}{" "}
                          Learning history is informational only; it never
                          confirms a mapping or allocates stock.
                        </p>
                        {candidates.length === 0 ? (
                          <p className="mt-2 text-xs text-slate-500">
                            No sufficiently confident inventory candidate from
                            this source.
                          </p>
                        ) : (
                          <div className="mt-2 space-y-2">
                            {candidates.map((candidate) => {
                              const issues = getCandidateEligibilityIssues(
                                activeReview,
                                candidate,
                              );
                              const selectable = canSelectCandidate(
                                activeReview,
                                candidate,
                                colorMatchMode,
                                reason,
                              );
                              const isPicked =
                                selectedInventoryId ===
                                candidate.inventory_item_id;
                              return (
                                <button
                                  key={candidate.inventory_item_id}
                                  type="button"
                                  disabled={!selectable}
                                  onClick={() => {
                                    setSelectedSourceId(candidate.source_id);
                                    setSelectedInventoryId(
                                      candidate.inventory_item_id,
                                    );
                                  }}
                                  className={`w-full rounded-lg border p-3 text-left text-xs transition ${
                                    !selectable
                                      ? "cursor-not-allowed border-rose-500/30 bg-rose-950/20 opacity-80"
                                      : isPicked
                                        ? "border-emerald-400/60 bg-emerald-950/20"
                                        : "border-slate-800 bg-slate-950/40 hover:border-slate-700"
                                  }`}
                                >
                                  <div className="flex items-center justify-between gap-2">
                                    <span className="font-medium text-white">
                                      {candidate.name}
                                    </span>
                                    <span className="font-mono text-slate-300">
                                      Score{" "}
                                      {(candidate.confidence * 100).toFixed(0)}%
                                    </span>
                                  </div>
                                  <div className="mt-2 grid gap-1 text-slate-300 sm:grid-cols-2">
                                    <span>
                                      Available stock: {candidate.available_stock}
                                    </span>
                                    <span>
                                      Requested: {activeReview.requested_quantity}
                                    </span>
                                    <span>
                                      Vendor Price:{" "}
                                      {candidate.purchase_rate ?? "Missing"}
                                    </span>
                                    <span>
                                      Eligibility:{" "}
                                      {selectable
                                        ? "Eligible for manual selection"
                                        : "Not eligible"}
                                    </span>
                                  </div>
                                  <div className="mt-2 flex flex-wrap gap-1 text-[11px]">
                                    {issues.length === 0 ? (
                                      <span className="text-emerald-300">
                                        Stock, identity, price and variation checks passed
                                      </span>
                                    ) : (
                                      issues.map((issue) => (
                                        <span
                                          key={issue}
                                          className="rounded bg-rose-500/10 px-1.5 py-0.5 text-rose-200"
                                        >
                                          {issue}
                                        </span>
                                      ))
                                    )}
                                    {candidate.prior_source_decisions > 0 ? (
                                      <span className="rounded bg-slate-800 px-1.5 py-0.5 text-slate-300">
                                        Prior selections:{" "}
                                        {candidate.prior_source_decisions}
                                      </span>
                                    ) : null}
                                  </div>
                                </button>
                              );
                            })}
                          </div>
                        )}
                      </section>
                    );
                  })}
                </div>
              </div>

              {activeReview.status === "open" ? (
                <div className="space-y-4 border-t border-slate-800 pt-4">
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-300">
                      Inventory Source
                    </label>
                    <select
                      className="field"
                      value={selectedSourceId}
                      onChange={(e) => {
                        const sourceId = e.target.value;
                        setSelectedSourceId(sourceId);
                        const safe = activeReview.candidates.find(
                          (candidate) =>
                            candidate.source_id === sourceId &&
                            canSelectCandidate(
                              activeReview,
                              candidate,
                              colorMatchMode,
                              reason,
                            ),
                        );
                        setSelectedInventoryId(safe?.inventory_item_id ?? "");
                      }}
                    >
                      <option value="">-- Choose source --</option>
                      {inventorySources
                        .slice()
                        .sort((a, b) => {
                          const rank = (key: string) =>
                            key === "evo_mtf" ? 0 : key === "sarlz" ? 1 : 2;
                          return rank(a.key) - rank(b.key);
                        })
                        .map((source) => (
                          <option key={source.id} value={source.id}>
                            {source.name}
                            {source.key === "evo_mtf"
                              ? " — preferred when eligible"
                              : ""}
                          </option>
                        ))}
                    </select>
                    <p className="mt-1 text-xs text-slate-500">
                      Source suggestions consider payable eligibility and available
                      stock; similarity scores are not product confirmation or stock allocation.
                    </p>
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-300">
                      Select Inventory Item (or filter all active items)
                    </label>
                    <input
                      type="text"
                      className="field mb-2"
                      placeholder="Filter inventory by name, variation, or color..."
                      value={inventorySearch}
                      onChange={(e) => setInventorySearch(e.target.value)}
                    />
                    <select
                      className="field"
                      value={selectedInventoryId}
                      onChange={(e) => setSelectedInventoryId(e.target.value)}
                    >
                      <option value="">-- Choose inventory item --</option>
                      {filteredInventory.map((item) => (
                        <option
                          key={item.id}
                          value={item.id}
                          disabled={!canSelectInventoryItem(item)}
                        >
                          {item.normalized_name}
                          {item.variation_text_raw
                            ? ` (${item.variation_text_raw})`
                            : ""}
                          {item.color_values_raw.length
                            ? ` [${item.color_values_raw.join(", ")}]`
                            : ""}
                          {item.identity_status !== "normal"
                            ? ` — ${item.identity_status.toUpperCase()} BLOCKED`
                            : ""}
                          {` — stock ${item.stock_levels.reduce(
                            (sum, level) => sum + level.qty,
                            0,
                          )}/${activeReview.requested_quantity}; Vendor Price ${
                            item.purchase_rate ?? "missing"
                          }`}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="grid gap-3 sm:grid-cols-2">
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-300">
                        Color Match Mode
                      </label>
                      <select
                        className="field"
                        value={colorMatchMode}
                        onChange={(e) =>
                          setColorMatchMode(
                            e.target.value as
                              | "exact"
                              | "inventory_color_not_listed"
                              | "manual_override",
                          )
                        }
                      >
                        <option value="exact">Exact Color Match</option>
                        <option value="inventory_color_not_listed">
                          Inventory Color Not Listed
                        </option>
                        <option value="manual_override">
                          Manual Override (requires reason)
                        </option>
                      </select>
                    </div>
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-300">
                        Keywords (comma-separated)
                      </label>
                      <input
                        type="text"
                        className="field"
                        placeholder="e.g. matte case, iphone 15"
                        value={keywordsText}
                        onChange={(e) => setKeywordsText(e.target.value)}
                      />
                    </div>
                  </div>

                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-300">
                      Reason / Resolution Notes
                    </label>
                    <input
                      type="text"
                      className="field"
                      placeholder="Required for manual override; optional otherwise"
                      value={reason}
                      onChange={(e) => {
                        setReason(e.target.value);
                        setNotes(e.target.value);
                      }}
                    />
                  </div>

                  <label className="flex items-center gap-2 text-xs text-slate-300">
                    <input
                      type="checkbox"
                      checked={saveAlias}
                      onChange={(e) => setSaveAlias(e.target.checked)}
                    />
                    Save Daraz title as an inventory alias for future candidate scoring
                  </label>

                  <div className="flex flex-wrap items-center gap-3">
                    <button
                      type="button"
                      className="button-primary"
                      disabled={
                        submitting ||
                        !selectedInventoryId ||
                        !selectedSourceId ||
                        !selectedCandidateCanBeConfirmed
                      }
                      onClick={() => void handleConfirm()}
                    >
                      {submitting ? "Saving..." : "Confirm Match"}
                    </button>
                    <button
                      type="button"
                      className="button-ghost"
                      disabled={submitting}
                      onClick={() => void handleDismiss()}
                    >
                      Dismiss Review
                    </button>
                  </div>
                </div>
              ) : (
                <div className="rounded-lg border border-slate-800 bg-slate-950/50 p-3 text-xs text-slate-300">
                  Resolved by {activeReview.resolved_by ?? "—"} at{" "}
                  {formatDateTime(activeReview.resolved_at)}
                  {activeReview.resolution_notes
                    ? ` — ${activeReview.resolution_notes}`
                    : ""}
                </div>
              )}
            </div>
          ) : null}
        </div>
      )}
    </div>
  );
}
