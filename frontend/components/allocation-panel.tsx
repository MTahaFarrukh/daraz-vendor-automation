"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";

import { EmptyState, ErrorState, Field, LoadingBlock, Modal, Notice, Pill, VendorBadge } from "@/components/ui";
import { ApiError, apiFetch, formatDateTime } from "@/lib/api";
import { formatPkr, newRequestId, shortageFor, toCents } from "@/lib/finance";
import type { Allocation, AllocationCandidate, AllocationOptions, StockPool } from "@/lib/finance-types";
import { errorMessage, useApi } from "@/lib/use-api";

interface ItemRef {
  id: string;
  title: string;
  color_family_raw: string | null;
  qty: number;
  allocated_qty: number;
}

/* ----------------------------------------------------------- allocate dialog */
function PoolRow({
  candidate,
  pool,
  remaining,
  onDone,
  itemId,
}: {
  candidate: AllocationCandidate;
  pool: StockPool;
  remaining: number;
  itemId: string;
  onDone: () => void;
}) {
  const [qty, setQty] = useState(String(Math.max(Math.min(remaining, pool.available_qty), 1)));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [requestId] = useState(newRequestId);
  const n = Number(qty);
  const valid = Number.isInteger(n) && n >= 1 && n <= remaining && n <= pool.available_qty;
  const short = shortageFor(n, pool.available_qty);

  async function allocate() {
    setBusy(true);
    setErr(null);
    try {
      await apiFetch("/allocations", {
        method: "POST",
        body: JSON.stringify({
          order_item_id: itemId,
          inventory_item_id: candidate.inventory_item_id,
          vendor_id: pool.vendor_id,
          qty: n,
          client_request_id: requestId,
        }),
      });
      onDone();
    } catch (caught) {
      setErr(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={`rounded-lg border p-3 ${pool.is_personal ? "border-dashed border-emerald-400/40 bg-emerald-400/[0.04]" : "border-line bg-raised/40"}`}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <VendorBadge code={pool.vendor_code} isPersonal={pool.is_personal} />
        <dl className="num flex flex-wrap gap-5 text-xs text-slate-400">
          <div>
            <dt>Sheet says</dt>
            <dd className="text-sm text-slate-200">{pool.imported_qty}</dd>
          </div>
          <div>
            <dt>Reserved</dt>
            <dd className="text-sm text-slate-200">{pool.outstanding_qty}</dd>
          </div>
          {pool.adjustment_qty !== 0 ? (
            <div>
              <dt>Adjustments</dt>
              <dd className="text-sm text-slate-200">{pool.adjustment_qty > 0 ? "+" : ""}{pool.adjustment_qty}</dd>
            </div>
          ) : null}
          <div>
            <dt>Available</dt>
            <dd className={`text-sm font-semibold ${pool.available_qty > 0 ? "text-emerald-300" : "text-rose-300"}`}>{pool.available_qty}</dd>
          </div>
          <div>
            <dt>Vendor price</dt>
            <dd className="text-sm text-slate-200">{pool.is_personal ? "n/a" : formatPkr(pool.unit_vendor_price)}</dd>
          </div>
        </dl>
      </div>

      <p className="mt-2 text-xs text-slate-500">
        {pool.is_personal
          ? "Personal stock: no payable is created."
          : pool.unit_vendor_price
            ? `Payable for ${valid ? n : remaining} unit(s): ${formatPkr((toCents(pool.unit_vendor_price) * (valid ? n : remaining)) / 100)}.`
            : "A positive Vendor Price is required."}
      </p>

      {pool.pending_difference !== 0 ? (
        <p className="mt-2 text-xs text-amber-300">
          The sheet changed by {pool.pending_difference > 0 ? "+" : ""}{pool.pending_difference} since you last confirmed it.{" "}
          <Link href="/inventory/reconciliation" className="underline">Reconcile</Link>
        </p>
      ) : null}
      <details className="mt-2 text-xs">
        <summary className="cursor-pointer text-accent">Why is available {pool.available_qty}{pool.available_qty !== pool.imported_qty ? ` and not ${pool.imported_qty}` : ""}?</summary>
        <div className="mt-2 space-y-1.5">
          <p className="num rounded-md bg-ink/60 px-2.5 py-1.5 font-mono text-sky-200">{pool.formula}</p>
          <ul className="space-y-1 text-slate-400">
            {pool.explanation.map((line) => (
              <li key={line}>• {line}</li>
            ))}
          </ul>
        </div>
      </details>

      {!pool.eligible && pool.blockers.length > 0 ? (
        <ul className="mt-2 space-y-1">
          {pool.blockers.map((b) => (
            <li key={b} className="text-xs text-amber-300">
              • {b}
            </li>
          ))}
        </ul>
      ) : null}

      <div className="mt-3 flex flex-wrap items-end gap-3">
        <div className="w-24">
          <label className="label" htmlFor={`qty-${pool.vendor_id}-${candidate.inventory_item_id}`}>
            Quantity
          </label>
          <input
            id={`qty-${pool.vendor_id}-${candidate.inventory_item_id}`}
            className="field num"
            inputMode="numeric"
            value={qty}
            onChange={(e) => setQty(e.target.value)}
          />
        </div>
        <button type="button" className="button-primary" disabled={busy || !valid || !pool.can_allocate_partial} onClick={allocate}>
          {busy ? "Allocating..." : `Allocate ${valid ? n : ""} from ${pool.vendor_code}`}
        </button>
        {valid && short > 0 ? <Pill tone="bad">Short by {short}</Pill> : null}
      </div>
      {err ? (
        <div className="mt-3">
          <Notice tone="danger">{err}</Notice>
        </div>
      ) : null}
    </div>
  );
}

function AllocateDialog({ item, open, onClose, onChanged }: { item: ItemRef; open: boolean; onClose: () => void; onChanged: () => void }) {
  const path = open ? `/order-items/${item.id}/allocation-options` : null;
  const { data, error, loading, reload } = useApi<AllocationOptions>(path);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [confirmErr, setConfirmErr] = useState<string | null>(null);

  async function confirmMatch(inventoryItemId: string) {
    setConfirming(inventoryItemId);
    setConfirmErr(null);
    try {
      await apiFetch("/allocations/confirm-match", {
        method: "POST",
        body: JSON.stringify({ order_item_id: item.id, inventory_item_id: inventoryItemId }),
      });
      reload();
    } catch (caught) {
      setConfirmErr(errorMessage(caught));
    } finally {
      setConfirming(null);
    }
  }

  const done = () => {
    onChanged();
    onClose();
  };

  return (
    <Modal open={open} title="Allocate stock" onClose={onClose} wide>
      <div className="mb-4 rounded-lg border border-line bg-raised/40 p-3 text-sm">
        <p className="font-medium text-slate-100">{item.title}</p>
        <p className="mt-1 text-xs text-slate-400">
          Color Family: <span className="font-semibold text-slate-200">{item.color_family_raw ?? "missing"}</span> · Ordered {item.qty} · Allocated {item.allocated_qty} · Remaining{" "}
          <span className="font-semibold text-slate-200">{item.qty - item.allocated_qty}</span>
        </p>
      </div>
      <Notice tone="info">Nothing is allocated automatically. Pick the stock pool and confirm. The Vendor Price is frozen at the moment you confirm.</Notice>

      {loading && !data ? <div className="mt-4"><LoadingBlock rows={3} /></div> : null}
      {error ? <div className="mt-4"><ErrorState message={error} onRetry={reload} /></div> : null}
      {confirmErr ? <div className="mt-4"><Notice tone="danger">{confirmErr}</Notice></div> : null}

      {data && data.remaining_qty === 0 ? (
        <div className="mt-4"><Notice tone="success">This item is fully allocated.</Notice></div>
      ) : null}
      {data && data.candidates.length === 0 ? (
        <div className="mt-4">
          <EmptyState title="No matching inventory found" description="No inventory row matches this product and color. You can source it from another vendor instead." />
        </div>
      ) : null}

      <div className="mt-4 space-y-4">
        {data?.candidates.map((c) => (
          <section key={c.inventory_item_id} className="card-flat p-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <p className="text-sm font-medium text-slate-100">{c.name}</p>
                <p className="mt-0.5 text-xs text-slate-500">
                  {c.source_name} · {c.variation_text_raw ?? "no variation text"} · Colors: {c.color_values_raw.join(", ") || "none listed"}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <Pill tone={c.confidence >= 0.8 ? "good" : c.confidence >= 0.5 ? "warn" : "muted"}>{Math.round(c.confidence * 100)}% match</Pill>
                {c.match_confirmed ? <Pill tone="good">Match confirmed</Pill> : <Pill tone="warn">Not confirmed</Pill>}
              </div>
            </div>

            <ul className="mt-2 space-y-0.5 text-xs text-slate-400">
              {c.reasons.map((r) => (
                <li key={r}>• {r}</li>
              ))}
            </ul>

            {!c.match_confirmed ? (
              <div className="mt-3 flex flex-wrap items-center gap-3">
                <button type="button" className="button-ghost button-sm" disabled={confirming !== null} onClick={() => confirmMatch(c.inventory_item_id)}>
                  {confirming === c.inventory_item_id ? "Confirming..." : "Confirm this is the same product"}
                </button>
                <span className="text-xs text-slate-500">Required once per source. Recorded in the audit log and used to improve future suggestions.</span>
              </div>
            ) : null}

            <div className="mt-3 space-y-2">
              {c.pools.map((p) => (
                <PoolRow key={p.vendor_id} candidate={c} pool={p} remaining={data.remaining_qty} itemId={item.id} onDone={done} />
              ))}
            </div>
          </section>
        ))}
      </div>
    </Modal>
  );
}

/* ------------------------------------------------------------ reverse dialog */
function ReverseDialog({ allocation, onClose, onChanged }: { allocation: Allocation | null; onClose: () => void; onChanged: () => void }) {
  const [type, setType] = useState("admin_correction");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function submit() {
    if (!allocation) return;
    setBusy(true);
    setErr(null);
    try {
      await apiFetch(`/allocations/${allocation.id}/reverse`, {
        method: "POST",
        body: JSON.stringify({ reversal_type: type, reason }),
      });
      setReason("");
      onChanged();
      onClose();
    } catch (caught) {
      setErr(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open={allocation !== null} title="Reverse allocation" onClose={onClose}>
      {allocation ? (
        <div className="space-y-4">
          <Notice tone="warning">
            This releases {allocation.qty} unit(s) back to stock
            {allocation.is_personal ? "." : ` and posts a linked reversal of ${formatPkr(allocation.payable_amount)} to ${allocation.vendor.name}'s ledger. History is kept, nothing is deleted.`}
          </Notice>
          <Field label="Why is it being reversed?">
            <select className="field" value={type} onChange={(e) => setType(e.target.value)}>
              <option value="admin_correction">Wrong allocation (admin correction)</option>
              <option value="cancellation">Order cancelled</option>
              <option value="return">Order returned</option>
            </select>
          </Field>
          <Field label="Reason (required)">
            <textarea className="field" rows={3} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={2000} />
          </Field>
          {err ? <Notice tone="danger">{err}</Notice> : null}
          <div className="flex justify-end gap-2">
            <button type="button" className="button-ghost" onClick={onClose}>
              Keep allocation
            </button>
            <button type="button" className="button-danger" disabled={busy || reason.trim().length === 0} onClick={submit}>
              {busy ? "Reversing..." : "Reverse allocation"}
            </button>
          </div>
        </div>
      ) : null}
    </Modal>
  );
}

/* ---------------------------------------------------------- sourcing dialog */
function SourcingDialog({ item, open, onClose }: { item: ItemRef; open: boolean; onClose: () => void }) {
  const remaining = item.qty - item.allocated_qty;
  const [qty, setQty] = useState(String(Math.max(remaining, 1)));
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function submit() {
    setBusy(true);
    setErr(null);
    try {
      const created = await apiFetch<{ id: string }>("/sourcing/requests", {
        method: "POST",
        body: JSON.stringify({ order_item_id: item.id, qty_required: Number(qty), notes: notes || null }),
      });
      window.location.href = `/sourcing/${created.id}`;
    } catch (caught) {
      setErr(errorMessage(caught));
      setBusy(false);
    }
  }

  return (
    <Modal open={open} title="Source from another vendor" onClose={onClose}>
      <div className="space-y-4">
        <Notice tone="info">
          Creates a sourcing request. Nothing is sent to WhatsApp until you preview and approve the message on the next screen.
        </Notice>
        <p className="text-sm text-slate-300">
          {item.title} · <span className="font-semibold">{item.color_family_raw ?? "missing color"}</span>
        </p>
        <Field label={`Quantity needed (up to ${remaining})`}>
          <input className="field num" inputMode="numeric" value={qty} onChange={(e) => setQty(e.target.value)} />
        </Field>
        <Field label="Note for the vendor (optional)">
          <textarea className="field" rows={2} maxLength={500} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
        {err ? <Notice tone="danger">{err}</Notice> : null}
        <div className="flex justify-end gap-2">
          <button type="button" className="button-ghost" onClick={onClose}>
            Cancel
          </button>
          <button type="button" className="button-primary" disabled={busy || !(Number(qty) >= 1 && Number(qty) <= remaining)} onClick={submit}>
            {busy ? "Creating..." : "Create sourcing request"}
          </button>
        </div>
      </div>
    </Modal>
  );
}


/* ------------------------------------------------------- one-click allocation */
interface QuickChoice {
  key: string;
  candidate: AllocationCandidate;
  pool: StockPool;
  ready: boolean;
  needsConfirm: boolean;
}

function QuickAllocate({
  item,
  onChanged,
  onSource,
  onMore,
}: {
  item: ItemRef;
  onChanged: () => void;
  onSource: () => void;
  onMore: () => void;
}) {
  const remaining = item.qty - item.allocated_qty;
  const { data, loading, reload } = useApi<AllocationOptions>(remaining > 0 ? `/order-items/${item.id}/allocation-options` : null);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [ids] = useState<Record<string, string>>({});

  useEffect(() => {
    reload();
  }, [item.allocated_qty, reload]);

  if (remaining <= 0) return null;
  if (loading && !data) return <p className="mt-3 text-xs text-slate-500">Checking stock sources...</p>;

  const choices: QuickChoice[] = [];
  for (const c of data?.candidates ?? []) {
    const trusted = c.match_confirmed || (c.confidence >= 0.8 && c.confidence_breakdown?.color_exact_match === true && c.confidence_breakdown?.variation_compatible === true);
    for (const p of c.pools) {
      const others = p.blockers.filter((b) => !b.startsWith("No confirmed match"));
      choices.push({ key: `${c.inventory_item_id}:${p.vendor_id}`, candidate: c, pool: p, ready: trusted && others.length === 0, needsConfirm: !c.match_confirmed });
    }
  }
  const ready = choices.filter((c) => c.ready);

  async function run(choice: QuickChoice) {
    setBusy(choice.key);
    setErr(null);
    try {
      if (choice.needsConfirm) {
        await apiFetch("/allocations/confirm-match", {
          method: "POST",
          body: JSON.stringify({ order_item_id: item.id, inventory_item_id: choice.candidate.inventory_item_id }),
        });
      }
      ids[choice.key] = ids[choice.key] ?? newRequestId();
      await apiFetch("/allocations", {
        method: "POST",
        body: JSON.stringify({
          order_item_id: item.id,
          inventory_item_id: choice.candidate.inventory_item_id,
          vendor_id: choice.pool.vendor_id,
          qty: remaining,
          client_request_id: ids[choice.key],
        }),
      });
      onChanged();
      reload();
    } catch (caught) {
      setErr(errorMessage(caught));
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="mt-4">
      <p className="label">Take {remaining} unit{remaining === 1 ? "" : "s"} from</p>
      {ready.length > 0 ? (
        <div className="flex flex-wrap gap-2">
          {ready.map((choice) => (
            <button
              key={choice.key}
              type="button"
              disabled={busy !== null}
              onClick={() => void run(choice)}
              className={`group rounded-xl border px-3 py-2 text-left transition hover:border-accent/70 hover:bg-accent/10 disabled:opacity-60 ${
                choice.pool.is_personal ? "border-dashed border-emerald-400/50" : "border-line"
              }`}
            >
              <span className="flex items-center gap-2">
                <VendorBadge code={choice.pool.vendor_code} isPersonal={choice.pool.is_personal} />
                <span className="text-sm font-medium text-white">{busy === choice.key ? "Allocating..." : "Allocate"}</span>
              </span>
              <span className="num mt-1 block text-xs text-slate-400">
                {choice.pool.available_qty} available ·{" "}
                {choice.pool.is_personal ? "no payable" : `${formatPkr(choice.pool.unit_vendor_price)} each = ${formatPkr(choice.pool.payable_preview)}`}
              </span>
              {choice.needsConfirm ? <span className="mt-0.5 block text-xs text-sky-300">Also confirms: {choice.candidate.name}</span> : null}
            </button>
          ))}
        </div>
      ) : (
        <p className="text-sm text-amber-300">No stock source can cover all {remaining} unit(s) automatically.</p>
      )}
      <div className="mt-2 flex flex-wrap gap-4 text-xs">
        <button type="button" className="text-accent hover:underline" onClick={onMore}>
          See all options and why
        </button>
        <button type="button" className="text-accent hover:underline" onClick={onSource}>
          Not in stock? Source from another vendor
        </button>
      </div>
      {err ? <div className="mt-3"><Notice tone="danger">{err}</Notice></div> : null}
    </div>
  );
}

/* ------------------------------------------------------------- item panel */
export function ItemAllocation({ item, onChanged }: { item: ItemRef; onChanged: () => void }) {
  const [allocOpen, setAllocOpen] = useState(false);
  const [sourceOpen, setSourceOpen] = useState(false);
  const [reversing, setReversing] = useState<Allocation | null>(null);
  const { data: allocations, reload } = useApi<Allocation[]>(`/order-items/${item.id}/allocations`);

  const changed = useCallback(() => {
    reload();
    onChanged();
  }, [reload, onChanged]);

  useEffect(() => {
    reload();
  }, [item.allocated_qty, reload]);

  const confirmed = useMemo(() => (allocations ?? []).filter((a) => a.status === "confirmed"), [allocations]);
  const reversed = useMemo(() => (allocations ?? []).filter((a) => a.status === "reversed"), [allocations]);
  const colorMissing = !item.color_family_raw;

  return (
    <div className="mt-4 border-t border-line/60 pt-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="h-2 w-40 overflow-hidden rounded-full bg-white/10" role="progressbar" aria-valuemin={0} aria-valuemax={item.qty} aria-valuenow={item.allocated_qty} aria-label="Allocated quantity">
            <div className="h-full bg-accent" style={{ width: `${Math.min((item.allocated_qty / Math.max(item.qty, 1)) * 100, 100)}%` }} />
          </div>
          <span className="num text-xs text-slate-400">
            {item.allocated_qty} of {item.qty} allocated
          </span>
        </div>
      </div>
      {colorMissing ? (
        <p className="mt-2 text-xs text-amber-300">The Daraz Color Family is missing or ambiguous. Resolve it in <Link href="/matching/review" className="underline">Matching review</Link> before allocating. The system never guesses a color.</p>
      ) : null}

      {confirmed.length > 0 ? (
        <ul className="mt-3 space-y-2">
          {confirmed.map((a) => (
            <li key={a.id} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line/70 bg-raised/30 px-3 py-2 text-sm">
              <div className="flex flex-wrap items-center gap-3">
                <VendorBadge code={a.vendor.code} isPersonal={a.is_personal} />
                <span className="num text-slate-200">{a.qty} unit(s)</span>
                <span className="text-xs text-slate-500">{a.kind === "sourced" ? "Sourced" : "From inventory"}</span>
                <span className="num text-xs text-slate-400">{a.is_personal ? "no payable" : `${formatPkr(a.unit_vendor_price)} each = ${formatPkr(a.payable_amount)}`}</span>
              </div>
              <div className="flex items-center gap-3">
                <span className="text-xs text-slate-500">
                  {a.created_by} · {formatDateTime(a.created_at)}
                </span>
                <button type="button" className="button-ghost button-sm" onClick={() => setReversing(a)}>
                  Reverse
                </button>
              </div>
            </li>
          ))}
        </ul>
      ) : null}
      {reversed.length > 0 ? (
        <details className="mt-3 text-xs text-slate-500">
          <summary className="cursor-pointer">{reversed.length} reversed allocation(s)</summary>
          <ul className="mt-2 space-y-1">
            {reversed.map((a) => (
              <li key={a.id}>
                {a.vendor.code} · {a.qty} unit(s) · {a.reversal_type} · {a.reversal_reason} ({a.reversed_by}, {formatDateTime(a.reversed_at)})
              </li>
            ))}
          </ul>
        </details>
      ) : null}

      {!colorMissing ? <QuickAllocate item={item} onChanged={changed} onSource={() => setSourceOpen(true)} onMore={() => setAllocOpen(true)} /> : null}

      <AllocateDialog item={item} open={allocOpen} onClose={() => setAllocOpen(false)} onChanged={changed} />
      <SourcingDialog item={item} open={sourceOpen} onClose={() => setSourceOpen(false)} />
      <ReverseDialog allocation={reversing} onClose={() => setReversing(null)} onChanged={changed} />
    </div>
  );
}

export { ApiError };
