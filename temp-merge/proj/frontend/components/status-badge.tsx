import { humanize } from "@/lib/api";

const tones: Record<string, string> = {
  success: "border-emerald-400/30 bg-emerald-400/10 text-emerald-300",
  danger: "border-rose-400/30 bg-rose-400/10 text-rose-300",
  warning: "border-amber-400/30 bg-amber-400/10 text-amber-200",
  info: "border-sky-400/30 bg-sky-400/10 text-sky-200",
  neutral: "border-slate-500/30 bg-slate-500/10 text-slate-300",
};

const valueTones: Record<string, keyof typeof tones> = {
  succeeded: "success",
  failed: "danger",
  running: "info",
  normal: "neutral",
  duplicate_unresolved: "warning",
  review_required: "danger",
  ok: "success",
  mismatch: "danger",
  missing: "warning",
  ambiguous: "danger",
  present: "success",
  not_applicable: "neutral",
  pending: "warning",
  processing: "info",
  shipped: "info",
  delivered: "success",
  cancelled: "neutral",
  returned: "danger",
  unknown: "warning",
  active: "success",
  token_expired: "danger",
  disabled: "neutral",
  error: "danger",
  extracted: "success",
  matched_confirmed: "success",
  needs_review: "warning",
  resolved_manual_only: "info",
  dismissed: "neutral",
  unmatched: "neutral",
  open: "warning",
  resolved: "success",
  confirmed: "success",
  proposed: "info",
  conflict: "danger",
  rejected: "danger",
  superseded: "neutral",
  missing_color: "warning",
  unknown_color: "warning",
  color_ambiguous: "danger",
  color_conflict: "danger",
  mapping_conflict: "danger",
  variation_ambiguous: "warning",
  no_match: "warning",
  low_confidence: "info",
};

export function StatusBadge({ value }: { value: string }) {
  const tone = tones[valueTones[value] ?? "neutral"];
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-1 text-xs font-medium ${tone}`}
    >
      {humanize(value)}
    </span>
  );
}
