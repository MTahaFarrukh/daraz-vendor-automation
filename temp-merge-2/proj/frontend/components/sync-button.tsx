"use client";

import { useState } from "react";

import { ApiError, apiFetch } from "@/lib/api";
import type { SyncResponse } from "@/lib/types";

export function SyncButton({
  onComplete,
  label = "Sync inventory",
}: {
  onComplete?: () => void | Promise<void>;
  label?: string;
}) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function runSync() {
    setBusy(true);
    setMessage(null);
    setError(null);
    try {
      const result = await apiFetch<SyncResponse>("/inventory/sync", {
        method: "POST",
      });
      const failed = result.runs.filter((run) => run.status === "failed").length;
      const created = result.runs.reduce((sum, run) => sum + run.items_created, 0);
      const updated = result.runs.reduce((sum, run) => sum + run.items_updated, 0);
      setMessage(
        failed > 0
          ? `${failed} source sync failed. Review the latest runs.`
          : `Sync complete. Created ${created}, updated ${updated}.`,
      );
      await onComplete?.();
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? caught.message
          : "The inventory sync could not be started.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col items-start gap-2">
      <button
        type="button"
        className="button-primary"
        onClick={runSync}
        disabled={busy}
      >
        {busy ? "Syncing..." : label}
      </button>
      {message ? <p className="text-xs text-emerald-300">{message}</p> : null}
      {error ? <p className="text-xs text-rose-300">{error}</p> : null}
    </div>
  );
}
