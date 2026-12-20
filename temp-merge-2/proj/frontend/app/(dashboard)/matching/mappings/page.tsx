"use client";

import { useCallback, useEffect, useState } from "react";

import { StatusBadge } from "@/components/status-badge";
import { ApiError, apiFetch, formatDateTime } from "@/lib/api";
import type {
  InventoryItem,
  MappingAuditLog,
  ProductMapping,
  ProductMappingList,
} from "@/lib/types";

type InventoryListResponse = {
  items: InventoryItem[];
  total: number;
};

export default function MappingsPage() {
  const [mappings, setMappings] = useState<ProductMapping[]>([]);
  const [inventoryItems, setInventoryItems] = useState<InventoryItem[]>([]);
  const [statusFilter, setStatusFilter] = useState("confirmed");
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [banner, setBanner] = useState<string | null>(null);

  const [selectedMapping, setSelectedMapping] = useState<ProductMapping | null>(
    null,
  );
  const [auditLogs, setAuditLogs] = useState<MappingAuditLog[]>([]);
  const [correctInventoryId, setCorrectInventoryId] = useState("");
  const [correctMode, setCorrectMode] = useState<
    "exact" | "inventory_color_not_listed" | "manual_override"
  >("exact");
  const [correctReason, setCorrectReason] = useState("");
  const [keywordsText, setKeywordsText] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const loadMappings = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (statusFilter) params.set("status", statusFilter);
      if (search.trim()) params.set("q", search.trim());
      const [mapRes, invRes] = await Promise.all([
        apiFetch<ProductMappingList>(`/mappings?${params.toString()}`),
        apiFetch<InventoryListResponse>("/inventory/items?limit=250"),
      ]);
      setMappings(mapRes.items);
      setInventoryItems(invRes.items);
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "Failed to load mappings.",
      );
    } finally {
      setLoading(false);
    }
  }, [statusFilter, search]);

  useEffect(() => {
    void loadMappings();
  }, [loadMappings]);

  async function selectForDetail(mapping: ProductMapping) {
    setSelectedMapping(mapping);
    setCorrectInventoryId(mapping.inventory_item_id);
    setCorrectMode("exact");
    setCorrectReason("");
    setKeywordsText(mapping.keywords.join(", "));
    try {
      const logs = await apiFetch<MappingAuditLog[]>(
        `/mappings/${mapping.id}/audit`,
      );
      setAuditLogs(logs);
    } catch {
      setAuditLogs([]);
    }
  }

  async function handleCorrect() {
    if (!selectedMapping || !correctInventoryId || !correctReason.trim()) {
      setError("Please select a target item and enter a correction reason.");
      return;
    }
    setSubmitting(true);
    setError(null);
    setBanner(null);
    try {
      const updated = await apiFetch<ProductMapping>(
        `/mappings/${selectedMapping.id}/correct`,
        {
          method: "POST",
          body: JSON.stringify({
            inventory_item_id: correctInventoryId,
            color_match_mode: correctMode,
            reason: correctReason.trim(),
          }),
        },
      );
      setBanner(
        `Created v${updated.version} mapping; previous version marked superseded with full audit trail.`,
      );
      await loadMappings();
      await selectForDetail(updated);
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "Correction failed.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  async function handleSaveKeywords() {
    if (!selectedMapping) return;
    setSubmitting(true);
    setError(null);
    setBanner(null);
    try {
      const keywords = keywordsText
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const updated = await apiFetch<ProductMapping>(
        `/mappings/${selectedMapping.id}/keywords`,
        {
          method: "POST",
          body: JSON.stringify({
            keywords,
            reason: "Updated keywords from Mappings console",
          }),
        },
      );
      setBanner("Updated mapping keywords.");
      await loadMappings();
      await selectForDetail(updated);
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? caught.message
          : "Failed to update keywords.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  async function handleDeactivate() {
    if (!selectedMapping) return;
    setSubmitting(true);
    setError(null);
    setBanner(null);
    try {
      const updated = await apiFetch<ProductMapping>(
        `/mappings/${selectedMapping.id}/deactivate`,
        {
          method: "POST",
          body: JSON.stringify({
            reason: correctReason.trim() || "Deactivated by admin",
          }),
        },
      );
      setBanner("Mapping deactivated.");
      await loadMappings();
      await selectForDetail(updated);
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? caught.message
          : "Failed to deactivate mapping.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-semibold text-white">Product Mappings</h2>
          <p className="mt-1 text-sm text-slate-400">
            Persistent Daraz identity to Inventory item rules. Corrections create
            a new version and supersede the previous decision without overwriting
            history.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <input
            type="text"
            className="field w-60"
            placeholder="Search title, SKU, color..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <select
            className="field w-40"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="confirmed">Confirmed</option>
            <option value="superseded">Superseded</option>
            <option value="conflict">Conflict</option>
            <option value="rejected">Rejected</option>
            <option value="">All statuses</option>
          </select>
        </div>
      </div>

      {error ? (
        <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">
          {error}
        </div>
      ) : null}

      {banner ? (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-200">
          {banner}
        </div>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-12">
        <div className="card overflow-x-auto lg:col-span-7">
          {loading ? (
            <div className="text-sm text-slate-400">Loading mappings...</div>
          ) : mappings.length === 0 ? (
            <div className="text-sm text-slate-400">No mappings found.</div>
          ) : (
            <table className="w-full text-left text-sm">
              <thead>
                <tr>
                  <th className="table-head">Daraz Product</th>
                  <th className="table-head">Color Family</th>
                  <th className="table-head">Inventory Item</th>
                  <th className="table-head">Ver / Status</th>
                  <th className="table-head">Uses</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {mappings.map((m) => (
                  <tr
                    key={m.id}
                    onClick={() => void selectForDetail(m)}
                    className={`cursor-pointer hover:bg-slate-800/40 ${
                      selectedMapping?.id === m.id ? "bg-slate-800/60" : ""
                    }`}
                  >
                    <td className="table-cell">
                      <div className="font-medium text-white">
                        {m.daraz_title}
                      </div>
                      {m.variation_key ? (
                        <div className="text-xs text-slate-500">
                          {m.variation_key}
                        </div>
                      ) : null}
                    </td>
                    <td className="table-cell text-amber-200">
                      {m.color_family_raw}
                    </td>
                    <td className="table-cell text-slate-200">
                      {m.inventory_item_name ?? m.inventory_item_id}
                    </td>
                    <td className="table-cell">
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-xs text-slate-400">
                          v{m.version}
                        </span>
                        <StatusBadge value={m.status} />
                      </div>
                    </td>
                    <td className="table-cell font-mono text-xs text-slate-300">
                      {m.use_count}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        <div className="card space-y-5 lg:col-span-5">
          {!selectedMapping ? (
            <div className="text-sm text-slate-400">
              Select a mapping row to view its audit history, edit keywords, or
              issue a superseding correction.
            </div>
          ) : (
            <>
              <div className="border-b border-slate-800 pb-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-xs text-slate-400">
                    Version {selectedMapping.version}
                  </span>
                  <StatusBadge value={selectedMapping.status} />
                </div>
                <h3 className="mt-1 text-base font-semibold text-white">
                  {selectedMapping.daraz_title}
                </h3>
                <div className="mt-1 text-xs text-amber-200">
                  Color Family: {selectedMapping.color_family_raw} (
                  {selectedMapping.color_match_mode})
                </div>
              </div>

              <div className="space-y-2">
                <label className="block text-xs font-medium text-slate-300">
                  Keywords (comma-separated)
                </label>
                <div className="flex gap-2">
                  <input
                    type="text"
                    className="field flex-1"
                    value={keywordsText}
                    onChange={(e) => setKeywordsText(e.target.value)}
                  />
                  <button
                    type="button"
                    className="button-ghost"
                    disabled={submitting}
                    onClick={() => void handleSaveKeywords()}
                  >
                    Save
                  </button>
                </div>
              </div>

              {selectedMapping.status === "confirmed" ? (
                <div className="space-y-3 border-t border-slate-800 pt-4">
                  <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                    Correct Mapping (Audited Supersede)
                  </div>
                  <select
                    className="field"
                    value={correctInventoryId}
                    onChange={(e) => setCorrectInventoryId(e.target.value)}
                  >
                    {inventoryItems.map((item) => (
                      <option
                        key={item.id}
                        value={item.id}
                        disabled={item.identity_status === "duplicate_unresolved"}
                      >
                        {item.normalized_name}
                        {item.color_values_raw.length
                          ? ` [${item.color_values_raw.join(", ")}]`
                          : ""}
                      </option>
                    ))}
                  </select>
                  <select
                    className="field"
                    value={correctMode}
                    onChange={(e) =>
                      setCorrectMode(
                        e.target.value as
                          | "exact"
                          | "inventory_color_not_listed"
                          | "manual_override",
                      )
                    }
                  >
                    <option value="exact">Exact Color Match</option>
                    <option value="inventory_color_not_listed">
                      Inventory Color Not Listed
                    </option>
                    <option value="manual_override">
                      Manual Override (requires reason)
                    </option>
                  </select>
                  <input
                    type="text"
                    className="field"
                    placeholder="Reason for correction (required)"
                    value={correctReason}
                    onChange={(e) => setCorrectReason(e.target.value)}
                  />
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      className="button-primary"
                      disabled={submitting || !correctReason.trim()}
                      onClick={() => void handleCorrect()}
                    >
                      Save Correction (New Version)
                    </button>
                    <button
                      type="button"
                      className="button-ghost"
                      disabled={submitting}
                      onClick={() => void handleDeactivate()}
                    >
                      Deactivate
                    </button>
                  </div>
                </div>
              ) : null}

              <div className="space-y-2 border-t border-slate-800 pt-4">
                <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Audit History ({auditLogs.length})
                </div>
                {auditLogs.length === 0 ? (
                  <div className="text-xs text-slate-500">No audit entries.</div>
                ) : (
                  <div className="space-y-2">
                    {auditLogs.map((log) => (
                      <div
                        key={log.id}
                        className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5 text-xs"
                      >
                        <div className="flex items-center justify-between text-slate-200">
                          <span className="font-medium">{log.action}</span>
                          <span className="text-slate-500">
                            {formatDateTime(log.created_at)}
                          </span>
                        </div>
                        <div className="mt-1 text-slate-400">
                          Actor: {log.actor_id} ({log.actor_type})
                        </div>
                        {log.reason ? (
                          <div className="mt-1 text-amber-200">
                            Reason: {log.reason}
                          </div>
                        ) : null}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
