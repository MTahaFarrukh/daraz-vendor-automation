"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { StatusBadge } from "@/components/status-badge";
import { ApiError, apiFetch, formatDateTime, formatMoney } from "@/lib/api";
import type { DarazOrderDetail } from "@/lib/types";

export default function OrderDetailPage() {
  const params = useParams<{ id: string }>();
  const orderId = params.id;
  const [order, setOrder] = useState<DarazOrderDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [reprocessing, setReprocessing] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const detail = await apiFetch<DarazOrderDetail>(`/orders/${orderId}`);
      setOrder(detail);
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "Order could not be loaded.",
      );
    } finally {
      setLoading(false);
    }
  }, [orderId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function reprocess() {
    setReprocessing(true);
    setMessage(null);
    setError(null);
    try {
      const updated = await apiFetch<DarazOrderDetail>(
        `/orders/${orderId}/reprocess`,
        { method: "POST" },
      );
      setOrder(updated);
      setMessage("Order refreshed from Daraz adapter and re-normalized.");
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "Reprocess failed.",
      );
    } finally {
      setReprocessing(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <Link href="/orders" className="text-xs text-accent hover:text-amber-200">
            ← Back to orders
          </Link>
          <h1 className="mt-2 font-mono text-3xl font-semibold tracking-tight text-white">
            {order ? `Order ${order.platform_order_id}` : "Order detail"}
          </h1>
          <p className="mt-1 text-sm text-slate-400">
            {order
              ? `${order.channel_name} · Order #${order.order_number ?? order.platform_order_id}`
              : "Loading order details..."}
          </p>
        </div>
        <button
          type="button"
          className="button-ghost"
          onClick={() => void reprocess()}
          disabled={reprocessing || loading || !order}
        >
          {reprocessing ? "Reprocessing..." : "Reprocess order"}
        </button>
      </div>

      {message ? (
        <div className="rounded-xl border border-emerald-400/30 bg-emerald-400/10 px-4 py-3 text-sm text-emerald-200">
          {message}
        </div>
      ) : null}

      {error ? (
        <div className="rounded-xl border border-rose-400/30 bg-rose-400/10 px-4 py-3 text-sm text-rose-200">
          {error}
        </div>
      ) : null}

      {order ? (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="card p-4">
              <p className="text-xs uppercase tracking-[0.14em] text-slate-500">Status</p>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <StatusBadge value={order.normalized_status} />
                <span className="text-xs text-slate-400">{order.platform_status}</span>
              </div>
            </div>
            <div className="card p-4">
              <p className="text-xs uppercase tracking-[0.14em] text-slate-500">Total</p>
              <p className="mt-2 text-lg font-semibold text-white">
                {formatMoney(order.total_amount, order.currency)}
              </p>
              <p className="mt-1 text-xs text-slate-500">
                {order.payment_method ?? "Method unknown"}
              </p>
            </div>
            <div className="card p-4">
              <p className="text-xs uppercase tracking-[0.14em] text-slate-500">
                Shipping location
              </p>
              <p className="mt-2 text-sm text-slate-200">
                {order.shipping_city || order.shipping_region
                  ? [order.shipping_city, order.shipping_region]
                      .filter(Boolean)
                      .join(", ")
                  : "Unavailable"}
              </p>
              <p className="mt-1 text-xs text-slate-500">PII minimized</p>
            </div>
            <div className="card p-4">
              <p className="text-xs uppercase tracking-[0.14em] text-slate-500">
                Timestamps
              </p>
              <p className="mt-2 text-xs text-slate-300">
                Created: {formatDateTime(order.platform_created_at)}
              </p>
              <p className="mt-1 text-xs text-slate-400">
                Updated: {formatDateTime(order.platform_updated_at)}
              </p>
            </div>
          </div>

          <div className="card p-5">
            <h2 className="text-lg font-semibold text-white">Order items</h2>
            <p className="mt-1 text-sm text-slate-500">
              Exact Color Family and raw variation payloads are preserved for Phase 3 matching.
            </p>
            <div className="mt-4 space-y-4">
              {order.items.map((item) => (
                <div
                  key={item.id}
                  className="rounded-xl border border-line/70 bg-ink/40 p-4"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <p className="text-base font-medium text-white">{item.title}</p>
                      <p className="mt-1 font-mono text-xs text-slate-500">
                        Item ID {item.platform_order_item_id}
                        {item.seller_sku ? ` · Seller SKU: ${item.seller_sku}` : ""}
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {item.color_family_raw ? (
                        <span className="rounded-full border border-sky-400/30 bg-sky-400/10 px-3 py-1 text-xs font-semibold text-sky-200">
                          Color Family: {item.color_family_raw}
                        </span>
                      ) : null}
                      <StatusBadge value={item.color_extraction_status} />
                      <StatusBadge value={item.match_status} />
                      {item.item_status ? <StatusBadge value={item.item_status} /> : null}
                    </div>
                  </div>
                  <div className="mt-3 grid gap-3 text-xs text-slate-400 sm:grid-cols-4">
                    <div>
                      <span className="text-slate-500">Qty:</span> {item.qty}
                    </div>
                    <div>
                      <span className="text-slate-500">Unit price:</span>{" "}
                      {formatMoney(item.unit_price, order.currency)}
                    </div>
                    <div>
                      <span className="text-slate-500">Normalized color:</span>{" "}
                      {item.color_family_normalized ?? "Review required"}
                    </div>
                    <div>
                      <span className="text-slate-500">Variation key:</span>{" "}
                      <span className="font-mono text-slate-300">
                        {item.variation_key ?? "None"}
                      </span>
                    </div>
                  </div>
                  {item.variation ? (
                    <pre className="mt-3 overflow-x-auto rounded-lg border border-line/50 bg-panel/60 p-3 font-mono text-xs text-slate-300">
                      {JSON.stringify(item.variation, null, 2)}
                    </pre>
                  ) : null}
                </div>
              ))}
            </div>
          </div>

          <div className="card p-5">
            <h2 className="text-lg font-semibold text-white">Status history</h2>
            <p className="mt-1 text-sm text-slate-500">
              Append-only status transitions observed during polling and reconciliation.
            </p>
            <div className="mt-4 overflow-x-auto">
              <table className="w-full min-w-[40rem] border-collapse">
                <thead>
                  <tr>
                    <th className="table-head">Previous</th>
                    <th className="table-head">New</th>
                    <th className="table-head">Normalized</th>
                    <th className="table-head">Source</th>
                    <th className="table-head">Event time</th>
                  </tr>
                </thead>
                <tbody>
                  {order.status_history.map((entry) => (
                    <tr key={entry.id}>
                      <td className="table-cell text-slate-400">
                        {entry.old_status ?? "Initial"}
                      </td>
                      <td className="table-cell text-white">{entry.new_status}</td>
                      <td className="table-cell">
                        <StatusBadge value={entry.new_normalized_status} />
                      </td>
                      <td className="table-cell text-slate-400">{entry.source}</td>
                      <td className="table-cell text-slate-500">
                        {formatDateTime(entry.event_at)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      ) : null}
    </div>
  );
}
