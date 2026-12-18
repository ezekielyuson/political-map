import Link from "next/link";
import { Pager, PositionTally, formatDate, sponsorLabel } from "@/components/vote-bits";
import { getBills } from "@/lib/api";
import type { BillsResponse } from "@/lib/types";

export const dynamic = "force-dynamic";
export const metadata = { title: "Bills — PGE" };

const LIMIT = 40;

export default async function BillsPage({
  searchParams,
}: {
  searchParams: Promise<{ offset?: string }>;
}) {
  const sp = await searchParams;
  const offset = Math.max(0, Number(sp.offset) || 0);
  let data: BillsResponse | null = null;
  let error: string | null = null;
  try {
    data = await getBills({ limit: LIMIT, offset });
  } catch (e) {
    error = e instanceof Error ? e.message : String(e);
  }

  return (
    <div className="space-y-5">
      <div className="space-y-2">
        <h1 className="text-2xl font-semibold text-ink">Bills on the floor</h1>
        <p className="max-w-2xl text-sm text-muted">
          Bills and resolutions that have had a recorded vote, ordered by
          their most recent one, with what each would do. Bills still in committee,
          or passed without a recorded vote, are not listed here. Descriptions are
          the Congressional Research Service&apos;s official summaries.
        </p>
      </div>

      {error || !data ? (
        <div className="rounded-md border border-red-300 bg-red-50 p-4 text-sm text-red-800">
          Couldn&apos;t reach the API ({error}).
        </div>
      ) : data.bills.length === 0 ? (
        <p className="text-sm text-muted">
          No bills yet. Load votes with <code>pge ingest votes --year 2026</code>.
        </p>
      ) : (
        <>
          <ul className="divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
            {data.bills.map((b) => (
              <li
                key={`${b.congress}-${b.measure}`}
                className="grid gap-x-6 gap-y-1 p-4 sm:grid-cols-[1fr_240px]"
              >
                <div className="min-w-0">
                  <div className="text-xs text-muted">
                    {[b.measure, b.policy_area].filter(Boolean).join(" · ")}
                  </div>
                  <Link
                    href={`/votes?measure=${encodeURIComponent(b.measure)}`}
                    className="font-medium leading-snug"
                  >
                    {b.title ?? b.measure}
                  </Link>
                  {b.description && (
                    <p className="mt-1 text-sm leading-snug text-slate-700">{b.description}</p>
                  )}
                  <div className="mt-1 text-sm text-muted">
                    {[
                      sponsorLabel(b) ? `Sponsored by ${sponsorLabel(b)}` : null,
                      `${b.roll_calls} recorded ${b.roll_calls === 1 ? "vote" : "votes"}`,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </div>
                </div>
                <div className="text-sm">
                  <div className="text-xs text-muted">
                    Latest: {b.last_chamber === "house" ? "House" : "Senate"},{" "}
                    {formatDate(b.last_voted_at)}
                  </div>
                  <Link href={`/votes/${b.last_vote_id}`} className="leading-snug">
                    {b.last_question}
                  </Link>
                  <div className="font-medium text-ink">{b.last_result}</div>
                  <PositionTally yea={b.last_yeas} nay={b.last_nays} />
                </div>
              </li>
            ))}
          </ul>
          <Pager
            basePath="/bills"
            params={{}}
            offset={offset}
            limit={LIMIT}
            total={data.total}
          />
        </>
      )}
    </div>
  );
}
