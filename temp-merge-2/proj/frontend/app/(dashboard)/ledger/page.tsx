"use client";

import { useState } from "react";

import { EntryDialog, LedgerTable, ReverseEntryDialog } from "@/components/ledger-parts";
import { EmptyState, ErrorState, LoadingBlock, PageHeader, Pagination } from "@/components/ui";
import { LEDGER_TYPE_LABEL } from "@/lib/finance";
import type { LedgerEntry, LedgerList, LedgerSummary } from "@/lib/finance-types";
import { useApi } from "@/lib/use-api";

const LIMIT = 50;

export default function LedgerPage() {
  const [vendorId, setVendorId] = useState("");
  const [type, setType] = useState("");
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const summary = useApi<LedgerSummary>("/ledger/summary");
  const params = new URLSearchParams({ limit: String(LIMIT), offset: String(offset) });
  if (vendorId) params.set("vendor_id", vendorId);
  if (type) params.set("entry_type", type);
  if (query) params.set("q", query);
  const list = useApi<LedgerList>(`/ledger/entries?${params.toString()}`);
  const [open, setOpen] = useState(false);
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
        title="Ledger / Hisaab"
        description="The complete, append-only record of everything that affects what you owe vendors. Add or remove amounts by posting a new entry; mistakes are reversed with a linked entry, never edited."
        actions={
          <button type="button" className="button-primary" onClick={() => setOpen(true)}>
            New entry
          </button>
        }
      />
      <div className="mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <select className="field" aria-label="Vendor" value={vendorId} onChange={(e) => { setVendorId(e.target.value); setOffset(0); }}>
          <option value="">All vendors</option>
          {external.map((v) => (
            <option key={v.id} value={v.id}>{v.name}</option>
          ))}
        </select>
        <select className="field" aria-label="Entry type" value={type} onChange={(e) => { setType(e.target.value); setOffset(0); }}>
          <option value="">All entry types</option>
          {Object.entries(LEDGER_TYPE_LABEL).map(([k, label]) => (
            <option key={k} value={k}>{label}</option>
          ))}
        </select>
        <form className="flex gap-2 lg:col-span-2" onSubmit={(e) => { e.preventDefault(); setQuery(q.trim()); setOffset(0); }}>
          <input className="field" placeholder="Search description or reference" value={q} onChange={(e) => setQ(e.target.value)} maxLength={100} />
          <button type="submit" className="button-ghost">Search</button>
        </form>
      </div>

      {list.loading && !list.data ? <LoadingBlock rows={5} /> : null}
      {list.error ? <ErrorState message={list.error} onRetry={list.reload} /> : null}
      {list.data && list.data.items.length === 0 ? <EmptyState title="No ledger entries" description="Entries appear when you allocate orders to a vendor or record a payment." /> : null}
      {list.data && list.data.items.length > 0 ? (
        <>
          <LedgerTable entries={list.data.items} onReverse={setReversing} />
          <Pagination total={list.data.total} limit={LIMIT} offset={offset} onChange={setOffset} />
        </>
      ) : null}

      {summary.data && open ? (
        <EntryDialog
          open
          onClose={() => setOpen(false)}
          onDone={reloadAll}
          vendors={summary.data.vendors}
          allowedTypes={["manual_addition", "manual_deduction", "payment", "settlement", "correction"]}
          defaultType="manual_addition"
          defaultVendorId={vendorId || undefined}
        />
      ) : null}
      <ReverseEntryDialog entry={reversing} onClose={() => setReversing(null)} onDone={reloadAll} />
    </>
  );
}
