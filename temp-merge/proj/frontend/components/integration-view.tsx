"use client";

import { useCallback, useEffect, useState } from "react";

import { DarazSyncControls } from "@/components/daraz-sync-controls";
import { StatusBadge } from "@/components/status-badge";
import { SyncButton } from "@/components/sync-button";
import { WarningsList } from "@/components/warnings-list";
import { ApiError, apiFetch, formatDateTime } from "@/lib/api";
import type {
  DarazOAuthStart,
  DarazSyncRun,
  IntegrationHealth,
  SyncRun,
  WarningGroup,
} from "@/lib/types";

function ConfigCheck({ label, ok }: { label: string; ok: boolean }) {
  return (
    <div className="flex items-center justify-between gap-3 rounded-lg border border-line/60 bg-ink/40 px-3 py-2">
      <span className="text-sm text-slate-300">{label}</span>
      <span
        className={`text-xs font-semibold uppercase tracking-[0.12em] ${
          ok ? "text-emerald-300" : "text-amber-300"
        }`}
      >
        {ok ? "Ready" : "Missing"}
      </span>
    </div>
  );
}

export function IntegrationView({ view }: { view: "sheets" | "daraz" }) {
  const [health, setHealth] = useState<IntegrationHealth | null>(null);
  const [selectedDarazChannelId, setSelectedDarazChannelId] = useState("");
  const [runs, setRuns] = useState<SyncRun[]>([]);
  const [darazRuns, setDarazRuns] = useState<DarazSyncRun[]>([]);
  const [warnings, setWarnings] = useState<WarningGroup[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [oauthStarting, setOauthStarting] = useState(false);
  const [oauthBanner, setOauthBanner] = useState<{
    kind: "success" | "error";
    text: string;
  } | null>(null);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const status = params.get("daraz_oauth");
    if (status === "connected") {
      setOauthBanner({
        kind: "success",
        text: "Daraz seller authorized. Encrypted access and refresh tokens saved.",
      });
    } else if (status === "error") {
      const reason = params.get("reason") ?? "oauth_failed";
      setOauthBanner({
        kind: "error",
        text: `Daraz authorization did not complete (${reason}).`,
      });
    }
  }, []);

  async function startDarazOAuth() {
    setOauthStarting(true);
    setError(null);
    try {
      const started = await apiFetch<DarazOAuthStart>(
        "/integrations/daraz/oauth/start",
        { method: "POST" },
      );
      window.location.assign(started.authorize_url);
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? caught.message
          : "Daraz OAuth could not be started.",
      );
      setOauthStarting(false);
    }
  }

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [healthResult, runResult, darazRunResult, warningResult] = await Promise.all([
        apiFetch<IntegrationHealth>("/integrations/health"),
        apiFetch<SyncRun[]>("/integrations/sync-runs?limit=20"),
        apiFetch<DarazSyncRun[]>("/integrations/daraz/sync-runs?limit=20"),
        apiFetch<WarningGroup[]>("/inventory/validation-warnings"),
      ]);
      setHealth(healthResult);
      setSelectedDarazChannelId((current) =>
        current &&
        healthResult.daraz?.channels.some((channel) => channel.id === current)
          ? current
          : (healthResult.daraz?.channels[0]?.id ?? ""),
      );
      setRuns(runResult);
      setDarazRuns(darazRunResult);
      setWarnings(warningResult);
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? caught.message
          : "Integration health could not be loaded.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const warningCount = warnings.reduce(
    (sum, group) => sum + group.warnings.length,
    0,
  );
  const darazChannels = health?.daraz?.channels ?? [];
  const selectedDarazChannel =
    darazChannels.find((channel) => channel.id === selectedDarazChannelId) ??
    darazChannels[0] ??
    null;

  return (
    <div className="space-y-6">
      {view === "sheets" ? (
      <>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="eyebrow">Google Sheets</p>
          <h1 className="mt-2 text-3xl font-semibold tracking-tight text-white">
            Integration health
          </h1>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-400">
            Read-only connectivity, source schema status, sync history, and
            validation warnings. No Sheet write scope is requested.
          </p>
        </div>
        <SyncButton onComplete={load} label="Run sync now" />
      </div>

      {oauthBanner ? (
        <div
          className={`rounded-xl border px-4 py-3 text-sm ${
            oauthBanner.kind === "success"
              ? "border-emerald-400/30 bg-emerald-400/10 text-emerald-200"
              : "border-rose-400/30 bg-rose-400/10 text-rose-200"
          }`}
        >
          {oauthBanner.text}
        </div>
      ) : null}

      {error ? (
        <div className="rounded-xl border border-rose-400/30 bg-rose-400/10 px-4 py-3 text-sm text-rose-200">
          {error}
        </div>
      ) : null}

      <div className="grid gap-4 lg:grid-cols-[1fr_1fr]">
        <div className="card p-5">
          <div className="flex items-start justify-between gap-3">
            <div>
              <h2 className="text-lg font-semibold text-white">Adapter readiness</h2>
              <p className="mt-1 text-sm text-slate-500">
                {loading ? "Checking configuration..." : health?.sheets_mode}
              </p>
            </div>
            {health ? (
              <span
                className={`rounded-full border px-2.5 py-1 text-xs ${
                  health.ready
                    ? "border-emerald-400/30 bg-emerald-400/10 text-emerald-300"
                    : "border-amber-400/30 bg-amber-400/10 text-amber-200"
                }`}
              >
                {health.ready ? "Ready" : "Needs attention"}
              </span>
            ) : null}
          </div>
          <div className="mt-4 grid gap-2">
            <ConfigCheck
              label="Service account file"
              ok={health?.service_account_file_configured ?? false}
            />
            <ConfigCheck
              label="SARLZ spreadsheet ID"
              ok={health?.sarlz_spreadsheet_id_configured ?? false}
            />
            <ConfigCheck
              label="Evo & MTF spreadsheet ID"
              ok={health?.evo_mtf_spreadsheet_id_configured ?? false}
            />
            {health?.sheets_mode === "fixtures" ? (
              <ConfigCheck
                label="Fixture directory"
                ok={health.fixture_directory_configured}
              />
            ) : null}
          </div>
          <div className="mt-4 rounded-lg border border-line/60 bg-ink/40 px-3 py-2">
            <p className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
              OAuth scope
            </p>
            <p className="mt-1 break-all font-mono text-xs text-slate-300">
              {health?.read_only_scope ?? "Loading..."}
            </p>
          </div>
        </div>

        <div className="card p-5">
          <h2 className="text-lg font-semibold text-white">Source health</h2>
          <p className="mt-1 text-sm text-slate-500">
            Latest run and schema signature per source.
          </p>
          <div className="mt-4 space-y-3">
            {health?.sources.map((source) => (
              <div
                key={source.source_key}
                className="rounded-lg border border-line/60 bg-ink/40 px-4 py-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-sm font-medium text-white">
                    {source.source_name}
                  </p>
                  {source.last_sync_status ? (
                    <StatusBadge value={source.last_sync_status} />
                  ) : (
                    <span className="text-xs text-slate-500">No runs</span>
                  )}
                </div>
                <p className="mt-2 text-xs text-slate-500">
                  Last sync {formatDateTime(source.last_sync_at)}
                </p>
                <p className="mt-1 break-all font-mono text-[11px] text-slate-600">
                  schema {source.schema_signature ?? "not recorded"}
                </p>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="card p-5">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-white">Sync history</h2>
            <p className="mt-1 text-sm text-slate-500">
              Latest 20 runs. Failed runs preserve a redacted error summary.
            </p>
          </div>
          <p className="text-xs text-slate-500">
            Warning payload across latest source runs: {warningCount}
          </p>
        </div>
        <div className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[56rem] border-collapse">
            <thead>
              <tr>
                <th className="table-head">Source</th>
                <th className="table-head">Status</th>
                <th className="table-head">Rows</th>
                <th className="table-head">Created</th>
                <th className="table-head">Updated</th>
                <th className="table-head">Deactivated</th>
                <th className="table-head">Warnings</th>
                <th className="table-head">Started</th>
                <th className="table-head">Finished</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr key={run.id}>
                  <td className="table-cell">{run.source_name}</td>
                  <td className="table-cell">
                    <StatusBadge value={run.status} />
                  </td>
                  <td className="table-cell">{run.rows_read}</td>
                  <td className="table-cell">{run.items_created}</td>
                  <td className="table-cell">{run.items_updated}</td>
                  <td className="table-cell">{run.items_deactivated}</td>
                  <td className="table-cell">{run.warnings_count}</td>
                  <td className="table-cell text-slate-500">
                    {formatDateTime(run.started_at)}
                  </td>
                  <td className="table-cell text-slate-500">
                    {formatDateTime(run.finished_at)}
                  </td>
                </tr>
              ))}
              {!loading && runs.length === 0 ? (
                <tr>
                  <td className="table-cell text-slate-500" colSpan={9}>
                    No sync runs yet.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </div>

      </>
      ) : null}

      {view === "daraz" ? (
      <>
      <div className="card p-5">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="eyebrow">Daraz Open Platform</p>
            <h2 className="mt-1 text-lg font-semibold text-white">
              Daraz order ingestion &amp; channels
            </h2>
            <p className="mt-1 text-sm text-slate-500">
              Mode: {health?.daraz?.mode ?? "checking..."} · Base URL:{" "}
              {health?.daraz?.base_url ?? "—"}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              className="button-ghost"
              onClick={() => void startDarazOAuth()}
              disabled={oauthStarting}
            >
              {oauthStarting ? "Redirecting to Daraz..." : "Connect Daraz seller (OAuth)"}
            </button>
            <DarazSyncControls onComplete={load} />
          </div>
        </div>
        <div className="mt-3 rounded-lg border border-line/60 bg-ink/40 px-3 py-2">
          <p className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
            OAuth callback URL
          </p>
          <p className="mt-1 break-all font-mono text-xs text-slate-300">
            {health?.daraz?.redirect_uri ?? "Loading..."}
          </p>
        </div>
        <h3 className="mt-4 text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
          Application credentials
        </h3>
        <div className="mt-2 grid gap-2 sm:grid-cols-2">
          <ConfigCheck
            label="App key"
            ok={health?.daraz?.app_key_configured ?? false}
          />
          <ConfigCheck
            label="App secret"
            ok={health?.daraz?.app_secret_configured ?? false}
          />
        </div>
        {selectedDarazChannel ? (
          <div className="mt-4 rounded-lg border border-line/60 bg-ink/40 p-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-semibold text-white">
                  Selected channel token readiness
                </h3>
                <p className="mt-1 text-xs text-slate-500">
                  Encrypted token presence for this channel; separate from its
                  operational status.
                </p>
              </div>
              <select
                className="field max-w-xs"
                aria-label="Selected Daraz channel"
                value={selectedDarazChannel.id}
                onChange={(event) =>
                  setSelectedDarazChannelId(event.target.value)
                }
              >
                {darazChannels.map((channel) => (
                  <option key={channel.id} value={channel.id}>
                    {channel.name} ({channel.code})
                  </option>
                ))}
              </select>
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-3 rounded-lg border border-line/60 px-3 py-2">
              <span className="text-sm text-slate-300">Channel status</span>
              <StatusBadge value={selectedDarazChannel.status} />
              <span className="text-xs text-slate-500">
                {selectedDarazChannel.active
                  ? "Channel enabled"
                  : "Channel disabled"}
              </span>
            </div>
            <div className="mt-3 grid gap-2 sm:grid-cols-2">
              <ConfigCheck
                label="Stored access token"
                ok={selectedDarazChannel.access_token_configured}
              />
              <ConfigCheck
                label="Stored refresh token"
                ok={selectedDarazChannel.refresh_token_configured}
              />
            </div>
          </div>
        ) : (
          <div className="mt-4 rounded-lg border border-line/60 bg-ink/40 px-3 py-2 text-sm text-slate-400">
            No Daraz channel is available to report stored token readiness.
          </div>
        )}
        {health?.daraz?.channels && health.daraz.channels.length > 0 ? (
          <div className="mt-4 grid gap-3 lg:grid-cols-2">
            {health.daraz.channels.map((channel) => (
              <div
                key={channel.id}
                className="rounded-lg border border-line/60 bg-ink/40 px-4 py-3"
              >
                <div className="flex items-center justify-between gap-2">
                  <p className="text-sm font-medium text-white">{channel.name}</p>
                  <StatusBadge value={channel.status} />
                </div>
                <p className="mt-2 text-xs text-slate-500">
                  Watermark: {formatDateTime(channel.poll_watermark_at)} · Last reconcile:{" "}
                  {formatDateTime(channel.last_reconciled_at)}
                </p>
              </div>
            ))}
          </div>
        ) : null}
        <div className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[56rem] border-collapse">
            <thead>
              <tr>
                <th className="table-head">Channel</th>
                <th className="table-head">Mode</th>
                <th className="table-head">Status</th>
                <th className="table-head">Created</th>
                <th className="table-head">Updated</th>
                <th className="table-head">Items</th>
                <th className="table-head">Missing Color</th>
                <th className="table-head">Started</th>
              </tr>
            </thead>
            <tbody>
              {darazRuns.map((run) => (
                <tr key={run.id}>
                  <td className="table-cell">{run.channel_name}</td>
                  <td className="table-cell text-slate-400">{run.query_mode}</td>
                  <td className="table-cell">
                    <StatusBadge value={run.status} />
                  </td>
                  <td className="table-cell">{run.orders_created}</td>
                  <td className="table-cell">{run.orders_updated}</td>
                  <td className="table-cell">{run.items_upserted}</td>
                  <td className="table-cell">{run.missing_color_items}</td>
                  <td className="table-cell text-slate-500">
                    {formatDateTime(run.started_at)}
                  </td>
                </tr>
              ))}
              {!loading && darazRuns.length === 0 ? (
                <tr>
                  <td className="table-cell text-slate-500" colSpan={8}>
                    No Daraz order sync runs yet.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </div>

      </>
      ) : null}

      {view === "sheets" ? (
      <div className="card p-5">
        <h2 className="text-lg font-semibold text-white">Validation warnings</h2>
        <p className="mt-1 text-sm text-slate-500">
          Latest run per source. Duplicate identities remain separate and
          unresolved.
        </p>
        <div className="mt-4">
          <WarningsList groups={warnings} />
        </div>
      </div>
      ) : null}
    </div>
  );
}
