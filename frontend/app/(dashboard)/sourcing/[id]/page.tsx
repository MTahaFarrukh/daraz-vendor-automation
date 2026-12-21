"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { ErrorState, Field, LoadingBlock, Notice, PageHeader, Pill } from "@/components/ui";
import { apiFetch, formatDateTime, humanize } from "@/lib/api";
import { formatPkr, isMoneyValid, newRequestId, SOURCING_TONE, toCents } from "@/lib/finance";
import type { SourcingRequest, VendorBalance, WhatsAppMessage } from "@/lib/finance-types";
import { errorMessage, useApi } from "@/lib/use-api";

const MSG_TONE: Record<string, "good" | "warn" | "bad" | "info" | "muted"> = {
  draft: "muted", approved: "info", sending: "warn", sent: "good", dry_run: "info", failed: "bad", unknown: "warn", cancelled: "muted",
};

function WhatsAppStep({ req, reload }: { req: SourcingRequest; reload: () => void }) {
  const wa = req.whatsapp!;
  const active = ["draft", "awaiting_response", "quoted"].includes(req.status);
  const draft = req.messages.find((m) => m.status === "draft" || m.status === "approved" ||
    (m.status === "failed" && m.error_code !== "verified_not_sent"));
  const [reviewed, setReviewed] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);

  async function call(label: string, path: string, body?: object) {
    setBusy(label);
    setErr(null);
    setInfo(null);
    try {
      const out = await apiFetch<WhatsAppMessage>(path, { method: "POST", body: JSON.stringify(body ?? {}) });
      if (label === "send") {
        setInfo(
          out.status === "dry_run" ? "Dry run only: the message was logged but NOT sent to WhatsApp."
          : out.status === "sent" ? "Message sent to the WhatsApp group."
          : `Result: ${humanize(out.status)}. ${out.error_message ?? ""}`,
        );
      }
      setReviewed(false);
      reload();
    } catch (caught) {
      setErr(errorMessage(caught));
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className="card p-5" aria-labelledby="wa-h">
      <h2 id="wa-h" className="text-lg font-semibold text-white">1. Ask on WhatsApp <span className="text-sm font-normal text-slate-500">(optional)</span></h2>
      <p className="mt-1 text-sm text-slate-500">You can also contact vendors yourself and just record their replies in step 2.</p>

      <div className="mt-4 space-y-2">
        {wa.dry_run ? (
          <Notice tone="warning"><strong>Dry-run mode is ON.</strong> Approving a message only logs it. Nothing is sent to WhatsApp until dry-run is switched off in the server configuration.</Notice>
        ) : !wa.can_send_for_real ? (
          <Notice tone="warning">Real sending is on, but the WhatsApp service or the group is not configured. <Link href="/whatsapp" className="underline">Check status</Link>.</Notice>
        ) : (
          <Notice tone="info">Review the draft, then send the approved message to the selected group.</Notice>
        )}
      </div>

      <p className="label mt-5">Message preview</p>
      <pre className="whitespace-pre-wrap rounded-xl rounded-tl-sm border border-emerald-400/20 bg-emerald-400/[0.06] p-4 font-sans text-sm text-emerald-50">{draft?.body ?? wa.preview_body}</pre>

      {active ? (
        <div className="mt-4 space-y-3">
          {!draft ? (
            <button type="button" className="button-ghost" disabled={busy !== null} onClick={() => call("draft", `/sourcing/requests/${req.id}/whatsapp/drafts`, { client_request_id: newRequestId() })}>
              {busy === "draft" ? "Preparing..." : "Prepare this message"}
            </button>
          ) : (
            <>
              <label className="flex items-start gap-2 text-sm text-slate-300">
                <input type="checkbox" className="mt-1" checked={reviewed} onChange={(e) => setReviewed(e.target.checked)} />
                I have read the exact message above and approve {wa.dry_run ? "logging it (dry run)" : "sending it to the WhatsApp group"}.
              </label>
              <div className="flex flex-wrap gap-2">
                <button type="button" className="button-primary" disabled={(!reviewed && draft.status !== "approved") || busy !== null} onClick={() => {
                  const action = draft.status === "approved" ? "send" : "approve";
                  void call(action, `/whatsapp/messages/${draft.id}/${action}`, { expected_body_hash: draft.body_hash, confirm: true });
                }}>
                  {busy ? "Working..." : draft.status !== "approved" ? "Approve draft" : wa.dry_run ? "Run approved preview" : "Send approved message"}
                </button>
                <button type="button" className="button-ghost" disabled={busy !== null} onClick={() => call("cancel", `/whatsapp/messages/${draft.id}/cancel`)}>
                  Discard draft
                </button>
              </div>
              {draft.status === "failed" ? <Notice tone="danger">The last attempt failed: {draft.error_message ?? draft.error_code}. It was not delivered, and you can try again after fixing the cause.</Notice> : null}
            </>
          )}
        </div>
      ) : null}
      {info ? <div className="mt-3"><Notice tone="info">{info}</Notice></div> : null}
      {err ? <div className="mt-3"><Notice tone="danger">{err}</Notice></div> : null}

      {req.messages.length > 0 ? (
        <div className="mt-5 border-t border-line/60 pt-4">
          <p className="label">Message history</p>
          <ul className="space-y-2 text-sm">
            {req.messages.map((m) => (
              <li key={m.id} className="card-flat flex flex-wrap items-center justify-between gap-2 px-3 py-2">
                <span className="flex items-center gap-2"><Pill tone={MSG_TONE[m.status] ?? "muted"}>{humanize(m.status)}</Pill>{m.dry_run ? <span className="text-xs text-slate-500">dry run</span> : null}</span>
                <span className="text-xs text-slate-500">{m.approved_by ? `approved by ${m.approved_by} · ` : ""}{formatDateTime(m.sent_at ?? m.created_at)}</span>
                {m.status === "unknown" || m.status === "sending" ? (
                  <div className="w-full space-y-2 pt-1">
                    <Notice tone="warning">The result is uncertain. Open the WhatsApp group and check whether it arrived, then tell the system. It will never resend on its own.</Notice>
                    <div className="flex gap-2">
                      <button type="button" className="button-ghost button-sm" onClick={() => call("resolve", `/whatsapp/messages/${m.id}/resolve`, { outcome: "sent" })}>It was delivered</button>
                      <button type="button" className="button-ghost button-sm" onClick={() => call("resolve", `/whatsapp/messages/${m.id}/resolve`, { outcome: "not_sent" })}>It was not delivered</button>
                    </div>
                  </div>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}

export default function SourcingDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { data: req, error, loading, reload } = useApi<SourcingRequest>(`/sourcing/requests/${id}`);
  const vendors = useApi<VendorBalance[]>("/vendors");
  const external = (vendors.data ?? []).filter((v) => !v.is_personal && v.active);

  const [rVendor, setRVendor] = useState("");
  const [rLabel, setRLabel] = useState("");
  const [rQty, setRQty] = useState("");
  const [rPrice, setRPrice] = useState("");
  const [rText, setRText] = useState("");
  const [rNote, setRNote] = useState("");
  const [dVendor, setDVendor] = useState("");
  const [dQty, setDQty] = useState("");
  const [dPrice, setDPrice] = useState("");
  const [dNote, setDNote] = useState("");
  const [cReason, setCReason] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  if (loading && !req) return <LoadingBlock rows={6} />;
  if (error || !req) return <ErrorState message={error ?? "Not found"} onRetry={reload} />;
  const active = ["draft", "awaiting_response", "quoted"].includes(req.status);

  async function post(label: string, path: string, body: object, after?: () => void) {
    setBusy(label);
    setErr(null);
    try {
      await apiFetch(path, { method: "POST", body: JSON.stringify(body) });
      after?.();
      reload();
    } catch (caught) {
      setErr(errorMessage(caught));
    } finally {
      setBusy(null);
    }
  }

  const rValid = (rVendor || rLabel.trim()) && /^\d+$/.test(rQty) && (rPrice === "" || isMoneyValid(rPrice));
  const dQtyN = Number(dQty);
  const dValid = dVendor && Number.isInteger(dQtyN) && dQtyN >= 1 && dQtyN <= req.qty_required && isMoneyValid(dPrice);
  const total = dValid ? (toCents(dPrice) * dQtyN) / 100 : 0;

  return (
    <div className="space-y-6">
      <Link href="/sourcing" className="text-xs text-accent hover:underline">← All sourcing requests</Link>
      <PageHeader
        eyebrow="Sourcing request"
        title={req.product.title ?? "Product"}
        description={`Color Family: ${req.product.color_family_raw} · Needs ${req.qty_required} unit(s) · Order ${req.product.platform_order_id}`}
        actions={<><Pill tone={SOURCING_TONE[req.status]}>{humanize(req.status)}</Pill><Link href={`/orders/${req.order_id}`} className="button-ghost button-sm">View order</Link></>}
      />
      {err ? <Notice tone="danger">{err}</Notice> : null}

      {req.shortage_context.pools && req.shortage_context.pools.length > 0 ? (
        <section className="card p-5">
          <h2 className="font-semibold text-white">Why sourcing is needed</h2>
          <p className="mt-1 text-xs text-slate-500">Stock known when this request was created ({formatDateTime(req.shortage_context.checked_at ?? null)}).</p>
          <ul className="mt-3 grid gap-2 text-sm sm:grid-cols-2">
            {req.shortage_context.pools.map((p, i) => (
              <li key={i} className="card-flat flex justify-between px-3 py-2 text-slate-300">
                <span>{p.vendor}{p.personal ? " (personal)" : ""} · {p.source}</span>
                <span className={p.available > 0 ? "text-emerald-300" : "text-rose-300"}>{p.available} available</span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <WhatsAppStep req={req} reload={reload} />

      <section className="card p-5" aria-labelledby="resp-h">
        <h2 id="resp-h" className="text-lg font-semibold text-white">2. Record vendor replies</h2>
        <p className="mt-1 text-sm text-slate-500">Type in what vendors told you. Replies are never read or accepted automatically.</p>
        {req.responses.length > 0 ? (
          <ul className="mt-4 space-y-2">
            {req.responses.map((r) => (
              <li key={r.id} className="card-flat flex flex-wrap items-center justify-between gap-3 px-3 py-2.5 text-sm">
                <div>
                  <p className="text-slate-200">{r.vendor_label}</p>
                  <p className="num text-xs text-slate-500">{r.available_qty} available · {r.unit_vendor_price ? formatPkr(r.unit_vendor_price) : "no price yet"} · {r.channel} · {r.recorded_by}</p>
                  {r.raw_text ? <p className="mt-1 text-xs italic text-slate-500">“{r.raw_text}”</p> : null}
                </div>
                {active && r.vendor_id && r.unit_vendor_price ? (
                  <button type="button" className="button-ghost button-sm" onClick={() => { setDVendor(r.vendor_id!); setDQty(String(Math.min(r.available_qty, req.qty_required))); setDPrice(r.unit_vendor_price!); }}>
                    Use this quote
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
        ) : null}
        {active ? (
          <div className="mt-4 grid gap-4 sm:grid-cols-2">
            <Field label="Vendor"><select className="field" value={rVendor} onChange={(e) => setRVendor(e.target.value)}><option value="">Someone else (type below)</option>{external.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}</select></Field>
            {!rVendor ? <Field label="Who replied?"><input className="field" value={rLabel} maxLength={160} onChange={(e) => setRLabel(e.target.value)} /></Field> : <div />}
            <Field label="Available quantity"><input className="field num" inputMode="numeric" value={rQty} onChange={(e) => setRQty(e.target.value)} /></Field>
            <Field label="Vendor price per piece (Rs)" hint="Leave empty if they have not quoted yet."><input className="field num" inputMode="decimal" value={rPrice} onChange={(e) => setRPrice(e.target.value)} /></Field>
            <div className="sm:col-span-2"><Field label="Paste their reply (optional)"><textarea className="field" rows={2} maxLength={4000} value={rText} onChange={(e) => setRText(e.target.value)} /></Field></div>
            <div className="sm:col-span-2"><Field label="Note (optional)"><input className="field" value={rNote} onChange={(e) => setRNote(e.target.value)} /></Field></div>
            <div className="sm:col-span-2">
              <button type="button" className="button-ghost" disabled={!rValid || busy !== null} onClick={() => post("resp", `/sourcing/requests/${id}/responses`, { vendor_id: rVendor || null, vendor_label: rLabel || null, available_qty: Number(rQty), unit_vendor_price: rPrice || null, raw_text: rText || null, note: rNote || null, channel: "manual" }, () => { setRQty(""); setRPrice(""); setRText(""); setRNote(""); setRLabel(""); })}>
                {busy === "resp" ? "Saving..." : "Save reply"}
              </button>
            </div>
          </div>
        ) : null}
      </section>

      <section className="card p-5" aria-labelledby="dec-h">
        <h2 id="dec-h" className="text-lg font-semibold text-white">3. Final decision</h2>
        {req.status === "decided" && req.chosen_vendor ? (
          <div className="mt-3 space-y-2">
            <Notice tone="success">Decided by {req.decided_by} on {formatDateTime(req.decided_at)}: {req.chosen_qty} unit(s) from <strong>{req.chosen_vendor.name}</strong> at {formatPkr(req.chosen_unit_price)} each = {formatPkr(String((toCents(req.chosen_unit_price) * (req.chosen_qty ?? 0)) / 100))}. This was added to their ledger as a sourcing expense.</Notice>
            <Link href={`/vendors`} className="text-sm text-accent hover:underline">View vendor ledgers</Link>
          </div>
        ) : req.status === "cancelled" ? (
          <p className="mt-3 text-sm text-slate-500">Cancelled: {req.decision_note}</p>
        ) : (
          <div className="mt-4 grid gap-4 sm:grid-cols-3">
            <Field label="Vendor"><select className="field" value={dVendor} onChange={(e) => setDVendor(e.target.value)}><option value="">Choose a vendor</option>{external.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}</select></Field>
            <Field label={`Quantity (max ${req.qty_required})`}><input className="field num" inputMode="numeric" value={dQty} onChange={(e) => setDQty(e.target.value)} /></Field>
            <Field label="Vendor price per piece (Rs)"><input className="field num" inputMode="decimal" value={dPrice} onChange={(e) => setDPrice(e.target.value)} /></Field>
            <div className="sm:col-span-3"><Field label="Note (optional)"><input className="field" value={dNote} onChange={(e) => setDNote(e.target.value)} /></Field></div>
            <div className="sm:col-span-3 space-y-3">
              {dValid ? <p className="num text-sm text-slate-300">{dQtyN} × {formatPkr(dPrice)} = <span className="font-semibold text-white">{formatPkr(String(total))}</span> will be added to what you owe this vendor.</p> : null}
              <button type="button" className="button-primary" disabled={!dValid || busy !== null} onClick={() => post("decide", `/sourcing/requests/${id}/decide`, { vendor_id: dVendor, qty: dQtyN, unit_vendor_price: dPrice.trim(), note: dNote || null })}>
                {busy === "decide" ? "Recording..." : "Confirm decision"}
              </button>
            </div>
          </div>
        )}
        {active ? (
          <div className="mt-6 flex flex-wrap items-end gap-3 border-t border-line/60 pt-4">
            <div className="w-72"><Field label="Cancel this request (reason)"><input className="field" value={cReason} onChange={(e) => setCReason(e.target.value)} /></Field></div>
            <button type="button" className="button-danger" disabled={!cReason.trim() || busy !== null} onClick={() => post("cancel", `/sourcing/requests/${id}/cancel`, { reason: cReason })}>Cancel request</button>
          </div>
        ) : null}
      </section>
    </div>
  );
}
