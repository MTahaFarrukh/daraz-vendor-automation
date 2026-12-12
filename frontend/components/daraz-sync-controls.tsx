"use client";

import { useState } from "react";

import { ApiError, apiFetch } from "@/lib/api";
import type { DarazSyncRun } from "@/lib/types";

export function DarazSyncControls({
  onComplete,
}: {
  onComplete?: () => void | Promise<void>;
}) {
  const [busyAction, setBusyAction] = useState<"sync" | "reconcile" | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function trigger(mode: "sync" | "reconcile") {
    setBusyAction(mode);
    setMessage(null);
    setError(null);
    try {
      const path = mode === "sync" ? "/orders/sync" : "/orders/reconcile";
      const run = await apiFetch<DarazSyncRun>(path, { method: "POST" });
      if (run.status === "failed") {
        setError(run.error_summary ?? `Daraz ${mode} failed.`);
      } else {
        setMessage(
          `${mode === "sync" ? "Order sync" : "Open-order reconcile"} complete: ${run.orders_created} created, ${run.orders_updated} updated, ${run.items_upserted} items.`,
        );
      }
      await onComplete?.();
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? caught.message
          : `Daraz ${mode} could not be started.`,
      );
    } finally {
      setBusyAction(null);
    }
  }

  return (
    <div className="flex flex-col items-start gap-2 sm:items-end">
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className="button-primary"
          onClick={() => void trigger("sync")}
          disabled={busyAction !== null}
        >
          {busyAction === "sync" ? "Syncing orders..." : "Sync orders"}
        </button>
        <button
          type="button"
          className="button-ghost"
          onClick={() => void trigger("reconcile")}
          disabled={busyAction !== null}
        >
          {busyAction === "reconcile" ? "Reconciling..." : "Reconcile open orders"}
        </button>
      </div>
      {message ? <p className="text-xs text-emerald-300">{message}</p> : null}
      {error ? <p className="text-xs text-rose-300">{error}</p> : null}
    </div>
  );
}
