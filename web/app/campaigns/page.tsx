import Link from "next/link";
import {
  CandidateLink,
  OutsideBar,
  OutsideLegend,
  PartyDot,
  SourceBar,
  SourceLegend,
  SourceTable,
  SpenderList,
  cycleLabel,
  money,
  seatLabel,
  shortSeat,
} from "@/components/campaign-bits";
import { formatDate } from "@/components/vote-bits";
import { getCampaignOverview, getCampaigns } from "@/lib/api";
import { STATE_NAME } from "@/lib/states";
import type { CampaignListResponse, CampaignOverviewResponse } from "@/lib/types";

export const dynamic = "force-dynamic";
export const metadata = { title: "Campaign money — PGE" };

const LIMIT = 40;
const SORTS = [
  ["receipts", "Most raised"],
  ["outside", "Most outside money"],
  ["opposed", "Most spent against"],
  ["self", "Most own money"],
  ["small_share", "Most small-donor funded"],
];
const OFFICES = [
  ["", "House and Senate"],
  ["H", "House"],
  ["S", "Senate"],
];

function Tabs({
  options,
  current,
  hrefFor,
}: {
  options: string[][];
  current: string;
  hrefFor: (value: string) => string;
}) {
  return (
    <div className="inline-flex max-w-full flex-wrap rounded-md border border-slate-300 bg-white p-0.5">
      {options.map(([value, label]) => (
        <Link
          key={value}
          href={hrefFor(value)}
          scroll={false}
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

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4">
      <div className="text-xs uppercase tracking-wide text-muted">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums text-ink">{value}</div>
      {note && <div className="mt-0.5 text-xs text-muted">{note}</div>}
    </div>
  );
}

export default async function CampaignsPage({
  searchParams,
}: {
  searchParams: Promise<{
    cycle?: string;
    office?: string;
    state?: string;
    sort?: string;
    q?: string;
    offset?: string;
  }>;
}) {
  const sp = await searchParams;
  const office = sp.office === "H" || sp.office === "S" ? sp.office : "";
  const sort = SORTS.some(([v]) => v === sp.sort) ? (sp.sort as string) : "receipts";
  const state = sp.state && STATE_NAME[sp.state.toUpperCase()] ? sp.state.toUpperCase() : "";
  const q = (sp.q ?? "").trim();
  const offset = Math.max(0, Number(sp.offset) || 0);
  const wanted = Number(sp.cycle) || undefined;

  let overview: CampaignOverviewResponse | null = null;
  let list: CampaignListResponse | null = null;
  let error: string | null = null;
  try {
    [overview, list] = await Promise.all([
      getCampaignOverview(wanted),
      getCampaigns({
        cycle: wanted,
        office: office || undefined,
        state: state || undefined,
        q: q || undefined,
        sort,
        limit: LIMIT,
        offset,
      }),
    ]);
  } catch (e) {
    error = e instanceof Error ? e.message : String(e);
  }

  const cycle = overview?.cycle ?? null;
  const href = (next: Record<string, string | number | undefined>) => {
    const merged: Record<string, string | number | undefined> = {
      cycle: cycle ?? undefined,
      office,
      state,
      sort: sort === "receipts" ? "" : sort,
      q,
      ...next,
    };
    const params = new URLSearchParams();
    for (const [k, v] of Object.entries(merged)) {
      if (v !== undefined && v !== "" && v !== 0) params.set(k, String(v));
    }
    const qs = params.toString();
    return qs ? `/campaigns?${qs}` : "/campaigns";
  };

  if (error) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-5 text-sm text-red-800">
        Couldn&apos;t reach the API ({error}).
      </div>
    );
  }
  if (!overview || !overview.totals || !list || cycle === null) {
    return (
      <div className="space-y-2">
        <h1 className="text-2xl font-semibold text-ink">Campaign money</h1>
        <p className="text-sm text-muted">No campaign finance data has been loaded yet.</p>
      </div>
    );
  }

  const t = overview.totals;
  const contests = overview.contests ?? [];
  const contestMax = Math.max(1, ...contests.map((c) => c.receipts + c.outside));
  const outsideMax = Math.max(
    1,
    ...list.campaigns.map((c) => c.outside_support + c.outside_oppose),
  );

  return (
    <div className="space-y-8">
      <div className="space-y-3">
        <h1 className="text-2xl font-semibold text-ink">Campaign money</h1>
        <p className="max-w-2xl text-sm text-muted">
          What candidates for the House and Senate raised and spent, where it came from, and
          what outside groups spent for or against them. From the Federal Election
          Commission&apos;s published filings
          {t.coverage_end ? `, covering reports through ${formatDate(t.coverage_end)}` : ""}.
        </p>
        <div className="text-sm">
          <Tabs
            options={overview.cycles.map((c) => [String(c), `${cycleLabel(c)} cycle`])}
            current={String(cycle)}
            hrefFor={(v) => href({ cycle: v, offset: undefined })}
          />
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-3">
        <Tile
          label="Raised by candidates"
          value={money(t.receipts)}
          note={`${t.candidates.toLocaleString()} candidates who reported money`}
        />
        <Tile
          label="Spent by outside groups"
          value={money(t.outside_support + t.outside_oppose)}
          note={`${money(t.outside_support)} supporting, ${money(t.outside_oppose)} opposing`}
        />
        <Tile
          label="From small donors"
          value={money(t.small_individual)}
          note="gifts of $200 or less, as a total"
        />
      </div>

      <section className="space-y-3 rounded-lg border border-slate-200 bg-white p-5">
        <h2 className="font-semibold text-ink">Where candidates&apos; money came from</h2>
        <SourceBar totals={t} height={14} />
        <SourceTable totals={t} />
      </section>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="space-y-3 rounded-lg border border-slate-200 bg-white p-5">
          <div>
            <h2 className="font-semibold text-ink">Costliest contests</h2>
            <p className="text-xs text-muted">
              Candidate fundraising plus outside spending. A state&apos;s Senate total counts
              everyone raising money for either seat, including senators not up this cycle.
            </p>
          </div>
          <ul className="space-y-2.5">
            {contests.map((c) => (
              <li key={`${c.state}-${c.office}-${c.district}`} className="text-sm">
                <div className="flex items-baseline justify-between gap-3">
                  <Link href={href({ state: c.state, office: c.office, offset: undefined })}>
                    {seatLabel(c)}
                  </Link>
                  <span className="tabular-nums text-ink">{money(c.receipts + c.outside)}</span>
                </div>
                <div
                  className="mt-1 h-1.5 rounded-sm bg-slate-600"
                  title={`${money(c.receipts)} raised by ${c.candidates} candidates, ${money(c.outside)} from outside groups`}
                  style={{ width: `${((c.receipts + c.outside) / contestMax) * 100}%` }}
                />
                <div className="mt-0.5 text-xs text-muted">
                  {money(c.receipts)} raised by candidates · {money(c.outside)} outside
                </div>
              </li>
            ))}
          </ul>
        </section>

        <section className="space-y-3 rounded-lg border border-slate-200 bg-white p-5">
          <div>
            <h2 className="font-semibold text-ink">Biggest outside spenders</h2>
            <p className="text-xs text-muted">
              Groups that spend on their own to help or hurt a candidate, such as super PACs
              and party committees. They may not coordinate with the campaign.
            </p>
          </div>
          <OutsideLegend />
          <SpenderList spenders={overview.spenders ?? []} />
        </section>
      </div>

      <section className="space-y-4" id="candidates">
        <h2 className="text-lg font-semibold text-ink">Candidates</h2>
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <Tabs
            options={OFFICES}
            current={office}
            hrefFor={(v) => `${href({ office: v, offset: undefined })}#candidates`}
          />
          <form action="/campaigns#candidates" className="flex flex-wrap items-center gap-2">
            <input type="hidden" name="cycle" value={cycle} />
            {office && <input type="hidden" name="office" value={office} />}
            {sort !== "receipts" && <input type="hidden" name="sort" value={sort} />}
            <select
              name="state"
              defaultValue={state}
              aria-label="State"
              className="rounded-md border border-slate-300 bg-white px-2 py-1.5"
            >
              <option value="">All states</option>
              {Object.entries(STATE_NAME)
                .sort((a, b) => a[1].localeCompare(b[1]))
                .map(([code, name]) => (
                  <option key={code} value={code}>
                    {name}
                  </option>
                ))}
            </select>
            <input
              type="search"
              name="q"
              defaultValue={q}
              placeholder="Candidate name"
              aria-label="Candidate name"
              className="w-40 rounded-md border border-slate-300 bg-white px-2 py-1.5"
            />
            <button className="rounded-md border border-slate-300 bg-white px-3 py-1.5 hover:bg-slate-100">
              Filter
            </button>
          </form>
        </div>
        <div className="text-sm">
          <Tabs
            options={SORTS}
            current={sort}
            hrefFor={(v) =>
              `${href({ sort: v === "receipts" ? "" : v, offset: undefined })}#candidates`
            }
          />
        </div>
        {sort === "small_share" && (
          <p className="text-xs text-muted">
            Ranked by the share of money from gifts of $200 or less, among campaigns that
            raised at least $500,000.
          </p>
        )}
        <SourceLegend />

        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
          <table className="w-full min-w-[640px] text-sm">
            <thead className="text-left text-xs uppercase tracking-wide text-muted">
              <tr>
                <th className="px-4 py-2 font-medium">Candidate</th>
                <th className="px-4 py-2 text-right font-medium">Raised</th>
                <th className="w-[28%] px-4 py-2 font-medium">Where it came from</th>
                <th className="w-[24%] px-4 py-2 font-medium">Outside groups</th>
              </tr>
            </thead>
            <tbody>
              {list.campaigns.map((c) => (
                <tr key={c.cand_id} className="border-t border-slate-100 align-top">
                  <td className="px-4 py-2.5">
                    <PartyDot party={c.party} />
                    <CandidateLink c={c} />
                    <div className="text-xs text-muted">
                      {shortSeat(c)}
                      {c.status ? ` · ${c.status === "open" ? "open seat" : c.status}` : ""}
                    </div>
                  </td>
                  <td className="px-4 py-2.5 text-right tabular-nums">
                    {money(c.receipts)}
                    <div className="text-xs text-muted">{money(c.cash_on_hand)} left</div>
                  </td>
                  <td className="px-4 py-2.5">
                    <div className="pt-1.5">
                      <SourceBar totals={c} />
                    </div>
                  </td>
                  <td className="px-4 py-2.5">
                    <div className="pt-1.5">
                      <OutsideBar
                        support={c.outside_support}
                        oppose={c.outside_oppose}
                        max={outsideMax}
                      />
                    </div>
                  </td>
                </tr>
              ))}
              {list.campaigns.length === 0 && (
                <tr>
                  <td colSpan={4} className="px-4 py-6 text-center text-muted">
                    No candidates match.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        {list.total > LIMIT && (
          <div className="flex items-center justify-between text-sm">
            <span className="text-muted">
              {offset + 1}–{Math.min(offset + LIMIT, list.total)} of{" "}
              {list.total.toLocaleString()}
            </span>
            <span className="flex gap-4">
              {offset > 0 && (
                <Link href={`${href({ offset: Math.max(0, offset - LIMIT) })}#candidates`}>
                  ← Previous
                </Link>
              )}
              {offset + LIMIT < list.total && (
                <Link href={`${href({ offset: offset + LIMIT })}#candidates`}>Next →</Link>
              )}
            </span>
          </div>
        )}
      </section>

      {overview.source_url && (
        <p className="text-xs text-muted">
          Source: FEC bulk data (candidate summaries and independent expenditures). Presidential
          campaigns are not included yet.
        </p>
      )}
    </div>
  );
}
