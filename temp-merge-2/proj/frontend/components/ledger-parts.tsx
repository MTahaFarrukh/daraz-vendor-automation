"use client";

import Link from "next/link";
import { useState } from "react";

import { Field, Modal, Notice, Pill, Table, VendorBadge } from "@/components/ui";
import { apiFetch, formatDateTime } from "@/lib/api";
import { formatPkr, isMoneyValid, LEDGER_TYPE_LABEL, newRequestId, toCents } from "@/lib/finance";
import type { LedgerEntry, VendorBalance } from "@/lib/finance-types";
import { errorMessage } from "@/lib/use-api";

export type ManualType = "manual_addition" | "manual_deduction" | "payment" | "settlement" | "correction";

const TYPE_INFO: Record<ManualType, { label: string; help: string; sign: 1 | -1 | 0 }> = {
  payment: { label: "Payment to vendor", help: "You paid the vendor. Reduces what you owe.", sign: -1 },
  settlement: { label: "Settlement", help: "A payment that closes out a period or agreed balance. Reduces what you owe.", sign: -1 },
  manual_addition: { label: "Add to hisaab", help: "Something you owe the vendor that is not from an order. Increases what you owe.", sign: 1 },
  manual_deduction: { label: "Deduct from hisaab", help: "A discount, adjustment or amount the vendor owes back. Reduces what you owe.", sign: -1 },
  correction: { label: "Correction", help: "Fix a past mistake. You choose whether it increases or decreases the balance.", sign: 0 },
};

