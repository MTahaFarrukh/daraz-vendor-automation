"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { DarazSyncControls } from "@/components/daraz-sync-controls";
import { StatusBadge } from "@/components/status-badge";
import { ApiError, apiFetch, formatDateTime, formatMoney } from "@/lib/api";
import type { DarazOrderList, DarazOrderSummary } from "@/lib/types";

const PAGE_SIZE = 50;

export default function OrdersPage() {
  const [orders, setOrders] = useState<DarazOrderSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [colorStatusFilter, setColorStatusFilter] = useState("");
  const [colorFilter, setColorFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    const params = new URLSearchParams({
      limit: String(PAGE_SIZE),
      offset: String(offset),
    });
    if (search.trim()) {
      params.set("search", search.trim());
    }
    if (statusFilter) {
      params.set("status", statusFilter);
    }
    if (colorStatusFilter) {
      params.set("color_status", colorStatusFilter);
    }
    if (colorFilter.trim()) {
      params.set("color", colorFilter.trim());
    }

    try {
      const result = await apiFetch<DarazOrderList>(`/orders?${params.toString()}`);
      setOrders(result.items);
      setTotal(result.total);
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "Orders could not be loaded.",
      );
    } finally {
      setLoading(false);
    }
  }, [colorFilter, colorStatusFilter, offset, search, statusFilter]);

  useEffect(() => {
    setOffset(0);
  }, [colorFilter, colorStatusFilter, search, statusFilter]);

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
          <p className="eyebrow">Phase 2 Daraz ingestion</p>
          <h1 className="mt-2 text-3xl font-semibold tracking-tight text-white">
            Daraz orders
          </h1>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-400">
            Ingested orders with exact raw Color Family values, review badges for
            missing or ambiguous colors, and PII-minimized shipping metadata.
          </p>
        </div>
        <DarazSyncControls onComplete={load} />
      </div>

      <div className="card p-4">
        <div className="grid gap-3 md:grid-cols-[1.4fr_0.8fr_0.9fr_0.8fr_auto]">
          <label>
            <span className="mb-1.5 block text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
              Search
            </span>
            <input
              className="field"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Order ID, item title, seller SKU"
            />
          </label>
          <label>
            <span className="mb-1.5 block text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
              Status
            </span>
            <select
              className="field"
              value={statusFilter}
              onChange={(event) => setStatusFilter(event.target.value)}
            >
              <option value="">All statuses</option>
              <option value="pending">Pending</option>
              <option value="processing">Processing / RTS</option>
              <option value="shipped">Shipped</option>
              <option value="delivered">Delivered</option>
              <option value="cancelled">Cancelled</option>
              <option value="returned">Returned</option>
              <option value="unknown">Unknown</option>
            </select>
          </label>
          <label>
            <span className="mb-1.5 block text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
              Color Family state
            </span>
            <select
              className="field"
              value={colorStatusFilter}
              onChange={(event) => setColorStatusFilter(event.target.value)}
            >
              <option value="">All items</option>
              <option value="present">Color present</option>
              <option value="missing">Missing color</option>
              <option value="ambiguous">Ambiguous color</option>
            </select>
          </label>
          <label>
            <span className="mb-1.5 block text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
              Exact color
            </span>
            <input
              className="field"
              value={colorFilter}
              onChange={(event) => setColorFilter(event.target.value)}
              placeholder="e.g. Pink"
            />
          </label>
          <div className="flex items-end">
            <button
              type="button"
              className="button-ghost w-full md:w-auto"
              onClick={() => {
                setSearch("");
                setStatusFilter("");
                setColorStatusFilter("");
                setColorFilter("");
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
              ? "Loading orders..."
              : `Showing ${pageStart}-${pageEnd} of ${total} orders`}
          </p>
          <p className="text-xs text-slate-500">
            Timestamps shown in Asia/Karachi.
          </p>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[62rem] border-collapse">
            <thead>
              <tr>
                <th className="table-head">Order</th>
                <th className="table-head">Status</th>
                <th className="table-head">Color Family</th>
                <th className="table-head">Location</th>
                <th className="table-head">Amount</th>
                <th className="table-head">Allocation</th>
                <th className="table-head">Created / Synced</th>
                <th className="table-head" />
              </tr>
            </thead>
            <tbody>
              {orders.map((order) => (
                <tr key={order.id} className="align-top">
                  <td className="table-cell">
                    <Link
                      href={`/orders/${order.id}`}
                      className="font-mono text-sm font-medium text-white hover:text-accent"
                    >
                      {order.platform_order_id}
                    </Link>
                    <p className="mt-1 text-xs text-slate-500">
                      {order.channel_name} · {order.items_count} item(s) · {order.ingest_source}
                    </p>
                  </td>
                  <td className="table-cell">
                    <div className="flex flex-col items-start gap-1">
                      <StatusBadge value={order.normalized_status} />
                      <span className="text-xs text-slate-500">{order.platform_status}</span>
                    </div>
                  </td>
                  <td className="table-cell">
                    <div className="flex flex-wrap gap-1.5">
                      {order.color_values_raw.map((color) => (
                        <span
                          key={`${order.id}-${color}`}
                          className="rounded-full border border-sky-400/25 bg-sky-400/10 px-2.5 py-0.5 text-xs font-medium text-sky-200"
                        >
                          {color}
                        </span>
                      ))}
                      {order.missing_color_count > 0 ? (
                        <span className="rounded-full border border-amber-400/30 bg-amber-400/10 px-2.5 py-0.5 text-xs font-medium text-amber-200">
                          {order.missing_color_count} Missing Color
                        </span>
                      ) : null}
                      {order.ambiguous_color_count > 0 ? (
                        <span className="rounded-full border border-rose-400/30 bg-rose-400/10 px-2.5 py-0.5 text-xs font-medium text-rose-200">
                          {order.ambiguous_color_count} Ambiguous Color
                        </span>
                      ) : null}
                      {order.color_values_raw.length === 0 &&
                      order.missing_color_count === 0 &&
                      order.ambiguous_color_count === 0 ? (
                        <span className="text-xs text-slate-500">No items</span>
                      ) : null}
                    </div>
                  </td>
                  <td className="table-cell text-xs text-slate-400">
                    {order.shipping_city || order.shipping_region
                      ? [order.shipping_city, order.shipping_region]
                          .filter(Boolean)
                          .join(", ")
                      : "Unavailable"}
                  </td>
                  <td className="table-cell">
                    <p className="text-slate-200">
                      {formatMoney(order.total_amount, order.currency)}
                    </p>
                    <p className="mt-1 text-xs text-slate-500">
                      {order.payment_method ?? "Payment method unknown"}
                    </p>
                  </td>
                  <td className="table-cell">
                    {order.allocated_qty === 0 ? (
                      <span className="rounded-full border border-slate-500/30 bg-slate-500/10 px-2.5 py-0.5 text-xs text-slate-300">Not allocated</span>
                    ) : order.allocated_qty < order.total_qty ? (
                      <span className="rounded-full border border-amber-400/30 bg-amber-400/10 px-2.5 py-0.5 text-xs text-amber-200">Partial</span>
                    ) : (
                      <span className="rounded-full border border-emerald-400/30 bg-emerald-400/10 px-2.5 py-0.5 text-xs text-emerald-300">Allocated</span>
                    )}
                    <p className="num mt-1 text-xs text-slate-500">
                      {order.allocated_qty} / {order.total_qty} units
                    </p>
                  </td>
                  <td className="table-cell text-xs text-slate-500">
                    <p>Created {formatDateTime(order.platform_created_at)}</p>
                    <p className="mt-1">Synced {formatDateTime(order.last_synced_at)}</p>
                  </td>
                  <td className="table-cell text-right">
                    <Link
                      href={`/orders/${order.id}`}
                      className="button-ghost px-3 py-1.5 text-xs"
                    >
                      Inspect
                    </Link>
                  </td>
                </tr>
              ))}
              {!loading && orders.length === 0 ? (
                <tr>
                  <td className="table-cell text-slate-500" colSpan={8}>
                    No Daraz orders match these filters. Run Sync orders to ingest orders.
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
