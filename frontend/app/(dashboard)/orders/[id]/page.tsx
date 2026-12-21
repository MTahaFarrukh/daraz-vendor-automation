"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { ItemAllocation } from "@/components/allocation-panel";
import { DispatchCard } from "@/components/dispatch-card";
import { VerifyVariation } from "@/components/verify-variation";
import { StatusBadge } from "@/components/status-badge";
import { ErrorState, LoadingBlock, Notice, PageHeader, Pill, Table, VendorBadge } from "@/components/ui";
import { ApiError, apiFetch, formatDateTime, formatMoney } from "@/lib/api";
import { allocationState, formatPkr, LEDGER_TYPE_LABEL } from "@/lib/finance";
import type { OrderFinancials } from "@/lib/finance-types";
import type { DarazOrderDetail } from "@/lib/types";
import { useApi } from "@/lib/use-api";

const STATE_PILL = {
  unallocated: { tone: "muted", label: "Not allocated" },
  partial: { tone: "warn", label: "Partly allocated" },
  allocated: { tone: "good", label: "Fully allocated" },
  over_allocated: { tone: "bad", label: "Over-allocated" },
} as const;

export default function OrderDetailPage() {
  const params = useParams<{ id: string }>();
  const orderId = params.id;
  const [order, setOrder] = useState<DarazOrderDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [reprocessing, setReprocessing] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const financials = useApi<OrderFinancials>(`/orders/${orderId}/financials`);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setOrder(await apiFetch<DarazOrderDetail>(`/orders/${orderId}`));
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Order could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, [orderId]);

  useEffect(() => {
    void load();
  }, [load]);

  const refreshAll = useCallback(() => {
    void load();
    financials.reload();
  }, [load, financials]);

  async function reprocess() {
    setReprocessing(true);
    setMessage(null);
    setError(null);
    try {
      setOrder(await apiFetch<DarazOrderDetail>(`/orders/${orderId}/reprocess`, { method: "POST" }));
      setMessage("Order refreshed from the configured Daraz source.");
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Reprocess failed.");
    } finally {
      setReprocessing(false);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <Link href="/orders" className="text-xs text-accent hover:underline">
          ← Back to orders
        </Link>
      </div>
      <PageHeader
        eyebrow={order?.channel_name ?? "Order"}
        title={order ? `Order ${order.platform_order_id}` : "Order detail"}
        description={order ? `Order #${order.order_number ?? order.platform_order_id}` : undefined}
        actions={
          <button type="button" className="button-ghost" onClick={() => void reprocess()} disabled={reprocessing || loading || !order}>
            {reprocessing ? "Reprocessing..." : "Reprocess order"}
          </button>
        }
      />

      {message ? <Notice tone="success">{message}</Notice> : null}
      {loading && !order ? <LoadingBlock rows={5} /> : null}
      {error ? <ErrorState message={error} onRetry={() => void load()} /> : null}

      {order ? (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="card p-4">
              <p className="text-xs text-slate-500">Status</p>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <StatusBadge value={order.normalized_status} />
                <span className="text-xs text-slate-400">{order.platform_status}</span>
              </div>
            </div>
            <div className="card p-4">
              <p className="text-xs text-slate-500">Order total</p>
              <p className="num mt-2 text-lg font-semibold text-white">{formatMoney(order.total_amount, order.currency)}</p>
              <p className="mt-1 text-xs text-slate-500">{order.payment_method ?? "Method unknown"}</p>
            </div>
            <div className="card p-4">
              <p className="text-xs text-slate-500">Shipping location</p>
              <p className="mt-2 text-sm text-slate-200">
                {order.shipping_city || order.shipping_region ? [order.shipping_city, order.shipping_region].filter(Boolean).join(", ") : "Unavailable"}
              </p>
              <p className="mt-1 text-xs text-slate-500">Personal details minimised</p>
            </div>
            <div className="card p-4">
              <p className="text-xs text-slate-500">Timestamps</p>
              <p className="mt-2 text-xs text-slate-300">Created: {formatDateTime(order.platform_created_at)}</p>
              <p className="mt-1 text-xs text-slate-400">Updated: {formatDateTime(order.platform_updated_at)}</p>
            </div>
          </div>

          <section className="card p-5" aria-labelledby="items-h">
            <h2 id="items-h" className="text-lg font-semibold text-white">
              Order items
            </h2>
            <p className="mt-1 text-sm text-slate-500">
              The exact Daraz Color Family is preserved. Pick where each item is fulfilled from; nothing is allocated for you.
            </p>
            <div className="mt-4 space-y-4">
              {order.items.map((item) => {
                const state = STATE_PILL[allocationState(item.allocated_qty, item.qty)];
                return (
                  <div key={item.id} className="rounded-xl border border-line/70 bg-ink/40 p-4">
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
                        ) : (
                          <Pill tone="bad">Color missing</Pill>
                        )}
                        <StatusBadge value={item.match_status} />
                        <Pill tone={state.tone}>{state.label}</Pill>
                      </div>
                    </div>
                    <div className="mt-3 grid gap-3 text-xs text-slate-400 sm:grid-cols-4">
                      <div>
                        <span className="text-slate-500">Qty:</span> {item.qty}
                      </div>
                      <div>
                        <span className="text-slate-500">Unit price:</span> {formatMoney(item.unit_price, order.currency)}
                      </div>
                      <div>
                        <span className="text-slate-500">Normalized color:</span> {item.color_family_normalized ?? "Review required"}
                      </div>
                      <div>
                        <span className="text-slate-500">Variation key:</span> <span className="font-mono text-slate-300">{item.variation_key ?? "None"}</span>
                      </div>
                    </div>
                    {item.variation ? (
                      <details className="mt-3 text-xs text-slate-500">
                        <summary className="cursor-pointer">Raw Daraz variation</summary>
                        <pre className="mt-2 overflow-x-auto rounded-lg border border-line/50 bg-panel/60 p-3 font-mono text-slate-300">{JSON.stringify(item.variation, null, 2)}</pre>
                      </details>
                    ) : null}
                    <VerifyVariation orderId={orderId} item={item} onSaved={refreshAll} />
                    <ItemAllocation
                      item={{ id: item.id, title: item.title, color_family_raw: item.color_family_raw, qty: item.qty, allocated_qty: item.allocated_qty }}
                      onChanged={refreshAll}
                    />
                  </div>
                );
              })}
            </div>
          </section>

          <DispatchCard orderId={orderId} version={order.items.reduce((sum, i) => sum + i.allocated_qty, 0)} onChanged={refreshAll} />

          <section className="card p-5" aria-labelledby="fin-h">
            <h2 id="fin-h" className="text-lg font-semibold text-white">
              Hisaab for this order
            </h2>
            <p className="mt-1 text-sm text-slate-500">Every payable for this order, straight from the append-only ledger. Reversals appear as separate linked lines.</p>
            {financials.loading && !financials.data ? <div className="mt-4"><LoadingBlock rows={2} /></div> : null}
            {financials.error ? <div className="mt-4"><ErrorState message={financials.error} onRetry={financials.reload} /></div> : null}
            {financials.data && financials.data.ledger_entries.length === 0 ? (
              <p className="mt-4 text-sm text-slate-500">No vendor payable has been recorded for this order yet. Personal (MTF) allocations never create one.</p>
            ) : null}
            {financials.data && financials.data.ledger_entries.length > 0 ? (
              <div className="mt-4 space-y-4">
                <Table>
                  <thead>
                    <tr>
                      <th className="table-head">When</th>
                      <th className="table-head">Vendor</th>
                      <th className="table-head">Type</th>
                      <th className="table-head">Detail</th>
                      <th className="table-head text-right">Amount</th>
                    </tr>
                  </thead>
                  <tbody>
                    {financials.data.ledger_entries.map((e) => (
                      <tr key={e.id}>
                        <td className="table-cell text-xs text-slate-500">{formatDateTime(e.created_at)}</td>
                        <td className="table-cell">
                          <VendorBadge code={e.vendor.code} isPersonal={false} />
                        </td>
                        <td className="table-cell">{LEDGER_TYPE_LABEL[e.entry_type] ?? e.entry_type}</td>
                        <td className="table-cell max-w-xs text-xs text-slate-400">{e.description}</td>
                        <td className={`table-cell num text-right font-medium ${e.amount.startsWith("-") ? "text-emerald-300" : "text-slate-100"}`}>{formatPkr(e.amount)}</td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
                <div className="flex flex-wrap items-center justify-end gap-x-6 gap-y-1 text-sm">
                  {financials.data.net_payable_by_vendor.map((v) => (
                    <span key={v.vendor_id} className="text-slate-400">
                      Net {v.name}: <span className="num font-semibold text-slate-100">{formatPkr(v.net)}</span>
                    </span>
                  ))}
                  <span className="text-slate-400">
                    Total payable for this order: <span className="num font-semibold text-white">{formatPkr(financials.data.net_payable_total)}</span>
                  </span>
                </div>
              </div>
            ) : null}
          </section>

          <section className="card p-5" aria-labelledby="hist-h">
            <h2 id="hist-h" className="text-lg font-semibold text-white">
              Status history
            </h2>
            <p className="mt-1 text-sm text-slate-500">Append-only status transitions observed during polling and reconciliation.</p>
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
                      <td className="table-cell text-slate-400">{entry.old_status ?? "Initial"}</td>
                      <td className="table-cell text-white">{entry.new_status}</td>
                      <td className="table-cell">
                        <StatusBadge value={entry.new_normalized_status} />
                      </td>
                      <td className="table-cell text-slate-400">{entry.source}</td>
                      <td className="table-cell text-slate-500">{formatDateTime(entry.event_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      ) : null}
    </div>
  );
}
