"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { EmptyState, ErrorState, LoadingBlock, Notice, PageHeader, Pill, Table } from "@/components/ui";
import { apiFetch, formatDateTime, humanize } from "@/lib/api";
import type { WhatsAppMessage, WhatsAppStatus } from "@/lib/finance-types";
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

export default function WhatsAppPage() {
  const status = useApi<WhatsAppStatus>("/whatsapp/status");
  const messages = useApi<WhatsAppMessage[]>("/whatsapp/messages?limit=30");
  const [qr, setQr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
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

  async function connect() {
    setBusy(true);
    setErr(null);
    try {
      const out = await apiFetch<{ ok: boolean; code?: string }>("/whatsapp/connect", { method: "POST" });
      if (!out.ok) setErr(out.code === "connection_disabled" ? "Pairing is disabled on the WhatsApp service." : "The WhatsApp service could not start pairing.");
      status.reload();
    } catch (caught) {
      setErr(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  const s = status.data;
  const svc = s?.service;
  return (
    <>
      <PageHeader
        eyebrow="Integrations"
        title="WhatsApp"
        description="Used only to ask your vendor group for stock on a specific order item. Nothing is ever sent without you approving the exact message. There is no bulk or marketing messaging."
        actions={<button type="button" className="button-ghost" onClick={() => { status.reload(); messages.reload(); }}>Refresh</button>}
      />
      {status.loading && !s ? <LoadingBlock rows={4} /> : null}
      {status.error ? <ErrorState message={status.error} onRetry={status.reload} /> : null}

      {s ? (
        <div className="grid gap-6 lg:grid-cols-2">
          <section className="card p-5">
            <div className="flex items-center justify-between">
              <h2 className="font-semibold text-white">Connection</h2>
              {svc?.connected ? <Pill tone="good">Connected</Pill> : svc?.reachable ? <Pill tone="warn">{humanize(svc.state)}</Pill> : <Pill tone="bad">Service unreachable</Pill>}
            </div>
            {s.dry_run ? (
              <div className="mt-4"><Notice tone="warning"><strong>Dry-run is ON.</strong> Approved messages are logged but never sent. Turn it off only when you are ready to test with the real group.</Notice></div>
            ) : (
              <div className="mt-4"><Notice tone="info">Dry-run is off: approved messages are really sent to your group.</Notice></div>
            )}
            <ul className="mt-4 divide-y divide-line/50">
              <Check ok={s.service_configured} label="Service address and token configured" detail="WHATSAPP_SERVICE_URL and WHATSAPP_INTERNAL_TOKEN in backend/.env" />
              <Check ok={Boolean(svc?.reachable)} label="WhatsApp service is running" detail="Start it with: npm run dev inside whatsapp-service" />
              <Check ok={s.connection_enabled} label="Pairing enabled" detail="WHATSAPP_ENABLE_CONNECTION=true (backend and service)" />
              <Check ok={Boolean(svc?.connected)} label="Phone paired" detail="Scan the QR code below with WhatsApp > Linked devices" />
              <Check ok={s.group_configured} label="Vendor group configured" detail="WHATSAPP_GROUP_JID (the one group messages may go to)" />
            </ul>
            <div className="mt-5 flex flex-wrap gap-2">
              <button type="button" className="button-primary" disabled={busy || !s.connection_enabled || !s.service_configured || Boolean(svc?.connected)} onClick={connect}>
                {busy ? "Starting..." : "Start pairing"}
              </button>
            </div>
            {err ? <div className="mt-3"><Notice tone="danger">{err}</Notice></div> : null}
            {pairing ? (
              <div className="mt-5 text-center">
                {qr ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img src={qr} alt="WhatsApp pairing QR code" className="mx-auto h-56 w-56 rounded-xl bg-white p-2" />
                ) : (
                  <p className="text-sm text-slate-500">Waiting for a QR code...</p>
                )}
                <p className="mt-2 text-xs text-slate-500">Open WhatsApp on your phone → Linked devices → Link a device.</p>
              </div>
            ) : null}
          </section>

          <section className="card p-5">
            <h2 className="font-semibold text-white">Safety rules in force</h2>
            <ul className="mt-3 space-y-2 text-sm text-slate-400">
              <li>• Every message needs your explicit approval of its exact text.</li>
              <li>• The same message cannot be sent twice for one request.</li>
              <li>• If the result is uncertain (e.g. timeout), it is never retried automatically. You verify in WhatsApp first.</li>
              <li>• Messages can only go to the one configured group, never to individuals.</li>
              <li>• Failures show a plain explanation, never technical details.</li>
            </ul>
            <p className="mt-4 text-xs text-slate-500">Session files are stored on this computer by the WhatsApp service. Keep that folder private.</p>
          </section>
        </div>
      ) : null}

      <h2 className="mb-3 mt-8 text-lg font-semibold text-white">Message log</h2>
      {messages.loading && !messages.data ? <LoadingBlock rows={3} /> : null}
      {messages.data && messages.data.length === 0 ? <EmptyState title="No messages yet" description="Messages appear here after you prepare one from a sourcing request." /> : null}
      {messages.data && messages.data.length > 0 ? (
        <Table>
          <thead>
            <tr>
              <th className="table-head">When</th>
              <th className="table-head">Status</th>
              <th className="table-head">Message</th>
              <th className="table-head">Approved by</th>
              <th className="table-head" />
            </tr>
          </thead>
          <tbody>
            {messages.data.map((m) => (
              <tr key={m.id}>
                <td className="table-cell text-xs text-slate-500">{formatDateTime(m.created_at)}</td>
                <td className="table-cell">
                  <Pill tone={m.status === "sent" ? "good" : m.status === "failed" ? "bad" : m.status === "unknown" || m.status === "sending" ? "warn" : "muted"}>{humanize(m.status)}</Pill>
                  {m.dry_run ? <span className="ml-2 text-xs text-slate-500">dry run</span> : null}
                  {m.error_message ? <p className="mt-1 text-xs text-rose-300">{m.error_message}</p> : null}
                </td>
                <td className="table-cell max-w-md whitespace-pre-line text-xs text-slate-400">{m.body}</td>
                <td className="table-cell text-xs text-slate-500">{m.approved_by ?? "-"}</td>
                <td className="table-cell text-right"><Link href={`/sourcing/${m.sourcing_request_id}`} className="button-ghost button-sm">Open request</Link></td>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : null}
    </>
  );
}
