"use client";

import Link from "next/link";
import { useState } from "react";

import { EmptyState, ErrorState, LoadingBlock, PageHeader, Pagination, Pill, Table } from "@/components/ui";
import { formatDateTime, humanize } from "@/lib/api";
import { formatPkr, SOURCING_TONE } from "@/lib/finance";
import type { SourcingRequest } from "@/lib/finance-types";
import { useApi } from "@/lib/use-api";

const LIMIT = 25;

export default function SourcingPage() {
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const { data, error, loading, reload } = useApi<{ total: number; items: SourcingRequest[] }>(
    `/sourcing/requests?limit=${LIMIT}&offset=${offset}${status ? `&status=${status}` : ""}`,
  );

  return (
    <>
      <PageHeader
        eyebrow="Operations"
        title="Sourcing requests"
        description="When your own stock is short, ask other vendors for the product. Start a request from an order item, then record what vendors reply and make the final decision here."
        actions={
          <select className="field w-auto" aria-label="Filter by status" value={status} onChange={(e) => { setStatus(e.target.value); setOffset(0); }}>
            <option value="">All statuses</option>
            {Object.keys(SOURCING_TONE).map((s) => (
              <option key={s} value={s}>{humanize(s)}</option>
            ))}
          </select>
        }
      />
      {loading && !data ? <LoadingBlock rows={4} /> : null}
      {error ? <ErrorState message={error} onRetry={reload} /> : null}
      {data && data.items.length === 0 ? (
        <EmptyState
          title="No sourcing requests"
          description="Open an order, and on an item that you cannot fulfil from stock choose “Source from vendor”."
          action={<Link href="/orders" className="button-primary">Go to orders</Link>}
        />
      ) : null}
      {data && data.items.length > 0 ? (
        <>
          <Table>
            <thead>
              <tr>
                <th className="table-head">Product</th>
                <th className="table-head">Qty</th>
                <th className="table-head">Status</th>
                <th className="table-head">Outcome</th>
                <th className="table-head">Created</th>
                <th className="table-head" />
              </tr>
            </thead>
            <tbody>
              {data.items.map((r) => (
                <tr key={r.id}>
                  <td className="table-cell">
                    <p className="text-slate-200">{r.product.title}</p>
                    <p className="text-xs text-slate-500">Color Family: {r.product.color_family_raw} · Order {r.product.platform_order_id}</p>
                  </td>
                  <td className="table-cell num">{r.qty_required}</td>
                  <td className="table-cell"><Pill tone={SOURCING_TONE[r.status]}>{humanize(r.status)}</Pill></td>
                  <td className="table-cell text-xs text-slate-400">
                    {r.status === "decided" && r.chosen_vendor ? `${r.chosen_qty} from ${r.chosen_vendor.name} @ ${formatPkr(r.chosen_unit_price)}` : `${r.responses.length} response(s)`}
                  </td>
                  <td className="table-cell text-xs text-slate-500">{formatDateTime(r.created_at)}</td>
                  <td className="table-cell text-right"><Link href={`/sourcing/${r.id}`} className="button-ghost button-sm">Open</Link></td>
                </tr>
              ))}
            </tbody>
          </Table>
          <Pagination total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />
        </>
      ) : null}
    </>
  );
}
