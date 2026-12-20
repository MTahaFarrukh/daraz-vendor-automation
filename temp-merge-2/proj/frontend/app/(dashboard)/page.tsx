"use client";

import Link from "next/link";

import { EmptyState, ErrorState, LoadingBlock, PageHeader, Pill, Stat, VendorBadge } from "@/components/ui";
import { formatDateTime, humanize } from "@/lib/api";
import { balanceLabel, formatPkr, toCents } from "@/lib/finance";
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

  const f = data.fulfilment;
  const toProcess = f.to_allocate + f.attention + f.sourcing;
  const otherTasks = [
    { n: data.stock_pools_needing_decision, label: "stock quantities changed in a sheet and need your decision", href: "/inventory/reconciliation" },
    { n: data.open_matching_reviews, label: "products need matching to inventory", href: "/matching/review" },
    { n: data.open_sourcing_requests, label: "sourcing requests are open", href: "/sourcing" },
  ].filter((t) => t.n > 0);
  const external = data.vendor_balances.filter((v) => !v.is_personal);
  const errors = data.integration_alerts.filter((a) => a.severity === "error").length;

  return (
    <>
      <PageHeader
        eyebrow="Today"
        title="Dashboard"
        description={
          toProcess === 0 && f.to_send === 0
            ? "Nothing is waiting for you."
            : `${toProcess} order${toProcess === 1 ? "" : "s"} still need${toProcess === 1 ? "s" : ""} processing and ${f.to_send} ${f.to_send === 1 ? "is" : "are"} ready to send to a vendor.`
        }
        actions={
          <Link href="/orders" className="button-primary">
            Process orders
          </Link>
        }
      />

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Needs attention" value={f.attention} tone={f.attention ? "bad" : "good"} hint="Orders you must look at" href="/orders?fulfilment=attention" />
        <Stat label="To allocate" value={f.to_allocate} tone={f.to_allocate ? "warn" : "good"} hint="Choose where each item comes from" href="/orders?fulfilment=to_allocate" />
        <Stat label="Ready to send" value={f.to_send} tone={f.to_send ? "warn" : "good"} hint="Allocated, not yet sent to the vendor" href="/orders?fulfilment=to_send" />
        <Stat label="Sent to vendors" value={f.sent} hint={`${f.own_stock} more use your own stock`} href="/orders?fulfilment=sent" />
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <section className="card p-5 lg:col-span-2" aria-labelledby="attn-h">
          <h2 id="attn-h" className="mb-4 font-semibold text-white">
            Needs your attention
          </h2>
          {data.attention_orders.length === 0 && data.failed_messages.length === 0 && otherTasks.length === 0 ? (
            <EmptyState title="All clear" description="No order needs manual attention and no WhatsApp message has failed." />
          ) : (
            <ul className="space-y-2">
              {data.attention_orders.map((o) => (
                <li key={o.id}>
                  <Link href={`/orders/${o.id}`} className="card-flat flex flex-wrap items-center justify-between gap-2 px-3 py-2.5 text-sm transition hover:border-accent/50">
                    <span className="text-slate-200">
                      Order <span className="font-mono">{o.platform_order_id}</span>
                    </span>
                    <span className="text-xs text-amber-300">{o.reason}</span>
                  </Link>
                </li>
              ))}
              {data.failed_messages.map((m) => (
                <li key={m.id}>
                  <Link
                    href={m.order_id ? `/orders/${m.order_id}` : m.sourcing_request_id ? `/sourcing/${m.sourcing_request_id}` : "/whatsapp"}
                    className="card-flat flex flex-wrap items-center justify-between gap-2 px-3 py-2.5 text-sm transition hover:border-accent/50"
                  >
                    <span className="text-slate-200">
                      WhatsApp message {humanize(m.status)} <span className="text-xs text-slate-500">· {formatDateTime(m.created_at)}</span>
                    </span>
                    <Pill tone={m.status === "failed" ? "bad" : "warn"}>{m.error_message ?? "Check the group"}</Pill>
                  </Link>
                </li>
              ))}
              {otherTasks.map((t) => (
                <li key={t.label}>
                  <Link href={t.href} className="card-flat flex items-center justify-between gap-2 px-3 py-2.5 text-sm text-slate-300 transition hover:border-accent/50">
                    <span>{t.label}</span>
                    <Pill tone="warn">{t.n}</Pill>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </section>

        <div className="space-y-6">
          <section className="card p-5" aria-labelledby="bal-h">
            <div className="mb-4 flex items-center justify-between">
              <h2 id="bal-h" className="font-semibold text-white">
                Vendor balances
              </h2>
              <Link href="/vendors" className="text-xs text-accent hover:underline">
                Open hisaab
              </Link>
            </div>
            {external.length === 0 ? (
              <p className="text-sm text-slate-500">No vendors yet.</p>
            ) : (
              <ul className="space-y-3">
                {external.map((v) => {
                  const label = balanceLabel(v.balance);
                  return (
                    <li key={v.code} className="flex items-center justify-between gap-3 text-sm">
                      <VendorBadge code={v.code} isPersonal={false} />
                      <span className="text-right">
                        <span className="num block font-medium text-white">{formatPkr(v.balance)}</span>
                        <span className={`text-xs ${label.tone === "owe" ? "text-amber-300" : label.tone === "advance" ? "text-sky-300" : "text-emerald-300"}`}>{label.text}</span>
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
            <p className="num mt-4 border-t border-line/60 pt-3 text-xs text-slate-500">Total owed: {formatPkr(String(external.reduce((sum, v) => sum + toCents(v.balance), 0) / 100))}</p>
          </section>

          <section className="card p-5" aria-labelledby="int-h">
            <h2 id="int-h" className="mb-3 font-semibold text-white">
              Connections
            </h2>
            {data.integration_alerts.length === 0 ? (
              <p className="flex items-center gap-2 text-sm text-emerald-300">
                <span className="h-2 w-2 rounded-full bg-emerald-400" aria-hidden="true" /> Daraz, Google Sheets and WhatsApp look healthy
              </p>
            ) : (
              <ul className="space-y-2">
                {data.integration_alerts.map((a, i) => (
                  <li key={i}>
                    <Link href={a.href} className="flex items-start gap-2 text-sm transition hover:underline">
                      <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${a.severity === "error" ? "bg-rose-400" : "bg-amber-400"}`} aria-hidden="true" />
                      <span className="text-slate-300">
                        <span className="font-medium text-slate-100">{a.area}:</span> {a.message}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
            {errors > 0 ? <p className="mt-3 text-xs text-rose-300">{errors} connection problem{errors === 1 ? "" : "s"} to fix</p> : null}
          </section>
        </div>
      </div>
    </>
  );
}
