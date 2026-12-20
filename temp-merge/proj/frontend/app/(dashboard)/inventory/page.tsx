"use client";

import { Fragment, useCallback, useEffect, useState } from "react";

import { StatusBadge } from "@/components/status-badge";
import { SyncButton } from "@/components/sync-button";
import {
  ApiError,
  apiFetch,
  formatDateTime,
  formatMoney,
} from "@/lib/api";
import type {
  InventoryItem,
  InventoryItemList,
  InventorySource,
} from "@/lib/types";

const PAGE_SIZE = 50;

export default function InventoryPage() {
  const [items, setItems] = useState<InventoryItem[]>([]);
  const [sources, setSources] = useState<InventorySource[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [sourceKey, setSourceKey] = useState("");
  const [activeFilter, setActiveFilter] = useState("true");
  const [search, setSearch] = useState("");
  const [expanded, setExpanded] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    const params = new URLSearchParams({
      limit: String(PAGE_SIZE),
      offset: String(offset),
    });
    if (sourceKey) {
      params.set("source_key", sourceKey);
    }
    if (activeFilter !== "all") {
      params.set("active", activeFilter);
    }
    if (search.trim()) {
      params.set("search", search.trim());
    }
    try {
      const result = await apiFetch<InventoryItemList>(
        `/inventory/items?${params.toString()}`,
      );
      setItems(result.items);
      setTotal(result.total);
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? caught.message
          : "Inventory could not be loaded.",
      );
    } finally {
      setLoading(false);
    }
  }, [activeFilter, offset, search, sourceKey]);

  useEffect(() => {
    let active = true;
    apiFetch<InventorySource[]>("/inventory/sources")
      .then((result) => {
        if (active) {
          setSources(result);
        }
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    setOffset(0);
  }, [activeFilter, search, sourceKey]);

  useEffect(() => {
    const timer = setTimeout(() => {
      void load();
    }, 250);
    return () => clearTimeout(timer);
  }, [load]);

  const pageStart = total === 0 ? 0 : offset + 1;
  const pageEnd = Math.min(offset + PAGE_SIZE, total);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="eyebrow">Phase 1 inventory</p>
          <h1 className="mt-2 text-3xl font-semibold tracking-tight text-white">
            Vendor stock
          </h1>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-400">
            Raw variation text, category context, independent owner columns, and
            validation warnings are preserved for every row.
          </p>
        </div>
        <SyncButton onComplete={load} />
      </div>

      <div className="card p-4">
        <div className="grid gap-3 md:grid-cols-[1.4fr_0.8fr_0.7fr_auto]">
          <label>
            <span className="mb-1.5 block text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
              Search item
            </span>
            <input
              className="field"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Product name"
            />
          </label>
          <label>
            <span className="mb-1.5 block text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
              Source
            </span>
            <select
              className="field"
              value={sourceKey}
              onChange={(event) => setSourceKey(event.target.value)}
            >
              <option value="">All sources</option>
              {sources.map((source) => (
                <option key={source.id} value={source.key}>
                  {source.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span className="mb-1.5 block text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
              Active
            </span>
            <select
              className="field"
              value={activeFilter}
              onChange={(event) => setActiveFilter(event.target.value)}
            >
              <option value="true">Active only</option>
              <option value="false">Inactive only</option>
              <option value="all">All rows</option>
            </select>
          </label>
          <div className="flex items-end">
            <button
              type="button"
              className="button-ghost w-full md:w-auto"
              onClick={() => {
                setSearch("");
                setSourceKey("");
                setActiveFilter("true");
              }}
            >
              Reset
            </button>
          </div>
        </div>
      </div>

      {error ? (
        <div className="rounded-xl border border-rose-400/30 bg-rose-400/10 px-4 py-3 text-sm text-rose-200">
          {error}
        </div>
      ) : null}

      <div className="card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line/70 px-4 py-3">
          <p className="text-sm text-slate-400">
            {loading
              ? "Loading inventory..."
              : `Showing ${pageStart}-${pageEnd} of ${total} items`}
          </p>
          <p className="text-xs text-slate-500">
            Owner totals are kept separate from Total Quantity validation.
          </p>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[62rem] border-collapse">
            <thead>
              <tr>
                <th className="table-head">Product</th>
                <th className="table-head">Source / owner</th>
                <th className="table-head">Vendor rate</th>
                <th className="table-head">Total Quantity</th>
                <th className="table-head">Identity</th>
                <th className="table-head">Updated</th>
                <th className="table-head" />
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <Fragment key={item.id}>
                  <tr className="align-top">
                    <td className="table-cell">
                      <p className="font-medium text-white">{item.name}</p>
                      {item.category_path ? (
                        <p className="mt-1 text-xs text-slate-500">
                          {item.category_path}
                        </p>
                      ) : null}
                      {item.variation_text_raw ? (
                        <p className="mt-1 max-w-sm whitespace-pre-line text-xs leading-5 text-slate-400">
                          {item.variation_text_raw}
                        </p>
                      ) : (
                        <p className="mt-1 text-xs text-slate-600">No variations</p>
                      )}
                      {item.color_values_raw.length > 0 ? (
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {item.color_values_raw.map((color) => (
                            <span
                              key={`${item.id}-${color}`}
                              className="rounded-full border border-sky-400/20 bg-sky-400/5 px-2 py-0.5 text-[11px] text-sky-200"
                            >
                              {color}
                            </span>
                          ))}
                        </div>
                      ) : null}
                    </td>
                    <td className="table-cell">
                      <p className="text-slate-200">
                        {item.source_name}
                      </p>
                      <p className="mt-1 text-xs text-slate-500">
                        {item.owner_code
                          ? `Owner: ${item.owner_name}`
                          : "Mixed-owner source"}
                      </p>
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {item.owner_totals.map((owner) => (
                          <span
                            key={`${item.id}-${owner.owner_code}`}
                            className={`rounded-full border px-2 py-0.5 text-[11px] ${
                              owner.is_personal
                                ? "border-amber-400/30 bg-amber-400/10 text-amber-200"
                                : "border-line bg-white/5 text-slate-300"
                            }`}
                          >
                            {owner.owner_code} {owner.qty}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className="table-cell">
                      <p className="text-slate-200">
                        {formatMoney(item.purchase_rate, item.currency)}
                      </p>
                      <p className="mt-1 text-xs text-slate-500">
                        {item.rate_available ? "Rate available" : "No purchase rate"}
                      </p>
                      <p
                        className={`mt-1 text-xs ${
                          item.payable_eligible
                            ? "text-emerald-300"
                            : "text-amber-300"
                        }`}
                      >
                        {item.payable_eligible ? "Payable eligible" : "Payable blocked"}
                      </p>
                    </td>
                    <td className="table-cell">
                      <p className="text-slate-200">
                        {item.reported_total_quantity ?? "Unavailable"}
                      </p>
                      <div className="mt-1">
                        <StatusBadge value={item.total_quantity_validation} />
                      </div>
                    </td>
                    <td className="table-cell">
                      <div className="flex flex-col items-start gap-1.5">
                        <StatusBadge value={item.identity_status} />
                        {!item.active ? <StatusBadge value="inactive" /> : null}
                      </div>
                    </td>
                    <td className="table-cell text-xs text-slate-500">
                      {formatDateTime(item.last_synced_at)}
                    </td>
                    <td className="table-cell text-right">
                      <button
                        type="button"
                        className="button-ghost px-3 py-1.5 text-xs"
                        onClick={() =>
                          setExpanded(expanded === item.id ? null : item.id)
                        }
                        aria-expanded={expanded === item.id}
                      >
                        {expanded === item.id ? "Hide" : "Details"}
                      </button>
                    </td>
                  </tr>
                  {expanded === item.id ? (
                    <tr className="bg-ink/40">
                      <td className="table-cell" colSpan={7}>
                        <div className="grid gap-5 lg:grid-cols-[1.1fr_0.9fr]">
                          <div>
                            <p className="text-xs font-semibold uppercase tracking-[0.16em] text-slate-500">
                              Owner stock columns
                            </p>
                            <div className="mt-3 grid gap-2 sm:grid-cols-2">
                              {item.stock_levels.map((level) => (
                                <div
                                  key={level.column_key}
                                  className="flex items-center justify-between gap-3 rounded-lg border border-line/60 bg-panel/60 px-3 py-2"
                                >
                                  <div>
                                    <p className="text-xs text-slate-300">
                                      {level.column_key}
                                    </p>
                                    <p className="text-[11px] text-slate-500">
                                      {level.owner_code}
                                      {level.is_personal ? " · personal" : ""}
                                    </p>
                                  </div>
                                  <span className="text-lg font-semibold text-white">
                                    {level.qty}
                                  </span>
                                </div>
                              ))}
                            </div>
                          </div>
                          <div className="space-y-4">
                            <div>
                              <p className="text-xs font-semibold uppercase tracking-[0.16em] text-slate-500">
                                Parsed variations
                              </p>
                              {item.parsed_variations.length === 0 ? (
                                <p className="mt-2 text-sm text-slate-500">
                                  No structured variation values.
                                </p>
                              ) : (
                                <div className="mt-2 space-y-1.5">
                                  {item.parsed_variations.map((variation, index) => (
                                    <p
                                      key={`${item.id}-variation-${index}`}
                                      className="text-sm text-slate-300"
                                    >
                                      <span className="text-slate-500">
                                        {variation.name ?? "Value"}:
                                      </span>{" "}
                                      {variation.value}
                                    </p>
                                  ))}
                                </div>
                              )}
                            </div>
                            <div className="rounded-lg border border-line/60 bg-panel/60 px-3 py-2 text-xs leading-5 text-slate-500">
                              <p>Source row {item.source_row_number}</p>
                              <p className="break-all font-mono">
                                {item.identity_fingerprint}
                              </p>
                              <p className="mt-1">
                                Each stock column is stored separately. Total
                                Quantity is validation only.
                              </p>
                            </div>
                          </div>
                        </div>
                      </td>
                    </tr>
                  ) : null}
                </Fragment>
              ))}
              {!loading && items.length === 0 ? (
                <tr>
                  <td className="table-cell text-slate-500" colSpan={7}>
                    No inventory rows match these filters.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
        <div className="flex items-center justify-between gap-3 px-4 py-3">
          <button
            type="button"
            className="button-ghost"
            disabled={offset === 0 || loading}
            onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
          >
            Previous
          </button>
          <span className="text-xs text-slate-500">
            Page {Math.floor(offset / PAGE_SIZE) + 1}
          </span>
          <button
            type="button"
            className="button-ghost"
            disabled={offset + PAGE_SIZE >= total || loading}
            onClick={() => setOffset(offset + PAGE_SIZE)}
          >
            Next
          </button>
        </div>
      </div>
    </div>
  );
}
