"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { MetricCard } from "@/components/metric-card";
import { StatusBadge } from "@/components/status-badge";
import { SyncButton } from "@/components/sync-button";
import { WarningsList } from "@/components/warnings-list";
import { ApiError, apiFetch, formatDateTime } from "@/lib/api";
import type {
  DarazOrderList,
  IntegrationHealth,
  InventoryItemList,
  InventorySource,
  MatchingReviewList,
  SyncRun,
  WarningGroup,
} from "@/lib/types";

export default function OverviewPage() {
  const [health, setHealth] = useState<IntegrationHealth | null>(null);
  const [sources, setSources] = useState<InventorySource[]>([]);
  const [warnings, setWarnings] = useState<WarningGroup[]>([]);
  const [runs, setRuns] = useState<SyncRun[]>([]);
  const [totalItems, setTotalItems] = useState(0);
  const [totalOrders, setTotalOrders] = useState(0);
  const [openReviews, setOpenReviews] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [
        healthResult,
        sourceResult,
        warningResult,
        itemResult,
        orderResult,
        runResult,
        reviewResult,
      ] = await Promise.all([
        apiFetch<IntegrationHealth>("/integrations/health"),
        apiFetch<InventorySource[]>("/inventory/sources"),
        apiFetch<WarningGroup[]>("/inventory/validation-warnings"),
        apiFetch<InventoryItemList>("/inventory/items?limit=1"),
        apiFetch<DarazOrderList>("/orders?limit=1"),
        apiFetch<SyncRun[]>("/integrations/sync-runs?limit=6"),
        apiFetch<MatchingReviewList>("/matching/reviews?status=open&limit=1"),
      ]);
      setHealth(healthResult);
      setSources(sourceResult);
      setWarnings(warningResult);
      setTotalItems(itemResult.total);
      setTotalOrders(orderResult.total);
      setRuns(runResult);
      setOpenReviews(reviewResult.total);
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? caught.message
          : "The overview could not be loaded.",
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
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="eyebrow">Operations overview</p>
          <h1 className="mt-2 text-3xl font-semibold tracking-tight text-white">
            Inventory control room
          </h1>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-400">
            Read-only source health, owner totals, and sync warnings. No write
            operation is available for either Google Sheet.
          </p>
        </div>
        <SyncButton onComplete={load} />
      </div>

      {error ? (
        <div className="rounded-xl border border-rose-400/30 bg-rose-400/10 px-4 py-3 text-sm text-rose-200">
          {error}
        </div>
      ) : null}

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard
          label="Inventory items"
          value={loading ? "—" : totalItems}
          hint="Across SARLZ and Evo & MTF sources"
        />
        <MetricCard
          label="Daraz orders"
          value={loading ? "—" : totalOrders}
          hint={
            health?.daraz
              ? `Daraz mode: ${health.daraz.mode}`
              : "Daraz ingestion status"
          }
        />
        <MetricCard
          label="Latest warnings"
          value={loading ? "—" : warningCount}
          hint="Validation and duplicate signals"
        />
        <MetricCard
          label="Sheets mode"
          value={loading ? "—" : health?.sheets_mode ?? "unknown"}
          hint={health?.ready ? "Adapter configuration ready" : "Configuration needs attention"}
        />
        <Link href="/matching/review" className="block">
          <MetricCard
            label="Matching reviews"
            value={loading ? "—" : openReviews}
            hint="Open Color Family & variation reviews"
          />
        </Link>
      </div>

      <section className="grid gap-4 lg:grid-cols-2">
        {sources.map((source) => (
          <div key={source.id} className="card p-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <p className="text-xs font-semibold uppercase tracking-[0.16em] text-slate-500">
                  {source.key}
                </p>
                <h2 className="mt-1 text-lg font-semibold text-white">
                  {source.name}
                </h2>
                <p className="mt-1 text-xs text-slate-500">
                  {source.tab_name} · {source.spreadsheet_id_env_ref}
                </p>
              </div>
              <span className="rounded-full border border-emerald-400/30 bg-emerald-400/10 px-2.5 py-1 text-xs text-emerald-300">
                Read-only
              </span>
            </div>
            <div className="mt-5 grid grid-cols-2 gap-3 text-sm">
              <div>
                <p className="text-slate-500">Last sync</p>
                <p className="mt-1 text-slate-200">
                  {formatDateTime(source.last_sync_at)}
                </p>
              </div>
              <div>
                <p className="text-slate-500">Status</p>
                <div className="mt-1">
                  {source.last_sync_status ? (
                    <StatusBadge value={source.last_sync_status} />
                  ) : (
                    <span className="text-slate-400">No runs yet</span>
                  )}
                </div>
              </div>
            </div>
          </div>
        ))}
      </section>

      <section className="grid gap-6 xl:grid-cols-[1.15fr_0.85fr]">
        <div className="card p-5">
          <div className="flex items-center justify-between gap-3">
            <div>
              <h2 className="text-lg font-semibold text-white">Recent sync runs</h2>
              <p className="mt-1 text-sm text-slate-500">
                Latest 6 source runs across both sheets.
              </p>
            </div>
            <Link href="/integration" className="text-sm text-accent hover:text-amber-200">
              View integration
            </Link>
          </div>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[34rem] border-collapse">
              <thead>
                <tr>
                  <th className="table-head">Source</th>
                  <th className="table-head">Status</th>
                  <th className="table-head">Created</th>
                  <th className="table-head">Updated</th>
                  <th className="table-head">Warnings</th>
                  <th className="table-head">Started</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((run) => (
                  <tr key={run.id}>
                    <td className="table-cell">{run.source_name}</td>
                    <td className="table-cell">
                      <StatusBadge value={run.status} />
                    </td>
                    <td className="table-cell">{run.items_created}</td>
                    <td className="table-cell">{run.items_updated}</td>
                    <td className="table-cell">{run.warnings_count}</td>
                    <td className="table-cell text-slate-500">
                      {formatDateTime(run.started_at)}
                    </td>
                  </tr>
                ))}
                {!loading && runs.length === 0 ? (
                  <tr>
                    <td className="table-cell text-slate-500" colSpan={6}>
                      No sync runs yet. Use Sync inventory to start one.
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
        </div>

        <div className="card p-5">
          <div className="flex items-center justify-between gap-3">
            <div>
              <h2 className="text-lg font-semibold text-white">Warnings</h2>
              <p className="mt-1 text-sm text-slate-500">
                Latest run per source.
              </p>
            </div>
            <Link href="/integration" className="text-sm text-accent hover:text-amber-200">
              Review all
            </Link>
          </div>
          <div className="mt-4">
            <WarningsList groups={warnings.slice(0, 2)} />
          </div>
        </div>
      </section>
    </div>
  );
}
