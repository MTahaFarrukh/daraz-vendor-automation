"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { EntryDialog, LedgerTable, ReverseEntryDialog } from "@/components/ledger-parts";
import { EmptyState, ErrorState, LoadingBlock, PageHeader, Pagination, Stat, VendorBadge } from "@/components/ui";
import { balanceLabel, formatPkr } from "@/lib/finance";
import type { LedgerEntry, VendorStatement } from "@/lib/finance-types";
import { useApi } from "@/lib/use-api";

const LIMIT = 100;

export default function VendorStatementPage() {
  const { id } = useParams<{ id: string }>();
  const [offset, setOffset] = useState(0);
  const { data, error, loading, reload } = useApi<VendorStatement>(`/vendors/${id}/statement?limit=${LIMIT}&offset=${offset}`);
  const [entryOpen, setEntryOpen] = useState(false);
  const [reversing, setReversing] = useState<LedgerEntry | null>(null);

  if (loading && !data) return <LoadingBlock rows={6} />;
  if (error || !data) return <ErrorState message={error ?? "Not found"} onRetry={reload} />;
  const v = data.vendor;
  const label = balanceLabel(v.balance);

  return (
    <>
      <Link href="/vendors" className="text-xs text-accent hover:underline">
        ← All vendors
      </Link>
      <div className="mt-2" />
      <PageHeader
        eyebrow="Vendor statement"
        title={v.name}
        description="Every line below is an append-only ledger entry. Corrections are added as linked reversals, so the history is never rewritten."
        actions={
          <>
            <VendorBadge code={v.code} isPersonal={false} />
            <button type="button" className="button-primary" onClick={() => setEntryOpen(true)}>
              New entry
            </button>
          </>
        }
      />
      <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Balance" value={formatPkr(v.balance)} hint={label.text} tone={label.tone === "owe" ? "warn" : "good"} />
        <Stat label="Accrued" value={formatPkr(v.accrued_total)} hint="From orders and sourcing" />
        <Stat label="Paid" value={formatPkr(v.paid_total)} hint="Payments and settlements" />
        <Stat label="Other adjustments" value={formatPkr(v.adjustments_total)} hint="Manual entries, credits, corrections" />
      </div>
      <p className="num mb-3 text-xs text-slate-500">
        Formula: Balance = Accrued ({formatPkr(v.accrued_total)}) − Paid ({formatPkr(v.paid_total)}) + Adjustments ({formatPkr(v.adjustments_total)}) = {formatPkr(v.balance)}
      </p>
      {data.entries.length === 0 ? (
        <EmptyState title="No entries yet" description="Entries appear when you allocate orders to this vendor or record a payment." />
      ) : (
        <>
          {offset > 0 ? <p className="num mb-2 text-xs text-slate-500">Opening balance for this page: {formatPkr(data.opening_balance)}</p> : null}
          <LedgerTable entries={data.entries} showVendor={false} showBalance onReverse={setReversing} />
          <Pagination total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />
        </>
      )}
      <EntryDialog
        key={entryOpen ? "open" : "closed"}
        open={entryOpen}
        onClose={() => setEntryOpen(false)}
        onDone={reload}
        vendors={[v]}
        allowedTypes={["payment", "settlement", "manual_addition", "manual_deduction", "correction"]}
        defaultType="payment"
        defaultVendorId={v.id}
      />
      <ReverseEntryDialog entry={reversing} onClose={() => setReversing(null)} onDone={reload} />
    </>
  );
}
