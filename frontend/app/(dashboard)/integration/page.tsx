"use client";

import { useCallback, useEffect, useState } from "react";

import { StatusBadge } from "@/components/status-badge";
import { SyncButton } from "@/components/sync-button";
import { WarningsList } from "@/components/warnings-list";
import { ApiError, apiFetch, formatDateTime } from "@/lib/api";
import type {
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

export default function IntegrationPage() {
  const [health, setHealth] = useState<IntegrationHealth | null>(null);
  const [runs, setRuns] = useState<SyncRun[]>([]);
  const [warnings, setWarnings] = useState<WarningGroup[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [healthResult, runResult, warningResult] = await Promise.all([
        apiFetch<IntegrationHealth>("/integrations/health"),
        apiFetch<SyncRun[]>("/integrations/sync-runs?limit=20"),
        apiFetch<WarningGroup[]>("/inventory/validation-warnings"),
      ]);
      setHealth(healthResult);
      setRuns(runResult);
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

  return (
    <div className="space-y-6">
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
    </div>
  );
}