export function EntryDialog({
  open,
  onClose,
  onDone,
  vendors,
  allowedTypes,
  defaultType,
  defaultVendorId,
}: {
  open: boolean;
  onClose: () => void;
  onDone: () => void;
  vendors: VendorBalance[];
  allowedTypes: ManualType[];
  defaultType: ManualType;
  defaultVendorId?: string;
}) {
  const external = vendors.filter((v) => !v.is_personal && v.active);
  const [vendorId, setVendorId] = useState(defaultVendorId ?? external[0]?.id ?? "");
  const [type, setType] = useState<ManualType>(defaultType);
  const [direction, setDirection] = useState<"increase" | "decrease">("decrease");
  const [amount, setAmount] = useState("");
  const [description, setDescription] = useState("");
  const [reference, setReference] = useState("");
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [requestId, setRequestId] = useState(newRequestId);

  const vendor = external.find((v) => v.id === vendorId);
  const info = TYPE_INFO[type];
  const sign = info.sign === 0 ? (direction === "increase" ? 1 : -1) : info.sign;
  const valid = isMoneyValid(amount) && description.trim().length > 0 && vendor !== undefined;
  const after = vendor && isMoneyValid(amount) ? toCents(vendor.balance) + sign * toCents(amount) : null;

  async function submit() {
    setBusy(true);
    setErr(null);
    try {
      await apiFetch("/ledger/entries", {
        method: "POST",
        body: JSON.stringify({
          vendor_id: vendorId,
          entry_type: type,
          amount: amount.trim(),
          direction: type === "correction" ? direction : undefined,
          description: description.trim(),
          reference: reference.trim() || undefined,
          effective_date: date,
          client_request_id: requestId,
        }),
      });
      setAmount("");
      setDescription("");
      setReference("");
      setRequestId(newRequestId());
      onDone();
      onClose();
    } catch (caught) {
      setErr(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open={open} title="New ledger entry" onClose={onClose}>
      <div className="space-y-4">
        <Field label="Vendor" hint="Personal stock (MTF) is not listed: it can never have a ledger.">
          <select className="field" value={vendorId} onChange={(e) => setVendorId(e.target.value)}>
            {external.map((v) => (
              <option key={v.id} value={v.id}>
                {v.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Entry type" hint={info.help}>
          <select className="field" value={type} onChange={(e) => setType(e.target.value as ManualType)}>
            {allowedTypes.map((t) => (
              <option key={t} value={t}>
                {TYPE_INFO[t].label}
              </option>
            ))}
          </select>
        </Field>
        {type === "correction" ? (
          <Field label="Direction">
            <select className="field" value={direction} onChange={(e) => setDirection(e.target.value as "increase" | "decrease")}>
              <option value="increase">Increase what I owe</option>
              <option value="decrease">Decrease what I owe</option>
            </select>
          </Field>
        ) : null}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Amount (Rs)" hint="Enter a positive number. The sign follows the entry type.">
            <input className="field num" inputMode="decimal" placeholder="0.00" value={amount} onChange={(e) => setAmount(e.target.value)} />
          </Field>
          <Field label="Date">
            <input className="field" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
          </Field>
        </div>
        <Field label="Description (required)">
          <input className="field" maxLength={500} value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
        <Field label="Reference (bank transfer no., receipt...)">
          <input className="field" maxLength={120} value={reference} onChange={(e) => setReference(e.target.value)} />
        </Field>

        {vendor && after !== null ? (
          <div className="card-flat p-3 text-sm">
            <p className="text-xs text-slate-500">What this does</p>
            <p className="num mt-1 text-slate-300">
              {vendor.name} balance {formatPkr(vendor.balance)} {sign > 0 ? "+" : "−"} {formatPkr(amount)} ={" "}
              <span className="font-semibold text-white">{formatPkr(String(after / 100))}</span>
            </p>
            {after < 0 ? <p className="mt-1 text-xs text-amber-300">This leaves the vendor in advance (you will have overpaid).</p> : null}
          </div>
        ) : null}
        {err ? <Notice tone="danger">{err}</Notice> : null}
        <div className="flex justify-end gap-2">
          <button type="button" className="button-ghost" onClick={onClose}>
            Cancel
          </button>
          <button type="button" className="button-primary" disabled={busy || !valid} onClick={submit}>
            {busy ? "Saving..." : "Record entry"}
          </button>
        </div>
      </div>
    </Modal>
  );
}

export function ReverseEntryDialog({ entry, onClose, onDone }: { entry: LedgerEntry | null; onClose: () => void; onDone: () => void }) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function submit() {
    if (!entry) return;
    setBusy(true);
    setErr(null);
    try {
      await apiFetch(`/ledger/entries/${entry.id}/reverse`, { method: "POST", body: JSON.stringify({ reason }) });
      setReason("");
      onDone();
      onClose();
    } catch (caught) {
      setErr(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open={entry !== null} title="Reverse ledger entry" onClose={onClose}>
      {entry ? (
        <div className="space-y-4">
          <Notice tone="warning">
            The original entry is never edited or deleted. A new line of {formatPkr(String(-toCents(entry.amount) / 100))} is added, linked to it, and both stay in the history.
          </Notice>
          <p className="text-sm text-slate-300">
            {LEDGER_TYPE_LABEL[entry.entry_type]} · {entry.vendor.name} · <span className="num">{formatPkr(entry.amount)}</span>
          </p>
          <Field label="Reason (required)">
            <textarea className="field" rows={3} maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} />
          </Field>
          {err ? <Notice tone="danger">{err}</Notice> : null}
          <div className="flex justify-end gap-2">
            <button type="button" className="button-ghost" onClick={onClose}>
              Cancel
            </button>
            <button type="button" className="button-danger" disabled={busy || !reason.trim()} onClick={submit}>
              {busy ? "Reversing..." : "Reverse entry"}
            </button>
          </div>
        </div>
      ) : null}
    </Modal>
  );
}

export function LedgerTable({
  entries,
  showVendor = true,
  showBalance = false,
  onReverse,
}: {
  entries: LedgerEntry[];
  showVendor?: boolean;
  showBalance?: boolean;
  onReverse?: (entry: LedgerEntry) => void;
}) {
  return (
    <Table>
      <thead>
        <tr>
          <th className="table-head">Date</th>
          {showVendor ? <th className="table-head">Vendor</th> : null}
          <th className="table-head">Type</th>
          <th className="table-head">Description</th>
          <th className="table-head text-right">Amount</th>
          {showBalance ? <th className="table-head text-right">Balance</th> : null}
          <th className="table-head">By</th>
          {onReverse ? <th className="table-head" /> : null}
        </tr>
      </thead>
      <tbody>
        {entries.map((e) => {
          const isReversal = e.reverses_entry_id !== null;
          return (
            <tr key={e.id} className={e.is_reversed ? "opacity-60" : ""}>
              <td className="table-cell num whitespace-nowrap text-xs text-slate-400">{e.effective_date}</td>
              {showVendor ? (
                <td className="table-cell">
                  <VendorBadge code={e.vendor.code} isPersonal={false} />
                </td>
              ) : null}
              <td className="table-cell whitespace-nowrap">
                {LEDGER_TYPE_LABEL[e.entry_type] ?? e.entry_type}
                {e.is_reversed ? <span className="ml-2"><Pill tone="muted">reversed</Pill></span> : null}
                {isReversal ? <span className="ml-2"><Pill tone="info">reversal</Pill></span> : null}
              </td>
              <td className="table-cell max-w-sm text-xs text-slate-400">
                {e.description}
                {e.reference ? <span className="ml-1 text-slate-500">· Ref {e.reference}</span> : null}
                {e.order_id ? (
                  <Link href={`/orders/${e.order_id}`} className="ml-2 text-accent hover:underline">
                    order
                  </Link>
                ) : null}
              </td>
              <td className={`table-cell num text-right font-medium ${e.amount.startsWith("-") ? "text-emerald-300" : "text-slate-100"}`}>{formatPkr(e.amount)}</td>
              {showBalance ? <td className="table-cell num text-right text-slate-300">{formatPkr(e.running_balance)}</td> : null}
              <td className="table-cell whitespace-nowrap text-xs text-slate-500" title={formatDateTime(e.created_at)}>
                {e.created_by}
              </td>
              {onReverse ? (
                <td className="table-cell text-right">
                  {!e.is_reversed && !isReversal ? (
                    <button type="button" className="button-ghost button-sm" onClick={() => onReverse(e)}>
                      Reverse
                    </button>
                  ) : null}
                </td>
              ) : null}
            </tr>
          );
        })}
      </tbody>
    </Table>
  );
}
