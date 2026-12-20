"use client";

import Link from "next/link";

import { HBars, SegmentBar, Sparkline } from "@/components/charts";
import { EmptyState, ErrorState, LoadingBlock, PageHeader, Pill, Stat, VendorBadge } from "@/components/ui";
import { formatDateTime, humanize } from "@/lib/api";
import { formatPkr, toCents } from "@/lib/finance";
import type { DashboardSummary } from "@/lib/finance-types";
import { useApi } from "@/lib/use-api";

export default function DashboardPage() {
  const { data, error, loading, reload } = useApi<DashboardSummary>("/dashboard/summary");

  if (loading && !data) {
    return (
      <>
        <PageHeader eyebrow="Overview" title="Dashboard" />
        <LoadingBlock rows={6} />
      </>
    );
  }
  if (error || !data) return <ErrorState message={error ?? "No data"} onRetry={reload} />;

  const a = data.allocation_state;
  const attention = [
    { n: data.stock_pools_needing_decision, label: "stock pools where the sheet changed and needs your decision", href: "/inventory/reconciliation" },
    { n: data.open_matching_reviews, label: "matches waiting for your review", href: "/matching/review" },
    { n: a.unallocated + a.partial, label: "order items still to allocate", href: "/orders" },
    { n: data.open_sourcing_requests, label: "open sourcing requests", href: "/sourcing" },
    { n: data.uncertain_whatsapp_messages, label: "WhatsApp messages with an uncertain result", href: "/integrations/whatsapp" },
    { n: a.over_allocated, label: "items allocated beyond the ordered quantity", href: "/orders" },
  ].filter((row) => row.n > 0);

  const external = data.vendor_balances.filter((v) => !v.is_personal);
  const vendorColor = (code: string) => (code === "EVO" ? "#38bdf8" : code === "SARLZ" ? "#a78bfa" : "#64748b");
  const week = data.orders_per_day.reduce((s, d) => s + d.orders, 0);

  return (
    <>
      <PageHeader
        eyebrow="Overview"
        title="Dashboard"
        description="Live figures from your orders, allocations and vendor ledger."
        actions={
          <Link href="/orders" className="button-primary">
            Go to orders
          </Link>
        }
      />

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Orders in system" value={data.orders_total} hint={`${data.order_items_total} items`} href="/orders" />
        <Stat
          label="Awaiting allocation"
          value={a.unallocated + a.partial}
          tone={a.unallocated + a.partial > 0 ? "warn" : "good"}
          hint={`${a.allocated} fully allocated`}
          href="/orders"
        />
        <Stat
          label="Total payable to vendors"
          value={formatPkr(data.total_payable)}
          hint="EVO + SARLZ + other vendors (not MTF)"
          href="/vendors"
        />
        <Stat
          label="Open matching reviews"
          value={data.open_matching_reviews}
          tone={data.open_matching_reviews > 0 ? "warn" : "good"}
          href="/matching/review"
        />
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <section className="card p-5 lg:col-span-2" aria-labelledby="orders-chart">
          <div className="flex items-baseline justify-between">
            <h2 id="orders-chart" className="font-semibold text-white">
              Orders received, last 14 days
            </h2>
            <span className="num text-xs text-slate-500">{week} total</span>
          </div>
          <div className="mt-4">
            <Sparkline points={data.orders_per_day.map((d) => ({ label: d.date, value: d.orders }))} height={90} />
          </div>
          <div className="mt-1 flex justify-between text-[11px] text-slate-600">
            <span>{data.orders_per_day[0]?.date}</span>
            <span>{data.orders_per_day.at(-1)?.date}</span>
          </div>
        </section>

        <section className="card p-5" aria-labelledby="alloc-state">
          <h2 id="alloc-state" className="mb-4 font-semibold text-white">
            Allocation status
          </h2>
          <SegmentBar
            segments={[
              { label: "Allocated", value: a.allocated, color: "#34d399" },
              { label: "Partial", value: a.partial, color: "#fbbf24" },
              { label: "Not allocated", value: a.unallocated, color: "#64748b" },
              { label: "Over-allocated", value: a.over_allocated, color: "#fb7185" },
            ]}
          />
        </section>
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <section className="card p-5" aria-labelledby="attention">
          <h2 id="attention" className="mb-4 font-semibold text-white">
            Needs your attention
          </h2>
          {attention.length === 0 ? (
            <p className="text-sm text-slate-500">Nothing is waiting for you.</p>
          ) : (
            <ul className="space-y-2">
              {attention.map((row) => (
                <li key={row.label}>
                  <Link href={row.href} className="card-flat flex items-center justify-between px-3 py-2.5 text-sm text-slate-300 transition hover:border-accent/50">
                    <span>{row.label}</span>
                    <Pill tone="warn">{row.n}</Pill>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="card p-5" aria-labelledby="payables">
          <div className="mb-4 flex items-center justify-between">
            <h2 id="payables" className="font-semibold text-white">
              Vendor payables
            </h2>
            <Link href="/vendors" className="text-xs text-accent hover:underline">
              Open
            </Link>
          </div>
          {external.length === 0 || external.every((v) => toCents(v.balance) === 0) ? (
            <p className="text-sm text-slate-500">No outstanding balances.</p>
          ) : (
            <HBars
              rows={external.map((v) => ({
                label: v.name,
                value: toCents(v.balance) / 100,
                color: vendorColor(v.code),
              }))}
              format={(n) => formatPkr(n)}
            />
          )}
          <div className="mt-5 border-t border-line/60 pt-4 text-xs text-slate-500">
            <VendorBadge code="MTF" isPersonal /> is personal stock and never creates a payable.
          </div>
        </section>

        <section className="card p-5" aria-labelledby="sources">
          <h2 id="sources" className="mb-4 font-semibold text-white">
            Data freshness
          </h2>
          <ul className="space-y-3 text-sm">
            {data.inventory_sources.map((s) => (
              <li key={s.key} className="flex items-start justify-between gap-3">
                <div>
                  <p className="text-slate-200">{s.name}</p>
                  <p className="num text-xs text-slate-500">{s.items} items</p>
                </div>
                <span className="text-right text-xs text-slate-400">
                  {s.last_success_at ? formatDateTime(s.last_success_at) : <Pill tone="warn">Never synced</Pill>}
                </span>
              </li>
            ))}
            <li className="flex items-start justify-between gap-3 border-t border-line/60 pt-3">
              <p className="text-slate-200">Daraz orders</p>
              {data.last_daraz_sync ? (
                <span className="text-right text-xs text-slate-400">
                  {formatDateTime(data.last_daraz_sync.at)}
                  <br />
                  <Pill tone={data.last_daraz_sync.status === "succeeded" ? "good" : "bad"}>{humanize(data.last_daraz_sync.status)}</Pill>
                </span>
              ) : (
                <Pill tone="warn">Never synced</Pill>
              )}
            </li>
          </ul>
        </section>
      </div>

      <section className="card mt-6 p-5" aria-labelledby="activity">
        <h2 id="activity" className="mb-4 font-semibold text-white">
          Recent activity
        </h2>
        {data.recent_activity.length === 0 ? (
          <EmptyState title="No activity yet" description="Actions you take (allocations, payments, confirmations) are recorded here." />
        ) : (
          <ul className="divide-y divide-line/50 text-sm">
            {data.recent_activity.map((row, i) => (
              <li key={i} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
                <span className="text-slate-300">{humanize(row.action.replace(/\./g, " "))}</span>
                <span className="text-xs text-slate-500">
                  {row.actor ?? "system"} · {formatDateTime(row.at)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
