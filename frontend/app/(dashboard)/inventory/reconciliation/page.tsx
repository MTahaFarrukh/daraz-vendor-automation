"use client";

import { useState } from "react";

import { AdjustDialog, ReconcileDialog, StatusPill } from "@/components/reconcile-dialog";
import { StockExamples, StockFormula } from "@/components/stock-explainer";
import { EmptyState, ErrorState, LoadingBlock, Notice, PageHeader, Pagination, Stat, Table, VendorBadge } from "@/components/ui";
import type { StockPoolList, StockPoolRow } from "@/lib/finance-types";
import { useApi } from "@/lib/use-api";

const LIMIT = 30;
const VIEWS = [
  { id: "attention", label: "Needs your decision" },
  { id: "reserved", label: "Reserved / adjusted" },
  { id: "all", label: "All pools" },
] as const;

export default function ReconciliationPage() {
  const [view, setView] = useState<(typeof VIEWS)[number]["id"]>("attention");
  const [source, setSource] = useState("");
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const params = new URLSearchParams({ view, limit: String(LIMIT), offset: String(offset) });
  if (source) params.set("source", source);
  if (query) params.set("q", query);
  const { data, error, loading, reload } = useApi<StockPoolList>(`/stock/pools?${params.toString()}`);
  const [deciding, setDeciding] = useState<StockPoolRow | null>(null);
  const [adjusting, setAdjusting] = useState<StockPoolRow | null>(null);

  return (
    <>
      <PageHeader
        eyebrow="Stock & money"
        title="Stock reconciliation"
        description="Your spreadsheet is updated by hand, at any time. This page keeps the spreadsheet quantity and this system's own reservations separate, and lets you decide what each spreadsheet change means. Nothing is released or added automatically."
      />

      <details className="card mb-6 p-5" open={view === "attention" && (data?.total ?? 0) === 0 ? false : undefined}>
        <summary className="cursor-pointer text-sm font-semibold text-white">Why can “Available” differ from the spreadsheet quantity?</summary>
        <div className="mt-4 space-y-4">
          <p className="text-sm text-slate-400">
            Each stock pool (one product row × one owner: <VendorBadge code="EVO" isPersonal={false} /> <VendorBadge code="SARLZ" isPersonal={false} /> <VendorBadge code="MTF" isPersonal />) tracks the sheet figure, your confirmation of it, your allocations and manual adjustments separately:
          </p>
          <StockFormula formula="lower of (sheet, last confirmed)  +  adjustments  −  reserved (allocated but not confirmed as already in the sheet)  =  available" />
          <StockExamples />
        </div>
      </details>

      {data ? (
        <div className="mb-6 grid gap-4 sm:grid-cols-3">
          <Stat label="Pools needing your decision" value={data.summary.pools_needing_decision} tone={data.summary.pools_needing_decision ? "warn" : "good"} hint="The sheet changed since you last confirmed it" />
          <Stat label="Pools with reservations not in the sheet" value={data.summary.pools_with_unreflected_reservations} hint="Allocated here, sheet not known to include them" />
          <Stat label="Units reserved, not in sheet" value={data.summary.units_reserved_not_in_sheet} />
        </div>
      ) : null}

      <div className="mb-4 flex flex-wrap items-center gap-3">
        <div className="inline-flex rounded-lg border border-line p-0.5" role="tablist">
          {VIEWS.map((v) => (
            <button
              key={v.id}
              type="button"
              role="tab"
              aria-selected={view === v.id}
              onClick={() => {
                setView(v.id);
                setOffset(0);
              }}
              className={`rounded-md px-3 py-1.5 text-sm ${view === v.id ? "bg-accent/20 text-white" : "text-slate-400 hover:text-white"}`}
            >
              {v.label}
            </button>
          ))}
        </div>
        <select className="field w-auto" aria-label="Source" value={source} onChange={(e) => { setSource(e.target.value); setOffset(0); }}>
          <option value="">All sources</option>
          <option value="sarlz">SARLZ sheet</option>
          <option value="evo_mtf">EVO &amp; MTF sheet</option>
        </select>
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); setQuery(q.trim()); setOffset(0); }}>
          <input className="field" placeholder="Search product" value={q} onChange={(e) => setQ(e.target.value)} maxLength={100} />
          <button type="submit" className="button-ghost">Search</button>
        </form>
      </div>

      {loading && !data ? <LoadingBlock rows={5} /> : null}
      {error ? <ErrorState message={error} onRetry={reload} /> : null}
      {data && data.items.length === 0 ? (
        <EmptyState
          title={view === "attention" ? "Nothing needs a decision" : "No pools match"}
          description={view === "attention" ? "Every spreadsheet quantity matches what you last confirmed. When you edit a sheet and sync, changed pools appear here." : undefined}
        />
      ) : null}
      {data && data.items.length > 0 ? (
        <>
          <Table>
            <thead>
              <tr>
                <th className="table-head">Product</th>
                <th className="table-head">Pool</th>
                <th className="table-head text-right">Sheet now</th>
                <th className="table-head text-right">Confirmed</th>
                <th className="table-head text-right">Reserved</th>
                <th className="table-head text-right">Adjust.</th>
                <th className="table-head text-right">Available</th>
                <th className="table-head">Status</th>
                <th className="table-head" />
              </tr>
            </thead>
            <tbody>
              {data.items.map((r) => (
                <tr key={`${r.inventory_item_id}-${r.vendor.id}`}>
                  <td className="table-cell">
                    <p className="text-slate-200">{r.name}</p>
                    <p className="text-xs text-slate-500">{r.source_name} · {r.variation_text_raw ?? "no variation"}</p>
                    <details className="mt-1.5 text-xs">
                      <summary className="cursor-pointer text-accent">Why is available {r.available_qty}?</summary>
                      <div className="mt-2 space-y-1.5">
                        <StockFormula formula={r.formula} />
                        <ul className="space-y-1 text-slate-400">{r.explanation.map((l) => <li key={l}>• {l}</li>)}</ul>
                      </div>
                    </details>
                  </td>
                  <td className="table-cell"><VendorBadge code={r.vendor.code} isPersonal={r.vendor.is_personal} /></td>
                  <td className="table-cell num text-right">{r.imported_qty}</td>
                  <td className="table-cell num text-right text-slate-400">{r.accepted_qty}{r.pending_difference !== 0 ? <span className="block text-xs text-amber-300">{r.pending_difference > 0 ? "+" : ""}{r.pending_difference} pending</span> : null}</td>
                  <td className="table-cell num text-right">{r.outstanding_qty}</td>
                  <td className="table-cell num text-right">{r.adjustment_qty ? `${r.adjustment_qty > 0 ? "+" : ""}${r.adjustment_qty}` : "0"}</td>
                  <td className="table-cell num text-right font-semibold text-white">{r.available_qty}</td>
                  <td className="table-cell"><StatusPill status={r.status} /></td>
                  <td className="table-cell">
                    <div className="flex justify-end gap-2">
                      <button type="button" className={r.needs_decision ? "button-primary button-sm" : "button-ghost button-sm"} onClick={() => setDeciding(r)}>
                        {r.needs_decision ? "Review" : "Details"}
                      </button>
                      <button type="button" className="button-ghost button-sm" onClick={() => setAdjusting(r)}>Adjust</button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </Table>
          <Pagination total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />
        </>
      ) : null}

      <div className="mt-6"><Notice tone="info">Syncing Google Sheets only refreshes the “Sheet now” column. It never changes reservations, confirmations or adjustments, and running it twice changes nothing.</Notice></div>

      {deciding ? <ReconcileDialog key={deciding.inventory_item_id + deciding.vendor.id} row={deciding} onClose={() => setDeciding(null)} onDone={reload} /> : null}
      {adjusting ? <AdjustDialog key={adjusting.inventory_item_id + adjusting.vendor.id} row={adjusting} onClose={() => setAdjusting(null)} onDone={reload} /> : null}
    </>
  );
}
