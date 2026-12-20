"use client";

import Link from "next/link";
import { useMemo, useState } from "react";

import { StockFormula } from "@/components/stock-explainer";
import { ErrorState, Field, LoadingBlock, Modal, Notice, Pill, VendorBadge } from "@/components/ui";
import { apiFetch, formatDateTime, humanize } from "@/lib/api";
import { newRequestId } from "@/lib/finance";
import { previewDecision } from "@/lib/stock";
import type { StockEvent, StockPoolDetail, StockPoolRow } from "@/lib/finance-types";
import { errorMessage, useApi } from "@/lib/use-api";

function EventLine({ e }: { e: StockEvent }) {
  const what =
    e.event_type === "initial_baseline"
      ? `Starting baseline set to ${e.new_accepted_qty}`
      : e.event_type === "manual_adjustment"
        ? `Manual adjustment ${e.adjustment_qty > 0 ? "+" : ""}${e.adjustment_qty}`
        : `Accepted sheet ${e.previous_accepted_qty} → ${e.new_accepted_qty}` +
          (e.reflected_qty ? `, confirmed ${e.reflected_qty} allocated unit(s) were already in the sheet` : "") +
          (e.unexplained_difference ? `, acknowledged unexplained difference ${e.unexplained_difference > 0 ? "+" : ""}${e.unexplained_difference}` : "");
  return (
    <li className="card-flat px-3 py-2 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-slate-200">{what}</span>
        <span className="num text-slate-500">
          available {e.available_before} → {e.available_after}
        </span>
      </div>
      <p className="mt-0.5 text-slate-500">
        {e.actor} · {humanize(e.source)} · sheet read {e.sheet_synced_at ? formatDateTime(e.sheet_synced_at) : "n/a"} · recorded {formatDateTime(e.created_at)}
        {e.note ? ` · “${e.note}”` : ""}
      </p>
    </li>
  );
}

