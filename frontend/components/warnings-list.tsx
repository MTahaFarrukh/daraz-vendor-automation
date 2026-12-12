import { formatDateTime } from "@/lib/api";
import type { WarningGroup } from "@/lib/types";

export function WarningsList({ groups }: { groups: WarningGroup[] }) {
  if (groups.length === 0) {
    return (
      <div className="rounded-xl border border-line/70 bg-ink/40 p-5 text-sm text-slate-400">
        No sync warnings have been recorded.
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {groups.map((group) => (
        <div key={group.run_id} className="rounded-xl border border-line/70 bg-ink/40">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line/60 px-4 py-3">
            <div>
              <p className="text-sm font-semibold text-white">{group.source_name}</p>
              <p className="text-xs text-slate-500">
                {group.warnings.length} warning(s) · {formatDateTime(group.started_at)}
              </p>
            </div>
            <span className="text-xs uppercase tracking-[0.14em] text-slate-500">
              {group.status}
            </span>
          </div>
          {group.warnings.length === 0 ? (
            <p className="px-4 py-4 text-sm text-slate-400">No warnings on this run.</p>
          ) : (
            <ul className="divide-y divide-line/40">
              {group.warnings.map((warning, index) => (
                <li
                  key={`${group.run_id}-${warning.code}-${warning.row_number ?? "unknown"}-${index}`}
                  className="px-4 py-3"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-[11px] text-amber-300">
                      {warning.code}
                    </span>
                    {warning.row_number !== null ? (
                      <span className="text-[11px] text-slate-500">
                        row {warning.row_number}
                      </span>
                    ) : null}
                    {warning.column ? (
                      <span className="text-[11px] text-slate-500">
                        {warning.column}
                      </span>
                    ) : null}
                  </div>
                  <p className="mt-1 text-sm text-slate-300">{warning.message}</p>
                </li>
              ))}
            </ul>
          )}
        </div>
      ))}
    </div>
  );
}
