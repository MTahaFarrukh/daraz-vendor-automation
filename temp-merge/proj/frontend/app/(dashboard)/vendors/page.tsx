"use client";

import Link from "next/link";
import { useState } from "react";

import { EmptyState, ErrorState, Field, LoadingBlock, Modal, Notice, PageHeader, Pill, Stat, Table, VendorBadge } from "@/components/ui";
import { apiFetch } from "@/lib/api";
import { balanceLabel, formatPkr } from "@/lib/finance";
import type { LedgerSummary } from "@/lib/finance-types";
import { errorMessage, useApi } from "@/lib/use-api";

export default function VendorsPage() {
  const { data, error, loading, reload } = useApi<LedgerSummary>("/ledger/summary");
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function create() {
    setBusy(true);
    setErr(null);
    try {
      await apiFetch("/vendors", { method: "POST", body: JSON.stringify({ name }) });
      setName("");
      setOpen(false);
      reload();
    } catch (caught) {
      setErr(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader
        eyebrow="Stock & money"
        title="Vendors & payables"
        description="What you owe each external vendor, built from order allocations, payments and adjustments. Each vendor has a separate ledger."
        actions={
          <button type="button" className="button-primary" onClick={() => setOpen(true)}>
            Add vendor
          </button>
        }
      />
      {loading && !data ? <LoadingBlock rows={4} /> : null}
      {error ? <ErrorState message={error} onRetry={reload} /> : null}
      {data ? (
        <>
          <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label="Total payable now" value={formatPkr(data.total_payable)} hint="Accrued minus paid and adjustments" tone={Number(data.total_payable) > 0 ? "warn" : "good"} />
            <Stat label="Accrued from orders" value={formatPkr(data.total_accrued)} hint="Order payables + sourcing expenses" />
            <Stat label="Paid to vendors" value={formatPkr(data.total_paid)} hint="Payments and settlements" />
            <Stat label="Sourcing expenses" value={formatPkr(data.sourcing_expenses)} hint="Manually sourced stock" />
          </div>
          {data.vendors.length === 0 ? (
            <EmptyState title="No vendors" />
          ) : (
            <Table>
              <thead>
                <tr>
                  <th className="table-head">Vendor</th>
                  <th className="table-head text-right">Accrued</th>
                  <th className="table-head text-right">Paid</th>
                  <th className="table-head text-right">Adjustments</th>
                  <th className="table-head text-right">Balance</th>
                  <th className="table-head" />
                </tr>
              </thead>
              <tbody>
                {data.vendors.map((v) => {
                  const label = balanceLabel(v.balance);
                  return (
                    <tr key={v.id} className={!v.active ? "opacity-50" : ""}>
                      <td className="table-cell">
                        <div className="flex items-center gap-2">
                          <VendorBadge code={v.code} isPersonal={v.is_personal} />
                          <span className="text-slate-200">{v.name}</span>
                          {!v.active ? <Pill tone="muted">inactive</Pill> : null}
                        </div>
                      </td>
                      {v.is_personal ? (
                        <td className="table-cell text-sm text-emerald-300/80" colSpan={4}>
                          Personal stock. It never creates a payable, so there is no ledger.
                        </td>
                      ) : (
                        <>
                          <td className="table-cell num text-right">{formatPkr(v.accrued_total)}</td>
                          <td className="table-cell num text-right">{formatPkr(v.paid_total)}</td>
                          <td className="table-cell num text-right">{formatPkr(v.adjustments_total)}</td>
                          <td className="table-cell text-right">
                            <p className="num font-semibold text-white">{formatPkr(v.balance)}</p>
                            <p className={`text-xs ${label.tone === "owe" ? "text-amber-300" : label.tone === "advance" ? "text-sky-300" : "text-emerald-300"}`}>{label.text}</p>
                          </td>
                        </>
                      )}
                      <td className="table-cell text-right">
                        {!v.is_personal ? (
                          <Link href={`/vendors/${v.id}`} className="button-ghost button-sm">
                            Statement
                          </Link>
                        ) : null}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </Table>
          )}
        </>
      ) : null}

      <Modal open={open} title="Add vendor" onClose={() => setOpen(false)}>
        <div className="space-y-4">
          <Notice tone="info">Use this for a vendor you source from occasionally. They get their own separate ledger.</Notice>
          <Field label="Vendor name">
            <input className="field" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
          </Field>
          {err ? <Notice tone="danger">{err}</Notice> : null}
          <div className="flex justify-end gap-2">
            <button type="button" className="button-ghost" onClick={() => setOpen(false)}>
              Cancel
            </button>
            <button type="button" className="button-primary" disabled={busy || name.trim().length < 2} onClick={create}>
              {busy ? "Adding..." : "Add vendor"}
            </button>
          </div>
        </div>
      </Modal>
    </>
  );
}
