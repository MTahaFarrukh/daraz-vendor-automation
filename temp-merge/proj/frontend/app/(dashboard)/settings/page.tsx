"use client";

import Link from "next/link";

import { ErrorState, LoadingBlock, PageHeader, Pill } from "@/components/ui";
import { humanize } from "@/lib/api";
import type { SettingsOverview } from "@/lib/finance-types";
import { useApi } from "@/lib/use-api";

function Row({ label, value, tone }: { label: string; value: string; tone: "good" | "warn" | "muted" | "info" }) {
  return (
    <li className="flex items-center justify-between gap-4 py-2.5 text-sm">
      <span className="text-slate-400">{label}</span>
      <Pill tone={tone}>{value}</Pill>
    </li>
  );
}

export default function SettingsPage() {
  const { data, error, loading, reload } = useApi<SettingsOverview>("/settings/overview");
  return (
    <>
      <PageHeader
        eyebrow="System"
        title="Settings"
        description="A read-only view of how this installation is configured. Secret values are never shown. Change them in the backend .env file."
      />
      {loading && !data ? <LoadingBlock rows={5} /> : null}
      {error ? <ErrorState message={error} onRetry={reload} /> : null}
      {data ? (
        <div className="grid gap-6 lg:grid-cols-2">
          <section className="card p-5">
            <h2 className="font-semibold text-white">Environment</h2>
            <ul className="mt-2 divide-y divide-line/50">
              <Row label="Environment" value={humanize(data.environment)} tone="info" />
              <Row label="Daraz data" value={humanize(data.daraz_data_mode)} tone={data.daraz_data_mode === "live" ? "good" : "warn"} />
              <Row label="Google Sheets data" value={humanize(data.sheets_data_mode)} tone={data.sheets_data_mode === "google" ? "good" : "warn"} />
            </ul>
            <h3 className="mt-5 text-sm font-semibold text-white">Daraz stores</h3>
            {data.daraz_channels.length === 0 ? (
              <p className="mt-2 text-sm text-slate-500">No store connected yet. <Link href="/integrations/daraz" className="text-accent hover:underline">Connect Daraz</Link>.</p>
            ) : (
              <ul className="mt-2 divide-y divide-line/50">
                {data.daraz_channels.map((c) => (
                  <Row key={c.code} label={c.name} value={humanize(c.status)} tone={c.status === "active" ? "good" : "warn"} />
                ))}
              </ul>
            )}
          </section>

          <section className="card p-5">
            <h2 className="font-semibold text-white">WhatsApp</h2>
            <ul className="mt-2 divide-y divide-line/50">
              <Row label="Mode" value={data.whatsapp.dry_run ? "Dry run (nothing is sent)" : "Live sending"} tone={data.whatsapp.dry_run ? "warn" : "info"} />
              <Row label="Pairing" value={data.whatsapp.connection_enabled ? "Enabled" : "Disabled"} tone={data.whatsapp.connection_enabled ? "good" : "muted"} />
              <Row label="Service address" value={data.whatsapp.service_configured ? "Configured" : "Not set"} tone={data.whatsapp.service_configured ? "good" : "warn"} />
              <Row label="Internal token" value={data.whatsapp.token_configured ? "Configured" : "Not set"} tone={data.whatsapp.token_configured ? "good" : "warn"} />
              <Row label="Vendor group" value={data.whatsapp.group_configured ? "Configured" : "Not set"} tone={data.whatsapp.group_configured ? "good" : "warn"} />
            </ul>
            <Link href="/integrations/whatsapp" className="mt-4 inline-block text-sm text-accent hover:underline">Open WhatsApp status</Link>
          </section>

          <section className="card p-5 lg:col-span-2">
            <h2 className="font-semibold text-white">Business rules built into the system</h2>
            <ul className="mt-3 grid gap-2 text-sm text-slate-300 md:grid-cols-2">
              {data.business_rules.map((rule) => (
                <li key={rule} className="card-flat px-3 py-2.5">{rule}</li>
              ))}
            </ul>
          </section>
        </div>
      ) : null}
    </>
  );
}
