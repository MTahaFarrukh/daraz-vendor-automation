"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { DarazSyncControls } from "@/components/daraz-sync-controls";
import { EmptyState, ErrorState, LoadingBlock, PageHeader, Pagination, Pill, Table, VendorBadge } from "@/components/ui";
import { ApiError, apiFetch, formatDateTime, formatMoney } from "@/lib/api";
import type { DarazOrderList, FulfilmentStatus } from "@/lib/types";

const PAGE_SIZE = 25;

const NEXT_STEP: Record<FulfilmentStatus, { tone: "bad" | "warn" | "info" | "good" | "muted"; hint: string }> = {
  attention: { tone: "bad", hint: "Open to fix" },
  to_allocate: { tone: "warn", hint: "Choose where it comes from" },
  sourcing: { tone: "info", hint: "Waiting for a vendor quote" },
  to_send: { tone: "info", hint: "Send it to the vendor" },
  sent: { tone: "good", hint: "Nothing left to do" },
  own_stock: { tone: "good", hint: "Your own stock, nothing to send" },
};

const CHIPS: { id: "" | FulfilmentStatus; label: string }[] = [
  { id: "", label: "All" },
  { id: "attention", label: "Needs attention" },
  { id: "to_allocate", label: "To allocate" },
  { id: "to_send", label: "Ready to send" },
  { id: "sourcing", label: "Waiting for quote" },
  { id: "sent", label: "Sent" },
  { id: "own_stock", label: "Own stock" },
];

