"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { EmptyState, ErrorState, Field, LoadingBlock, Notice, PageHeader, Pill, Table } from "@/components/ui";
import { apiFetch, formatDateTime, humanize } from "@/lib/api";
import type { WhatsAppGroups, WhatsAppMessage, WhatsAppStatus } from "@/lib/finance-types";
import { errorMessage, useApi } from "@/lib/use-api";

function Check({ ok, label, detail }: { ok: boolean; label: string; detail: string }) {
  return (
    <li className="flex items-start gap-3 py-2.5">
      <span className={`mt-0.5 flex h-5 w-5 items-center justify-center rounded-full text-xs ${ok ? "bg-emerald-400/20 text-emerald-300" : "bg-amber-400/20 text-amber-300"}`} aria-hidden="true">
        {ok ? "✓" : "!"}
      </span>
      <div>
        <p className="text-sm text-slate-200">{label}</p>
        <p className="text-xs text-slate-500">{detail}</p>
      </div>
    </li>
  );
}

const TONE: Record<string, "good" | "warn" | "bad" | "info" | "muted"> = {
  sent: "good", failed: "bad", unknown: "warn", sending: "warn", dry_run: "info", draft: "muted", cancelled: "muted", approved: "info",
};

export default function WhatsAppPage() {
  const status = useApi<WhatsAppStatus>("/whatsapp/status");
  const messages = useApi<WhatsAppMessage[]>("/whatsapp/messages?limit=40");
  const groups = useApi<WhatsAppGroups>("/whatsapp/groups");
  const [qr, setQr] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [pickJid, setPickJid] = useState("");
  const [manualJid, setManualJid] = useState("");
  const pairing = status.data?.service.state === "pairing";

  useEffect(() => {
    if (!pairing) {
      setQr(null);
      return;
    }
    let live = true;
    const tick = async () => {
      try {
        const out = await apiFetch<{ qr: string | null }>("/whatsapp/qr");
        if (live) setQr(out.qr);
      } catch {
        /* keep polling quietly */
      }
      status.reload();
    };
    void tick();
    const timer = setInterval(tick, 4000);
    return () => {
      live = false;
      clearInterval(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pairing]);

  async function act(label: string, run: () => Promise<void>) {
    setBusy(label);
    setErr(null);
    setInfo(null);
    try {
      await run();
    } catch (caught) {
      setErr(errorMessage(caught));
    } finally {
      setBusy(null);
    }
  }

  const connect = () =>
    act("connect", async () => {
      const out = await apiFetch<{ ok: boolean; code?: string }>("/whatsapp/connect", { method: "POST" });
      if (!out.ok) setErr(out.code === "connection_disabled" ? "Pairing is disabled on the WhatsApp service." : "The WhatsApp service could not start pairing.");
      status.reload();
      groups.reload();
    });

  const saveGroup = (jid: string) =>
    act("group", async () => {
      await apiFetch("/whatsapp/group", { method: "POST", body: JSON.stringify({ jid }) });
      setInfo("Group saved. New messages will go to this group.");
      setManualJid("");
      status.reload();
      groups.reload();
    });

  const messageAction = (label: string, path: string, body?: object) =>
    act(label, async () => {
      const out = await apiFetch<WhatsAppMessage & { check_result?: string }>(path, { method: "POST", body: JSON.stringify(body ?? {}) });
      if (out.check_result) setInfo(out.check_result);
      messages.reload();
    });

  const s = status.data;
  const svc = s?.service;
  return (
    <>
      <PageHeader
        eyebrow="WhatsApp"
        title="WhatsApp"
        description="Messages go only to the one group you choose here, and only after you approve each one. There is no bulk or automatic sending."
        actions={<button type="button" className="button-ghost" onClick={() => { status.reload(); messages.reload(); groups.reload(); }}>Refresh</button>}
      />
      {status.loading && !s ? <LoadingBlock rows={4} /> : null}
      {status.error ? <ErrorState message={status.error} onRetry={status.reload} /> : null}
      {err ? <div className="mb-4"><Notice tone="danger">{err}</Notice></div> : null}
      {info ? <div className="mb-4"><Notice tone="info">{info}</Notice></div> : null}

      {s ? (
        <div className="grid gap-6 lg:grid-cols-2">
          <section className="card p-5">
            <div className="flex items-center justify-between">
              <h2 className="font-semibold text-white">Connection</h2>
              {svc?.connected ? <Pill tone="good">Connected</Pill> : svc?.reachable ? <Pill tone="warn">{humanize(svc.state)}</Pill> : <Pill tone="bad">Service not reachable</Pill>}
            </div>
            {s.dry_run ? (
              <div className="mt-4"><Notice tone="warning"><strong>Dry-run is ON.</strong> Approved messages are logged but never sent. Turn it off only when you have tested with a group that contains just you.</Notice></div>
            ) : (
              <div className="mt-4"><Notice tone="info">Dry-run is off: approved messages are really sent.</Notice></div>
            )}
            <ul className="mt-4 divide-y divide-line/50">
              <Check ok={s.service_configured} label="Service address and token set" detail="WHATSAPP_SERVICE_URL and WHATSAPP_INTERNAL_TOKEN in .env" />
              <Check ok={Boolean(svc?.reachable)} label="WhatsApp service is running" detail="Docker: the whatsapp container. Local: npm run dev in whatsapp-service" />
              <Check ok={s.connection_enabled} label="Pairing enabled" detail="WHATSAPP_ENABLE_CONNECTION=true" />
              <Check ok={Boolean(svc?.connected)} label="Dedicated phone linked" detail="Scan the QR below: WhatsApp > Linked devices. The link is remembered after restarts." />
              <Check ok={s.group_configured} label="Group chosen" detail="Pick the vendor group in the box on this page" />
            </ul>
            <div className="mt-5 flex flex-wrap gap-2">
              <button type="button" className="button-primary" disabled={busy !== null || !s.connection_enabled || !s.service_configured || Boolean(svc?.connected)} onClick={connect}>
                {busy === "connect" ? "Starting..." : svc?.state === "closed" ? "Link phone again" : "Start pairing"}
              </button>
            </div>
            {pairing ? (
              <div className="mt-5 text-center">
                {qr ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img src={qr} alt="WhatsApp pairing QR code" className="mx-auto h-56 w-56 rounded-xl bg-white p-2" />
                ) : (
                  <p className="text-sm text-slate-500">Waiting for a QR code...</p>
                )}
                <p className="mt-2 text-xs text-slate-500">WhatsApp on the dedicated phone → Linked devices → Link a device.</p>
              </div>
            ) : null}
          </section>

          <section className="card p-5">
            <h2 className="font-semibold text-white">Group for vendor messages</h2>
            <p className="mt-2 text-sm text-slate-400">
              Current: <strong className="text-white">{s.group.name ?? (s.group_configured ? `…${s.group.id_tail}` : "none selected")}</strong>
              {s.group.source === "environment" ? <span className="ml-2 text-xs text-slate-500">(from .env)</span> : null}
            </p>
            {groups.data?.available ? (
              <div className="mt-4 space-y-3">
                <Field label="Choose from the groups this phone is in">
                  <select className="field" value={pickJid} onChange={(e) => setPickJid(e.target.value)}>
                    <option value="">Select a group...</option>
                    {groups.data.groups.map((g) => (
                      <option key={g.jid} value={g.jid}>{g.name || g.jid} ({g.size} members)</option>
                    ))}
                  </select>
                </Field>
                <button type="button" className="button-primary" disabled={!pickJid || busy !== null} onClick={() => void saveGroup(pickJid)}>
                  {busy === "group" ? "Saving..." : "Use this group"}
                </button>
              </div>
            ) : (
              <div className="mt-4 space-y-3">
                <p className="text-xs text-slate-500">Groups appear here once the phone is linked. You can also paste the group ID (ends with @g.us).</p>
                <input className="field" value={manualJid} onChange={(e) => setManualJid(e.target.value)} placeholder="120363...@g.us" />
                <button type="button" className="button-ghost" disabled={!manualJid.trim() || busy !== null} onClick={() => void saveGroup(manualJid.trim())}>Save group ID</button>
              </div>
            )}
            <div className="mt-6 border-t border-line/60 pt-4">
              <h3 className="text-sm font-semibold text-white">Safety rules</h3>
              <ul className="mt-2 space-y-1.5 text-xs text-slate-400">
                <li>• Every message needs your click, bound to its exact text.</li>
                <li>• The same message is never sent twice. Items already sent are skipped.</li>
                <li>• If delivery is uncertain, nothing is retried until you have checked.</li>
                <li>• Only this group can receive messages. Never individuals. Capped per hour.</li>
              </ul>
              <p className="mt-3 text-xs text-amber-300/80">
                This uses an <strong>unofficial</strong> WhatsApp Web connection. WhatsApp can restrict or ban numbers that use unofficial clients, and delivery is not guaranteed. Use a dedicated number and keep volume low.
              </p>
            </div>
          </section>
        </div>
      ) : null}

      <h2 className="mb-3 mt-8 text-lg font-semibold text-white">Message log</h2>
      {messages.loading && !messages.data ? <LoadingBlock rows={3} /> : null}
      {messages.data && messages.data.length === 0 ? <EmptyState title="No messages yet" description="Messages appear here when you send an order to a vendor or ask the group for stock." /> : null}
      {messages.data && messages.data.length > 0 ? (
        <Table>
          <thead>
            <tr>
              <th className="table-head">When</th>
              <th className="table-head">For</th>
              <th className="table-head">Status</th>
              <th className="table-head">Message</th>
              <th className="table-head" />
            </tr>
          </thead>
          <tbody>
            {messages.data.map((m) => {
              const uncertain = m.status === "unknown" || m.status === "sending";
              return (
                <tr key={m.id}>
                  <td className="table-cell text-xs text-slate-500">{formatDateTime(m.created_at)}</td>
                  <td className="table-cell text-sm">
                    {m.kind === "order_dispatch" ? (
                      <Link href={`/orders/${m.order_id}`} className="text-accent hover:underline">Order {m.platform_order_id}</Link>
                    ) : (
                      <Link href={`/sourcing/${m.sourcing_request_id}`} className="text-accent hover:underline">Sourcing request</Link>
                    )}
                    <p className="text-xs text-slate-500">{m.kind === "order_dispatch" ? `to ${m.vendor_name ?? "vendor"}` : "stock request"}</p>
                  </td>
                  <td className="table-cell">
                    <Pill tone={TONE[m.status] ?? "muted"}>{m.status === "failed" ? "Failed: not delivered" : humanize(m.status)}</Pill>
                    {m.dry_run ? <span className="ml-2 text-xs text-slate-500">dry run</span> : null}
                    {m.provider_status ? <p className="mt-1 text-xs text-slate-500">WhatsApp: {humanize(m.provider_status)}</p> : null}
                    {m.error_message ? <p className="mt-1 text-xs text-rose-300">{m.error_message}</p> : null}
                  </td>
                  <td className="table-cell max-w-sm whitespace-pre-line text-xs text-slate-400">{m.body}</td>
                  <td className="table-cell">
                      {m.status === "sent" && (
                        <button type="button" className="button-ghost button-sm" disabled={busy !== null} onClick={() => void messageAction("check", `/whatsapp/messages/${m.id}/check-delivery`)}>Refresh receipt</button>
                      )}
                      {uncertain ? (
                      <div className="flex flex-col gap-1.5">
                        <button type="button" className="button-ghost button-sm" disabled={busy !== null} onClick={() => void messageAction("check", `/whatsapp/messages/${m.id}/check-delivery`)}>Check delivery</button>
                        <button type="button" className="button-ghost button-sm" disabled={busy !== null} onClick={() => void messageAction("seen", `/whatsapp/messages/${m.id}/resolve`, { outcome: "sent" })}>I saw it</button>
                        <button type="button" className="button-ghost button-sm" disabled={busy !== null} onClick={() => void messageAction("unseen", `/whatsapp/messages/${m.id}/resolve`, { outcome: "not_sent" })}>Not in group</button>
                      </div>
                    ) : null}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </Table>
      ) : null}
    </>
  );
}
