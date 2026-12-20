"use client";

import { useState } from "react";

import { EntryDialog, LedgerTable, ReverseEntryDialog, type ManualType } from "@/components/ledger-parts";
import { EmptyState, ErrorState, LoadingBlock, PageHeader, Pagination, Stat } from "@/components/ui";
import { formatPkr } from "@/lib/finance";
import type { LedgerEntry, LedgerList, LedgerSummary } from "@/lib/finance-types";
import { useApi } from "@/lib/use-api";

const LIMIT = 25;

export default function PaymentsPage() {
  const [kind, setKind] = useState<"payment" | "settlement">("payment");
  const [vendorId, setVendorId] = useState("");
  const [offset, setOffset] = useState(0);
  const summary = useApi<LedgerSummary>("/ledger/summary");
  const list = useApi<LedgerList>(`/ledger/entries?entry_type=${kind}&limit=${LIMIT}&offset=${offset}${vendorId ? `&vendor_id=${vendorId}` : ""}`);
  const [dialog, setDialog] = useState<ManualType | null>(null);
  const [reversing, setReversing] = useState<LedgerEntry | null>(null);
  const reloadAll = () => {
    summary.reload();
    list.reload();
  };
  const external = summary.data?.vendors.filter((v) => !v.is_personal) ?? [];

  return (
    <>
      <PageHeader
        eyebrow="Stock & money"
        title="Payments & settlements"
        description="Record money you paid to vendors. A settlement is a payment that closes out an agreed balance."
        actions={
          <>
            <button type="button" className="button-primary" onClick={() => setDialog("payment")}>
              Record payment
            </button>
            <button type="button" className="button-ghost" onClick={() => setDialog("settlement")}>
              Record settlement
            </button>
          </>
        }
      />
      {summary.data ? (
        <div className="mb-6 grid gap-4 sm:grid-cols-3">
          <Stat label="Total paid so far" value={formatPkr(summary.data.total_paid)} />
          <Stat label="Still payable" value={formatPkr(summary.data.total_payable)} tone={Number(summary.data.total_payable) > 0 ? "warn" : "good"} />
          <Stat label="Vendors with a balance" value={external.filter((v) => Number(v.balance) !== 0).length} />
        </div>
      ) : null}

      <div className="mb-4 flex flex-wrap items-center gap-3">
        <div className="inline-flex rounded-lg border border-line p-0.5" role="tablist">
          {(["payment", "settlement"] as const).map((k) => (
            <button
              key={k}
              type="button"
              role="tab"
              aria-selected={kind === k}
              onClick={() => {
                setKind(k);
                setOffset(0);
              }}
              className={`rounded-md px-4 py-1.5 text-sm ${kind === k ? "bg-accent/20 text-white" : "text-slate-400 hover:text-white"}`}
            >
              {k === "payment" ? "Payments" : "Settlements"}
            </button>
          ))}
        </div>
        <select
          className="field w-auto"
          aria-label="Filter by vendor"
          value={vendorId}
          onChange={(e) => {
            setVendorId(e.target.value);
            setOffset(0);
          }}
        >
          <option value="">All vendors</option>
          {external.map((v) => (
            <option key={v.id} value={v.id}>
              {v.name}
            </option>
          ))}
        </select>
      </div>

      {list.loading && !list.data ? <LoadingBlock rows={4} /> : null}
      {list.error ? <ErrorState message={list.error} onRetry={list.reload} /> : null}
      {list.data && list.data.items.length === 0 ? <EmptyState title={`No ${kind}s recorded`} description="Use the buttons above to record one." /> : null}
      {list.data && list.data.items.length > 0 ? (
        <>
          <LedgerTable entries={list.data.items} onReverse={setReversing} />
          <Pagination total={list.data.total} limit={LIMIT} offset={offset} onChange={setOffset} />
        </>
      ) : null}

      {summary.data && dialog ? (
        <EntryDialog
          key={dialog}
          open
          onClose={() => setDialog(null)}
          onDone={reloadAll}
          vendors={summary.data.vendors}
          allowedTypes={["payment", "settlement"]}
          defaultType={dialog}
          defaultVendorId={vendorId || undefined}
        />
      ) : null}
      <ReverseEntryDialog entry={reversing} onClose={() => setReversing(null)} onDone={reloadAll} />
    </>
  );
}