export function ReconcileDialog({ row, onClose, onDone }: { row: StockPoolRow | null; onClose: () => void; onDone: () => void }) {
  const path = row ? `/stock/pools/${row.inventory_item_id}/${row.vendor.id}` : null;
  const { data, error, loading, reload } = useApi<StockPoolDetail>(path);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [ack, setAck] = useState(false);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [requestId] = useState(newRequestId);

  const calc = useMemo(() => {
    if (!data) return null;
    const reflected = data.unreflected_allocations.filter((a) => picked.has(a.id)).reduce((s, a) => s + a.qty, 0);
    const d = previewDecision(
      {
        imported: data.imported_qty,
        accepted: data.accepted_qty,
        allocated: data.allocated_qty,
        reflected: data.reflected_qty,
        adjustments: data.adjustment_qty,
      },
      reflected,
    );
    return { reflected, expectedSheet: d.expectedSheet, unexplained: d.unexplained, availableAfter: d.availableAfter };
  }, [data, picked]);

  async function submit() {
    if (!data) return;
    setBusy(true);
    setErr(null);
    try {
      await apiFetch("/stock/reconcile", {
        method: "POST",
        body: JSON.stringify({
          inventory_item_id: data.inventory_item_id,
          vendor_id: data.vendor.id,
          expected_imported_qty: data.imported_qty,
          accept_imported: true,
          reflected_allocation_ids: [...picked],
          acknowledge_difference: ack,
          note: note.trim() || null,
          client_request_id: requestId,
        }),
      });
      onDone();
      onClose();
    } catch (caught) {
      setErr(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  const canSubmit = data && calc && (data.pending_difference !== 0 || picked.size > 0) && (calc.unexplained === 0 || ack);

  return (
    <Modal open={row !== null} title="Reconcile stock with the spreadsheet" onClose={onClose} wide>
      {loading && !data ? <LoadingBlock rows={4} /> : null}
      {error ? <ErrorState message={error} onRetry={reload} /> : null}
      {data && calc ? (
        <div className="space-y-5">
          <div>
            <p className="font-medium text-white">{data.name}</p>
            <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
              <VendorBadge code={data.vendor.code} isPersonal={data.vendor.is_personal} /> {data.source_name} · {data.variation_text_raw ?? "no variation text"}
            </p>
          </div>

          <div className="grid gap-3 sm:grid-cols-4">
            {[
              ["Sheet says now", data.imported_qty],
              ["You last confirmed", data.accepted_qty],
              ["Reserved (not in sheet)", data.outstanding_qty],
              ["Available now", data.available_qty],
            ].map(([label, value]) => (
              <div key={label as string} className="card-flat p-3">
                <p className="text-[11px] text-slate-500">{label}</p>
                <p className="num mt-1 text-xl font-semibold text-white">{value}</p>
              </div>
            ))}
          </div>
          <StockFormula formula={data.formula} />
          <ul className="space-y-1 text-xs text-slate-400">
            {data.explanation.map((line) => (
              <li key={line}>• {line}</li>
            ))}
          </ul>

          <section>
            <h3 className="text-sm font-semibold text-white">Did the sheet already deduct any of your allocations?</h3>
            {data.unreflected_allocations.length === 0 ? (
              <p className="mt-2 text-sm text-slate-500">No unconfirmed allocations for this pool.</p>
            ) : (
              <>
                <p className="mt-1 text-xs text-slate-500">Tick only the allocations you know the spreadsheet already subtracted. Unticked ones stay reserved.</p>
                <ul className="mt-3 space-y-2">
                  {data.unreflected_allocations.map((a) => (
                    <li key={a.id}>
                      <label className="card-flat flex cursor-pointer items-center gap-3 px-3 py-2 text-sm">
                        <input
                          type="checkbox"
                          checked={picked.has(a.id)}
                          onChange={(e) => {
                            const next = new Set(picked);
                            if (e.target.checked) next.add(a.id);
                            else next.delete(a.id);
                            setPicked(next);
                          }}
                        />
                        <span className="num text-slate-200">{a.qty} unit(s)</span>
                        <Link href={`/orders/${a.order_id}`} className="text-xs text-accent hover:underline" target="_blank">
                          order {a.platform_order_id ?? ""}
                        </Link>
                        <span className="ml-auto text-xs text-slate-500">
                          {a.created_by} · {formatDateTime(a.created_at)}
                        </span>
                      </label>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </section>

          <section className="card-flat p-4">
            <h3 className="text-sm font-semibold text-white">What your decision means</h3>
            <p className="num mt-2 text-sm text-slate-300">
              If the sheet had deducted exactly what you ticked ({calc.reflected}), it should now say <strong>{calc.expectedSheet}</strong>. It says <strong>{data.imported_qty}</strong>
              {calc.unexplained === 0 ? " — they agree." : ` — a difference of ${calc.unexplained > 0 ? "+" : ""}${calc.unexplained}.`}
            </p>
            <p className="num mt-1 text-sm text-slate-300">
              Available after you confirm: <strong className="text-emerald-300">{calc.availableAfter}</strong> (now {data.available_qty}).
            </p>
            {calc.unexplained !== 0 ? (
              <label className="mt-3 flex items-start gap-2 text-sm text-amber-200">
                <input type="checkbox" className="mt-1" checked={ack} onChange={(e) => setAck(e.target.checked)} />
                <span>
                  I understand the sheet differs by {calc.unexplained > 0 ? "+" : ""}
                  {calc.unexplained} from what my allocations explain. This is a real change (restock, damage, correction, sale elsewhere) and I accept it as the new stock figure.
                </span>
              </label>
            ) : null}
          </section>

          <Field label="Note (kept in the audit history)">
            <input className="field" maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. updated the sheet on Friday after stocktake" />
          </Field>
          {err ? <Notice tone="danger">{err}</Notice> : null}
          <div className="flex justify-end gap-2">
            <button type="button" className="button-ghost" onClick={onClose}>
              Decide later
            </button>
            <button type="button" className="button-primary" disabled={busy || !canSubmit} onClick={submit}>
              {busy ? "Recording..." : "Record this decision"}
            </button>
          </div>
          <p className="text-xs text-slate-500">Nothing is released or added until you press the button. The decision is permanent history: it can be followed by a new decision, never edited.</p>

          <section>
            <h3 className="mb-2 text-sm font-semibold text-white">Decision history for this pool</h3>
            {data.events.length === 0 ? <p className="text-sm text-slate-500">No history yet.</p> : <ul className="space-y-2">{data.events.map((e) => <EventLine key={e.id} e={e} />)}</ul>}
          </section>
        </div>
      ) : null}
    </Modal>
  );
}

export function AdjustDialog({ row, onClose, onDone }: { row: StockPoolRow | null; onClose: () => void; onDone: () => void }) {
  const [qty, setQty] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [requestId] = useState(newRequestId);
  const n = Number(qty);
  const valid = Number.isInteger(n) && n !== 0 && Math.abs(n) <= 100000 && note.trim().length >= 3;

  async function submit() {
    if (!row) return;
    setBusy(true);
    setErr(null);
    try {
      await apiFetch("/stock/adjustments", {
        method: "POST",
        body: JSON.stringify({ inventory_item_id: row.inventory_item_id, vendor_id: row.vendor.id, qty: n, note: note.trim(), client_request_id: requestId }),
      });
      setQty("");
      setNote("");
      onDone();
      onClose();
    } catch (caught) {
      setErr(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open={row !== null} title="Adjust stock manually" onClose={onClose}>
      {row ? (
        <div className="space-y-4">
          <Notice tone="info">Use this when the real stock differs from what the system shows (stocktake, damaged goods, found units). It is recorded separately from the spreadsheet and from allocations.</Notice>
          <p className="text-sm text-slate-300">
            {row.name} · <VendorBadge code={row.vendor.code} isPersonal={row.vendor.is_personal} /> · available now <span className="num font-semibold text-white">{row.available_qty}</span>
          </p>
          <Field label="Change (use − to remove)" hint="Example: 2 adds two units, -3 removes three.">
            <input className="field num" inputMode="numeric" value={qty} onChange={(e) => setQty(e.target.value)} />
          </Field>
          {Number.isInteger(n) && n !== 0 ? (
            <p className="num text-sm text-slate-300">
              Available becomes <strong className="text-white">{Math.max(row.available_qty + n, 0)}</strong>
            </p>
          ) : null}
          <Field label="Reason (required)">
            <input className="field" maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
          </Field>
          {err ? <Notice tone="danger">{err}</Notice> : null}
          <div className="flex justify-end gap-2">
            <button type="button" className="button-ghost" onClick={onClose}>
              Cancel
            </button>
            <button type="button" className="button-primary" disabled={busy || !valid} onClick={submit}>
              {busy ? "Saving..." : "Record adjustment"}
            </button>
          </div>
        </div>
      ) : null}
    </Modal>
  );
}

export const STATUS_PILL: Record<StockPoolRow["status"], { tone: "warn" | "info" | "muted" | "good"; label: string }> = {
  sheet_lowered: { tone: "warn", label: "Sheet lowered: confirm" },
  sheet_raised: { tone: "warn", label: "Sheet raised: confirm" },
  reserved_not_in_sheet: { tone: "info", label: "Reserved, not in sheet" },
  in_sync: { tone: "good", label: "In sync" },
};

export function StatusPill({ status }: { status: StockPoolRow["status"] }) {
  const s = STATUS_PILL[status];
  return <Pill tone={s.tone}>{s.label}</Pill>;
}