export default function OrdersPage() {
  const [orders, setOrders] = useState<DarazOrderList["items"]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [stage, setStage] = useState<"" | FulfilmentStatus>("");
  const [counts, setCounts] = useState<Record<string, number> | null>(null);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [colorStatusFilter, setColorStatusFilter] = useState("");
  const [colorFilter, setColorFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const activeRequest = useRef<AbortController | null>(null);

  // Dashboard cards link here with ?fulfilment=...
  useEffect(() => {
    const wanted = new URLSearchParams(window.location.search).get("fulfilment");
    if (wanted && CHIPS.some((c) => c.id === wanted)) setStage(wanted as FulfilmentStatus);
  }, []);

  const load = useCallback(async () => {
    activeRequest.current?.abort();
    const request = new AbortController();
    activeRequest.current = request;
    setLoading(true);
    setError(null);
    const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
    if (search.trim()) params.set("search", search.trim());
    if (stage) params.set("fulfilment", stage);
    if (statusFilter) params.set("status", statusFilter);
    if (colorStatusFilter) params.set("color_status", colorStatusFilter);
    if (colorFilter.trim()) params.set("color", colorFilter.trim());
    try {
      const [result, c] = await Promise.all([
        apiFetch<DarazOrderList>(`/orders?${params.toString()}`, { signal: request.signal }),
        apiFetch<{ counts: Record<string, number> }>("/orders/fulfilment-counts", { signal: request.signal }),
      ]);
      if (request.signal.aborted) return;
      setOrders(result.items);
      setTotal(result.total);
      setCounts(c.counts);
    } catch (caught) {
      if (!request.signal.aborted) setError(caught instanceof ApiError ? caught.message : "Orders could not be loaded.");
    } finally {
      if (!request.signal.aborted) setLoading(false);
    }
  }, [colorFilter, colorStatusFilter, offset, search, stage, statusFilter]);

  useEffect(() => setOffset(0), [colorFilter, colorStatusFilter, search, stage, statusFilter]);
  useEffect(() => {
    const timer = setTimeout(() => void load(), 250);
    return () => {
      clearTimeout(timer);
      activeRequest.current?.abort();
    };
  }, [load]);

  const allCount = counts ? Object.values(counts).reduce((a, b) => a + b, 0) : null;

  return (
    <>
      <PageHeader
        eyebrow="Orders"
        title="Daraz orders"
        description="Open an order to choose where each item comes from, then send it to the vendor on WhatsApp. Status always shows the next step."
        actions={<DarazSyncControls onComplete={load} />}
      />

      <div className="mb-4 flex flex-wrap gap-2" role="tablist" aria-label="Order stage">
        {CHIPS.map((chip) => {
          const n = chip.id === "" ? allCount : counts?.[chip.id];
          const active = stage === chip.id;
          return (
            <button
              key={chip.id || "all"}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => setStage(chip.id)}
              className={`rounded-full border px-3.5 py-1.5 text-sm transition ${
                active ? "border-accent bg-accent/15 text-white" : "border-line text-slate-400 hover:border-slate-500 hover:text-white"
              }`}
            >
              {chip.label}
              {n !== null && n !== undefined ? (
                <span className={`num ml-2 text-xs ${chip.id === "attention" && n > 0 ? "text-rose-300" : "text-slate-500"}`}>{n}</span>
              ) : null}
            </button>
          );
        })}
      </div>

      <div className="mb-4 flex flex-wrap items-center gap-3">
        <input
          className="field max-w-sm"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search order ID, product or SKU"
          aria-label="Search orders"
        />
        <details className="text-sm">
          <summary className="cursor-pointer text-slate-400 hover:text-white">More filters</summary>
          <div className="card mt-2 grid gap-3 p-4 sm:grid-cols-3">
            <label>
              <span className="label">Daraz status</span>
              <select className="field" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
                <option value="">All</option>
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
              <span className="label">Color Family state</span>
              <select className="field" value={colorStatusFilter} onChange={(e) => setColorStatusFilter(e.target.value)}>
                <option value="">All items</option>
                <option value="present">Color present</option>
                <option value="missing">Missing color</option>
                <option value="ambiguous">Ambiguous color</option>
              </select>
            </label>
            <label>
              <span className="label">Exact color</span>
              <input className="field" value={colorFilter} onChange={(e) => setColorFilter(e.target.value)} placeholder="e.g. Pink" />
            </label>
          </div>
        </details>
      </div>

      {error ? <ErrorState message={error} onRetry={() => void load()} /> : null}
      {loading && orders.length === 0 && !error ? <LoadingBlock rows={5} /> : null}
      {!loading && !error && orders.length === 0 ? (
        <EmptyState
          title={stage ? "No orders in this stage" : "No orders yet"}
          description={stage ? "Try another stage, or sync to fetch new orders." : "Use Sync orders (top right) to fetch Ready to Ship orders from Daraz."}
        />
      ) : null}

      {orders.length > 0 ? (
        <>
          <Table>
            <thead>
              <tr>
                <th className="table-head">Order</th>
                <th className="table-head">Items</th>
                <th className="table-head">Next step</th>
                <th className="table-head">Vendor</th>
                <th className="table-head text-right">Total</th>
                <th className="table-head" />
              </tr>
            </thead>
            <tbody>
              {orders.map((o) => {
                const step = NEXT_STEP[o.fulfilment];
                return (
                  <tr key={o.id} className="transition hover:bg-white/[0.02]">
                    <td className="table-cell">
                      <Link href={`/orders/${o.id}`} className="font-mono text-sm text-white hover:underline">
                        {o.platform_order_id}
                      </Link>
                      <p className="mt-0.5 text-xs text-slate-500">{formatDateTime(o.platform_created_at)}</p>
                    </td>
                    <td className="table-cell">
                      <p className="max-w-xs truncate text-slate-200">{o.first_item_title ?? "—"}</p>
                      <p className="mt-0.5 text-xs text-slate-500">
                        {o.color_values_raw.length ? `Color: ${o.color_values_raw.slice(0, 2).join(", ")}` : "No color"} · {o.total_qty} unit{o.total_qty === 1 ? "" : "s"}
                        {o.items_count > 1 ? ` · ${o.items_count} items` : ""}
                      </p>
                    </td>
                    <td className="table-cell">
                      <Pill tone={step.tone}>{o.fulfilment_label}</Pill>
                      <p className={`mt-1 text-xs ${o.fulfilment === "attention" ? "text-rose-300" : "text-slate-500"}`}>{o.fulfilment_reason ?? step.hint}</p>
                    </td>
                    <td className="table-cell">
                      <div className="flex flex-wrap gap-1">
                        {o.fulfilment_vendors.length === 0 ? <span className="text-xs text-slate-600">not chosen</span> : null}
                        {o.fulfilment_vendors.map((v) => (
                          <VendorBadge key={v.code} code={v.code} isPersonal={v.is_personal} />
                        ))}
                      </div>
                    </td>
                    <td className="table-cell num text-right text-slate-300">{formatMoney(o.total_amount, o.currency)}</td>
                    <td className="table-cell text-right">
                      <Link href={`/orders/${o.id}`} className={o.fulfilment === "sent" || o.fulfilment === "own_stock" ? "button-ghost button-sm" : "button-primary button-sm"}>
                        {o.fulfilment === "to_send" ? "Send" : o.fulfilment === "sent" || o.fulfilment === "own_stock" ? "View" : "Process"}
                      </Link>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
          <Pagination total={total} limit={PAGE_SIZE} offset={offset} onChange={setOffset} />
        </>
      ) : null}
    </>
  );
}
