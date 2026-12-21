"use client";

import Link from "next/link";
import { useState } from "react";

import { ErrorState, LoadingBlock, Notice, Pill, VendorBadge } from "@/components/ui";
import { apiFetch } from "@/lib/api";
import { newRequestId } from "@/lib/finance";
import type { DispatchAllocation, DispatchOverview, WhatsAppMessage, WhatsAppStatus } from "@/lib/finance-types";
import { errorMessage, useApi } from "@/lib/use-api";

const STATE: Record<DispatchAllocation["state"], { tone: "good" | "warn" | "bad" | "info" | "muted"; label: string }> = {
  to_send: { tone: "info", label: "Not sent yet" },
  drafted: { tone: "info", label: "Prepared, not sent" },
  failed: { tone: "bad", label: "Failed: not delivered" },
  sent: { tone: "good", label: "Sent" },
  uncertain: { tone: "warn", label: "Result uncertain" },
};

export function DispatchCard({ orderId, version, onChanged }: { orderId: string; version: number; onChanged: () => void }) {
  // `version` changes whenever allocations change, which re-fetches what is left to send.
  const { data, error, loading, reload } = useApi<DispatchOverview>(`/orders/${orderId}/dispatch?v=${version}`);
  const live = useApi<WhatsAppStatus>(`/whatsapp/status?v=${version}`);
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ tone: "info" | "success" | "warning" | "danger"; text: string } | null>(null);

  if (loading && !data) return <LoadingBlock rows={2} />;
  if (error || !data) return <ErrorState message={error ?? "Could not load"} onRetry={reload} />;
  if (data.vendors.length === 0 && data.own_stock.length === 0) {
    return (
      <section className="card p-5">
        <h2 className="text-lg font-semibold text-white">Send to vendor</h2>
        <p className="mt-2 text-sm text-slate-500">Allocate the items above first. Items taken from an external vendor can then be sent to them on WhatsApp.</p>
      </section>
    );
  }

  async function send(vendorId: string, hash: string) {
    setBusy(vendorId);
    setNotice(null);
    try {
      // One click = approval of exactly the text shown: the draft is bound to the previewed hash.
      const draft = await apiFetch<WhatsAppMessage>(`/orders/${orderId}/dispatch/${vendorId}/drafts`, {
        method: "POST",
        body: JSON.stringify({ expected_body_hash: hash, client_request_id: newRequestId() }),
      });
      const result = await apiFetch<WhatsAppMessage>(`/whatsapp/messages/${draft.id}/send`, {
        method: "POST",
        body: JSON.stringify({ expected_body_hash: draft.body_hash, confirm: true }),
      });
      if (result.status === "sent") setNotice({ tone: "success", text: "Sent to the WhatsApp group." });
      else if (result.status === "dry_run") setNotice({ tone: "warning", text: "Dry run only: the message was logged but NOT sent to WhatsApp." });
      else if (result.status === "failed") setNotice({ tone: "danger", text: `Not delivered: ${result.error_message ?? "the send failed"}. Nothing reached the group, so you can try again.` });
      else setNotice({ tone: "warning", text: "The result is uncertain. Check the group in WhatsApp (use “Check delivery” below) before sending again." });
    } catch (caught) {
      setNotice({ tone: "danger", text: errorMessage(caught) });
    } finally {
      setBusy(null);
      reload();
      onChanged();
    }
  }

  async function post(label: string, path: string, body?: object) {
    setBusy(label);
    setNotice(null);
    try {
      const out = await apiFetch<WhatsAppMessage & { check_result?: string }>(path, { method: "POST", body: JSON.stringify(body ?? {}) });
      if (out.check_result) setNotice({ tone: out.status === "sent" ? "success" : "warning", text: out.check_result });
    } catch (caught) {
      setNotice({ tone: "danger", text: errorMessage(caught) });
    } finally {
      setBusy(null);
      reload();
      onChanged();
    }
  }

  const wa = data.whatsapp;
  return (
    <section className="card p-5" aria-labelledby="dispatch-h">
      <h2 id="dispatch-h" className="text-lg font-semibold text-white">
        Send to vendor
      </h2>
      <p className="mt-1 text-sm text-slate-500">
        The message has only the product, exact variation, quantity and order number. It never includes customer details or prices. You approve every message.
      </p>

      <div className="mt-4 space-y-2">
        {wa.dry_run ? (
          <Notice tone="warning">
            <strong>Dry-run mode is ON.</strong> Pressing Send only logs the message; nothing reaches WhatsApp until dry-run is switched off in the server settings.
          </Notice>
        ) : !wa.group_configured ? (
          <Notice tone="warning">
            No WhatsApp group is selected yet. <Link href="/whatsapp" className="underline">Choose the group</Link> first.
          </Notice>
        ) : live.data && !live.data.service.connected ? (
          <Notice tone="danger">
            WhatsApp is not connected right now ({live.data.service.reachable ? "phone not linked" : "service not reachable"}), so a send would fail.{" "}
            <Link href="/whatsapp" className="underline">Fix the connection</Link>.
          </Notice>
        ) : !wa.can_send_for_real ? (
          <Notice tone="warning">
            WhatsApp is not ready to send. <Link href="/whatsapp" className="underline">Check the connection</Link>.
          </Notice>
        ) : null}
        {notice ? <Notice tone={notice.tone}>{notice.text}</Notice> : null}
      </div>

      <div className="mt-5 space-y-5">
        {data.vendors.map((group) => {
          const uncertain = group.allocations.filter((a) => a.state === "uncertain");
          return (
            <div key={group.vendor.id} className="rounded-xl border border-line/70 bg-ink/40 p-4">
              <div className="flex flex-wrap items-center gap-3">
                <VendorBadge code={group.vendor.code} isPersonal={false} />
                <span className="text-sm text-slate-300">{group.vendor.name}</span>
              </div>
              <ul className="mt-3 space-y-1.5">
                {group.allocations.map((a) => (
                  <li key={a.allocation_id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
                    <span className="text-slate-200">
                      {a.qty} × {a.title}
                      <span className="ml-2 text-xs text-slate-500">{a.variation.join(" · ")}</span>
                    </span>
                    <Pill tone={STATE[a.state].tone}>{STATE[a.state].label}</Pill>
                  </li>
                ))}
              </ul>

              {group.product_changed && <Notice tone="warning">Daraz changed the product, SKU, or variation after allocation. Review and reverse the affected allocation before allocating the updated item.</Notice>}
              {group.preview ? (
                <div className="mt-4">
                  <p className="label">Message preview</p>
                  <pre className="whitespace-pre-wrap rounded-xl rounded-tl-sm border border-emerald-400/20 bg-emerald-400/[0.06] p-4 font-sans text-sm text-emerald-50">{group.preview.body}</pre>
                  <button
                    type="button"
                    className="button-primary mt-3"
                    disabled={busy !== null}
                    onClick={() => void send(group.vendor.id, group.preview!.body_hash)}
                  >
                    {busy === group.vendor.id
                      ? "Sending..."
                      : group.allocations.some((a) => a.state === "failed")
                        ? "Send again (last attempt failed)"
                        : wa.dry_run
                          ? "Send (dry run)"
                          : `Send to ${wa.group_name ?? "WhatsApp group"}`}
                  </button>
                </div>
              ) : null}

              {uncertain.length > 0 ? (
                <div className="mt-4 space-y-3">
                  <Notice tone="warning">
                    The result of the last message is uncertain. Nothing will be sent again until this is resolved, so the vendor cannot receive it twice.
                  </Notice>
                  <div className="flex flex-wrap gap-2">
                    <button type="button" className="button-ghost button-sm" disabled={busy !== null} onClick={() => void post("check", `/whatsapp/messages/${uncertain[0].message_id}/check-delivery`)}>
                      Check delivery
                    </button>
                    <button type="button" className="button-ghost button-sm" disabled={busy !== null} onClick={() => void post("sent", `/whatsapp/messages/${uncertain[0].message_id}/resolve`, { outcome: "sent" })}>
                      I saw it in the group
                    </button>
                    <button type="button" className="button-ghost button-sm" disabled={busy !== null} onClick={() => void post("notsent", `/whatsapp/messages/${uncertain[0].message_id}/resolve`, { outcome: "not_sent" })}>
                      It is not in the group
                    </button>
                  </div>
                </div>
              ) : null}
              {!group.preview && uncertain.length === 0 && group.allocations.every((a) => a.state === "sent") ? (
                <p className="mt-3 text-xs text-emerald-300">Everything for this vendor has been sent.</p>
              ) : null}
            </div>
          );
        })}

        {data.own_stock.length > 0 ? (
          <div className="rounded-xl border border-dashed border-emerald-400/40 bg-emerald-400/[0.04] p-4">
            <div className="flex items-center gap-2">
              <VendorBadge code="MTF" isPersonal />
              <span className="text-sm text-slate-300">Your own stock: nothing to send, no payable</span>
            </div>
            <ul className="mt-2 space-y-1 text-sm text-slate-300">
              {data.own_stock.map((o) => (
                <li key={o.allocation_id}>
                  {o.qty} × {o.title} <span className="text-xs text-slate-500">{o.variation.join(" · ")}</span>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </div>
      <p className="mt-4 text-xs text-slate-600">Messages are tracked per item, so an item that was already sent is never included twice.</p>
    </section>
  );
}
