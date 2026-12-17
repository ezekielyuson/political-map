import Link from "next/link";
import { Tabs, Tile, cycleLabel, money, pct } from "@/components/campaign-bits";
import {
  LeanBar,
  LeanLegend,
  Method,
  kindLabel,
  leanColor,
  leanLabel,
  leanSummary,
} from "@/components/donor-bits";
import { getDonorOverview, getDonors } from "@/lib/api";
import { STATE_NAME } from "@/lib/states";
import type { DonorListResponse, DonorOverviewResponse } from "@/lib/types";

export const dynamic = "force-dynamic";
export const metadata = { title: "Biggest donors — PGE" };

const LIMIT = 50;
const LEANS = [
  ["", "Everyone"],
  ["rep", "Mostly Republican side"],
  ["dem", "Mostly Democratic side"],
  ["mixed", "Split or unclear"],
];

export default async function DonorsPage({
  searchParams,
}: {
  searchParams: Promise<{
    cycle?: string;
    lean?: string;
    state?: string;
    q?: string;
    offset?: string;
  }>;
}) {
  const sp = await searchParams;
  const lean = LEANS.some(([v]) => v && v === sp.lean) ? (sp.lean as string) : "";
  const state = sp.state && STATE_NAME[sp.state.toUpperCase()] ? sp.state.toUpperCase() : "";
  const q = (sp.q ?? "").trim();
  const offset = Math.max(0, Number(sp.offset) || 0);
  const wanted = Number(sp.cycle) || undefined;

  let overview: DonorOverviewResponse | null = null;
  let list: DonorListResponse | null = null;
  let error: string | null = null;
  try {
    [overview, list] = await Promise.all([
      getDonorOverview(wanted),
      getDonors({
        cycle: wanted,
        lean: lean || undefined,
        state: state || undefined,
        q: q || undefined,
        limit: LIMIT,
        offset,
      }),
    ]);
  } catch (e) {
    error = e instanceof Error ? e.message : String(e);
  }

  if (error) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-5 text-sm text-red-800">
        Couldn&apos;t reach the API ({error}).
      </div>
    );
  }
  const cycle = overview?.cycle ?? null;
  if (!overview || !overview.totals || !list || cycle === null) {
    return (
      <div className="space-y-2">
        <h1 className="text-2xl font-semibold text-ink">Biggest donors</h1>
        <p className="text-sm text-muted">No donor data has been loaded yet.</p>
      </div>
    );
  }

  const href = (next: Record<string, string | number | undefined>) => {
    const merged: Record<string, string | number | undefined> = { cycle, lean, state, q, ...next };
    const params = new URLSearchParams();
    for (const [k, v] of Object.entries(merged)) {
      if (v !== undefined && v !== "" && v !== 0) params.set(k, String(v));
    }
    return `/donors?${params.toString()}`;
  };

  const t = overview.totals;
  const committees = overview.committees;
  const committeeMax = Math.max(1, ...committees.map((c) => c.amount));
  const donorMax = Math.max(1, ...list.donors.map((d) => d.total));
  const filtered = Boolean(lean || state || q);

  return (
    <div className="space-y-8">
      <div className="space-y-3">
        <h1 className="text-2xl font-semibold text-ink">Biggest donors</h1>
        <p className="max-w-2xl text-sm text-muted">
          Everyone who gave $1 million or more to federal political committees in a two-year
          election cycle, and which side that money worked for. Built from the Federal
          Election Commission&apos;s published record of individual contributions. The FEC
          does not record wealth, so this is a list of the biggest givers rather than a list
          of billionaires.
        </p>
        <div className="text-sm">
          <Tabs
            options={overview.cycles.map((c) => [String(c), `${cycleLabel(c)} cycle`])}
            current={String(cycle)}
            hrefFor={(v) => `/donors?cycle=${v}`}
          />
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-3">
        <Tile
          label="Gave $1 million or more"
          value={`${t.donors.toLocaleString()} people`}
          note={`${money(t.total)} between them`}
        />
        <Tile
          label="To the Republican side"
          value={money(t.to_rep)}
          note={`${pct(t.to_rep, t.total)} of the total`}
        />
        <Tile
          label="To the Democratic side"
          value={money(t.to_dem)}
          note={`${pct(t.to_dem, t.total)} of the total · ${pct(t.to_unknown, t.total)} unclear`}
        />
      </div>

      <section className="space-y-3 rounded-lg border border-slate-200 bg-white p-5">
        <h2 className="font-semibold text-ink">Where the {money(t.total)} went</h2>
        <LeanBar split={t} height={14} />
        <LeanLegend />
      </section>

      <section className="space-y-3 rounded-lg border border-slate-200 bg-white p-5">
        <div>
          <h2 className="font-semibold text-ink">Committees that took in the most</h2>
          <p className="text-xs text-muted">
            Money from the people on this page only. Most of it goes to super PACs, which can
            accept gifts of any size.
          </p>
        </div>
        <ul className="grid grid-cols-1 gap-x-8 gap-y-2.5 lg:grid-cols-2">
          {committees.map((c) => (
            <li key={c.cmte_id} className="min-w-0 text-sm">
              <div className="flex items-baseline justify-between gap-3">
                <span className="min-w-0 truncate text-ink" title={c.cmte_name}>
                  {c.cmte_name}
                </span>
                <span className="tabular-nums text-ink">{money(c.amount)}</span>
              </div>
              <div
                className="mt-1 h-1.5 rounded-sm"
                style={{
                  width: `${Math.max(1, (c.amount / committeeMax) * 100)}%`,
                  backgroundColor: leanColor(c.lean),
                }}
              />
              <div className="mt-0.5 text-xs text-muted">
                {kindLabel(c.cmte_kind)} · {leanLabel(c)} · {c.donors}{" "}
                {c.donors === 1 ? "donor" : "donors"}
              </div>
            </li>
          ))}
        </ul>
      </section>

      <section className="space-y-4" id="donors">
        <h2 className="text-lg font-semibold text-ink">Donors</h2>
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <Tabs
            options={LEANS}
            current={lean}
            hrefFor={(v) => `${href({ lean: v, offset: undefined })}#donors`}
          />
          <form action="/donors#donors" className="flex flex-wrap items-center gap-2">
            <input type="hidden" name="cycle" value={cycle} />
            {lean && <input type="hidden" name="lean" value={lean} />}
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
              placeholder="Name or employer"
              aria-label="Name or employer"
              className="w-44 rounded-md border border-slate-300 bg-white px-2 py-1.5"
            />
            <button className="rounded-md border border-slate-300 bg-white px-3 py-1.5 hover:bg-slate-100">
              Filter
            </button>
          </form>
        </div>
        <LeanLegend />

        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
          <table className="w-full min-w-[640px] text-sm">
            <thead className="text-left text-xs uppercase tracking-wide text-muted">
              <tr>
                {!filtered && <th className="w-10 px-4 py-2 font-medium">#</th>}
                <th className="px-4 py-2 font-medium">Donor</th>
                <th className="px-4 py-2 text-right font-medium">Gave</th>
                <th className="w-[36%] px-4 py-2 font-medium">Which side it went to</th>
              </tr>
            </thead>
            <tbody>
              {list.donors.map((d, i) => (
                <tr key={d.donor_id} className="border-t border-slate-100 align-top">
                  {!filtered && (
                    <td className="px-4 py-2.5 tabular-nums text-muted">{offset + i + 1}</td>
                  )}
                  <td className="px-4 py-2.5">
                    <Link href={`/donors/${d.donor_id}?cycle=${cycle}`}>{d.name}</Link>
                    <div className="text-xs text-muted">
                      {[d.employer, [d.city, d.state].filter(Boolean).join(", ")]
                        .filter(Boolean)
                        .join(" · ")}
                    </div>
                  </td>
                  <td className="px-4 py-2.5 text-right tabular-nums">
                    {money(d.total)}
                    <div className="text-xs text-muted">
                      {d.committees} {d.committees === 1 ? "committee" : "committees"}
                    </div>
                  </td>
                  <td className="px-4 py-2.5">
                    <div className="pt-1.5">
                      <LeanBar split={d} max={donorMax} />
                    </div>
                    <div className="mt-1 text-xs text-muted">{leanSummary(d)}</div>
                  </td>
                </tr>
              ))}
              {list.donors.length === 0 && (
                <tr>
                  <td colSpan={4} className="px-4 py-6 text-center text-muted">
                    No donors match.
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
                <Link href={`${href({ offset: Math.max(0, offset - LIMIT) })}#donors`}>
                  ← Previous
                </Link>
              )}
              {offset + LIMIT < list.total && (
                <Link href={`${href({ offset: offset + LIMIT })}#donors`}>Next →</Link>
              )}
            </span>
          </div>
        )}
      </section>

      <Method />
    </div>
  );
}
