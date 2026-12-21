"use client";

import { FormEvent, useState } from "react";

import { Notice } from "@/components/ui";
import { apiFetch } from "@/lib/api";
import type { DarazOrderItem } from "@/lib/types";
import { errorMessage } from "@/lib/use-api";

export function VerifyVariation({ orderId, item, onSaved }: {
  orderId: string; item: DarazOrderItem; onSaved: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const variation = item.variation ?? {};
  if (item.allocated_qty || (item.color_extraction_status === "present" &&
    !(Array.isArray(variation.variation_conflicts) && variation.variation_conflicts.length))) return null;

  const choices = new Map<string, string[]>();
  choices.set("Color Family", Array.isArray(variation.color_family_candidates) ? variation.color_family_candidates : []);
  if (Array.isArray(variation.attributes)) {
    for (const attr of variation.attributes) {
      if (typeof attr?.name !== "string" || typeof attr.value !== "string") continue;
      const key = attr.name.normalize("NFKC").trim().replace(/\s+/g, " ").toLowerCase();
      if (key === "color family") continue;
      const existing = choices.get(key) ?? [];
      if (!existing.includes(attr.value)) existing.push(attr.value);
      choices.set(key, existing);
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    setBusy(true);
    setError("");
    try {
      await apiFetch(`/orders/${orderId}/items/${item.id}/verify-variation`, {
        method: "POST", body: JSON.stringify(values),
      });
      onSaved();
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  return <details className="my-4 rounded-lg border border-amber-400/30 p-3">
    <summary className="cursor-pointer text-sm text-amber-200">Verify order variation</summary>
    <form onSubmit={save} className="mt-3 grid gap-3">
      <p className="text-sm text-slate-400">Check the Daraz order and confirm the exact values for this item.</p>
      {[...choices].map(([key, values]) => <label key={key}>
        <span className="label">{key}</span>
        {values.length ? <select className="field" name={key} required defaultValue={values.length === 1 ? values[0] : ""}>
          <option value="" disabled>Select a value</option>
          {values.map(value => <option key={value}>{value}</option>)}
        </select> : <input className="field" name={key} required maxLength={160} />}
      </label>)}
      {error && <Notice tone="danger">{error}</Notice>}
      <button type="submit" className="button-primary justify-self-start" disabled={busy}>
        {busy ? "Saving…" : "Confirm verified variation"}
      </button>
    </form>
  </details>;
}
