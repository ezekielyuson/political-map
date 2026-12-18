import Link from "next/link";
import { Pager, PositionTally, formatDate } from "@/components/vote-bits";
import { getVotes } from "@/lib/api";
import type { VoteCategory, VoteListResponse } from "@/lib/types";

export const dynamic = "force-dynamic";
export const metadata = { title: "Votes — PGE" };

const LIMIT = 40;
const CHAMBERS = [
  ["", "Both chambers"],
  ["house", "House"],
  ["senate", "Senate"],
];
const CATEGORIES = [
  ["legislation", "Legislation"],
  ["nomination", "Nominations"],
  ["procedural", "Procedural"],
  ["all", "All votes"],
];

function FilterRow({
  options,
  current,
  hrefFor,
}: {
  options: string[][];
  current: string;
  hrefFor: (value: string) => string;
}) {
  return (
    <div className="inline-flex rounded-md border border-slate-300 bg-white p-0.5">
      {options.map(([value, label]) => (
        <Link
          key={value}
          href={hrefFor(value)}
          className={`rounded px-3 py-1 no-underline ${
            current === value ? "bg-ink text-white" : "text-ink hover:bg-slate-100"
          }`}
        >
          {label}
        </Link>
      ))}
    </div>
  );
}

export default async function VotesPage({
  searchParams,
}: {
  searchParams: Promise<{
    chamber?: string;
    category?: string;
    measure?: string;
    offset?: string;
  }>;
}) {
  const sp = await searchParams;
  const chamber = sp.chamber === "house" || sp.chamber === "senate" ? sp.chamber : "";
  const category = CATEGORIES.some(([v]) => v === sp.category)
    ? (sp.category as string)
    : sp.measure
      ? "all"
      : "legislation";
  const offset = Math.max(0, Number(sp.offset) || 0);

  let data: VoteListResponse | null = null;
  let error: string | null = null;
  try {
    data = await getVotes({
      chamber: chamber || undefined,
      category: category === "all" ? undefined : (category as VoteCategory),
      measure: sp.measure,
      limit: LIMIT,
      offset,
    });
  } catch (e) {
    error = e instanceof Error ? e.message : String(e);
  }

  const href = (next: { chamber?: string; category?: string }) => {
    const q = new URLSearchParams();
    const c = next.chamber ?? chamber;
    const k = next.category ?? category;
    if (c) q.set("chamber", c);
    if (k !== "legislation") q.set("category", k);
    if (sp.measure) q.set("measure", sp.measure);
    const qs = q.toString();
    return qs ? `/votes?${qs}` : "/votes";
  };

  return (
    <div className="space-y-5">
      <div className="space-y-2">
        <h1 className="text-2xl font-semibold text-ink">
          {sp.measure ? `Votes on ${sp.measure}` : "Roll-call votes"}
        </h1>
        <p className="max-w-2xl text-sm text-muted">
          Every recorded vote in the House and Senate, newest first, from the
          House Clerk and the Senate&apos;s published records.
          {sp.measure && (
            <>
              {" "}
              <Link href="/votes">Show all votes</Link>
            </>
          )}
        </p>
      </div>

      <div className="flex flex-wrap gap-3 text-sm">
        <FilterRow
          options={CHAMBERS}
          current={chamber}
          hrefFor={(v) => href({ chamber: v })}
        />
        <FilterRow
          options={CATEGORIES}
          current={category}
          hrefFor={(v) => href({ category: v })}
        />
      </div>

      {error || !data ? (
        <div className="rounded-md border border-red-300 bg-red-50 p-4 text-sm text-red-800">
          Couldn&apos;t reach the API ({error}).
        </div>
      ) : data.votes.length === 0 ? (
        <p className="text-sm text-muted">
          No votes match. If this is a fresh database, load votes with{" "}
          <code>pge ingest votes --year 2026</code>.
        </p>
      ) : (
        <>
          <ul className="divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
            {data.votes.map((v) => (
              <li key={v.id} className="grid gap-x-6 gap-y-1 p-4 sm:grid-cols-[1fr_220px]">
                <div className="min-w-0">
                  <div className="text-xs text-muted">
                    {v.chamber === "house" ? "House" : "Senate"} vote {v.number} ·{" "}
                    {formatDate(v.voted_at)}
                  </div>
                  <Link href={`/votes/${v.id}`} className="font-medium leading-snug">
                    {v.measure ? `${v.measure}: ` : ""}
                    {v.title ?? v.question}
                  </Link>
                  <div className="text-sm text-muted">{v.question}</div>
                  {v.description && (
                    <p className="mt-1 text-sm leading-snug text-slate-700">{v.description}</p>
                  )}
                </div>
                <div>
                  <div className="text-sm font-medium text-ink">{v.result}</div>
                  <PositionTally
                    yea={v.yeas}
                    nay={v.nays}
                    other={v.present + v.not_voting}
                  />
                </div>
              </li>
            ))}
          </ul>
          <Pager
            basePath="/votes"
            params={{
              chamber: chamber || undefined,
              category: category === "legislation" ? undefined : category,
              measure: sp.measure,
            }}
            offset={offset}
            limit={LIMIT}
            total={data.total}
          />
        </>
      )}
    </div>
  );
}
