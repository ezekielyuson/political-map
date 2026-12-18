import Link from "next/link";
import { PartyDot, Tabs, Tile, cycleLabel } from "@/components/campaign-bits";
import { CompanyMoneyMap } from "@/components/company-map";
import { dollars, percent } from "@/lib/company-money";
import { getCompanyMap, getCompanyState } from "@/lib/api";
import { STATE_NAME } from "@/lib/states";
import type { CompanyMapResponse, CompanyStateResponse } from "@/lib/types";

export const dynamic = "force-dynamic";
export const metadata = { title: "Company money by state — PGE" };

const DEM = "#2563eb";
const REP = "#dc2626";
const OTHER = "#b6bec8";

function SplitBar({ dem, rep, total, width }: { dem: number; rep: number; total: number; width: number }) {
  const other = Math.max(0, total - dem - rep);
  return (
    <div className="mt-1 flex h-1.5 overflow-hidden rounded-sm" style={{ width: `${Math.max(2, width)}%` }}>
      <div style={{ flex: dem, backgroundColor: DEM }} />
      <div style={{ flex: rep, backgroundColor: REP }} />
      <div style={{ flex: other, backgroundColor: OTHER }} />
    </div>
  );
}

function seat(c: { office: string; district: string | null }): string {
  return c.office === "S" ? "Senate" : `House ${c.district && c.district !== "00" ? Number(c.district) : "at large"}`;
}

export default async function CompanyMapPage({
  searchParams,
}: {
  searchParams: Promise<{ cycle?: string; company?: string; sector?: string; state?: string; measure?: string }>;
}) {
  const sp = await searchParams;
  const measure = sp.measure === "amount" ? "amount" : "share";
  const state = sp.state?.toUpperCase();
  let data: CompanyMapResponse | null = null;
  let detail: CompanyStateResponse | null = null;
  let error: string | null = null;
  try {
    data = await getCompanyMap({
      cycle: sp.cycle ? Number(sp.cycle) : undefined,
      slug: sp.company,
      sector: sp.company ? undefined : sp.sector,
    });
    if (state && data.cycle) detail = await getCompanyState(state, data.cycle);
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
  if (!data || !data.cycle) {
    return (
      <div className="space-y-2">
        <h1 className="text-2xl font-semibold text-ink">Company money by state</h1>
        <p className="text-sm text-muted">No company data has been loaded yet.</p>
      </div>
    );
  }

  const cycle = data.cycle;
  const href = (over: Record<string, string | undefined>) => {
    const q = new URLSearchParams();
    const all = { cycle: String(cycle), company: sp.company, sector: sp.company ? undefined : sp.sector, state, measure, ...over };
    for (const [k, v] of Object.entries(all)) if (v) q.set(k, v);
    return `/companies/map?${q.toString()}`;
  };
  const subject = data.company?.name ?? (data.sector ? `${data.sector} companies` : "tracked companies");
  const total = data.states.reduce((sum, s) => sum + s.amount, 0);
  const ranked = [...data.states]
    .filter((s) => STATE_NAME[s.state])
    .sort((a, b) => (measure === "share" ? (b.share ?? 0) - (a.share ?? 0) : b.amount - a.amount));
  const maxRank = Math.max(1e-9, ...ranked.map((s) => (measure === "share" ? (s.share ?? 0) : s.amount)));
  const hrefFor = Object.fromEntries(
    [...Object.keys(STATE_NAME)].map((code) => [code, href({ state: code })]),
  );
  const maxCompany = Math.max(1, ...(detail?.companies ?? []).map((c) => c.amount));
  const maxCand = Math.max(1, ...(detail?.candidates ?? []).map((c) => c.amount));

  return (
    <div className="space-y-8">
      <div className="space-y-3">
        <p className="text-sm">
          <Link href="/companies">← Companies</Link>
        </p>
        <h1 className="text-2xl font-semibold text-ink">Company money by state</h1>
        <p className="max-w-2xl text-sm text-muted">
          How much the employees and PACs of {data.companies.length} large companies gave to the
          campaigns of each state&apos;s House and Senate candidates, and how big a part of those
          campaigns&apos; money that is. Pick a company to see where its money goes, or click a
          state to see which companies matter most there.
        </p>
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <Tabs
            options={data.cycles.map((c) => [String(c), cycleLabel(c)])}
            current={String(cycle)}
            hrefFor={(v) => href({ cycle: v })}
          />
          <Tabs
            options={[
              ["share", "Share of state's campaign money"],
              ["amount", "Dollars"],
            ]}
            current={measure}
            hrefFor={(v) => href({ measure: v })}
          />
        </div>
        <form action="/companies/map" className="flex flex-wrap items-center gap-2 text-sm">
          <input type="hidden" name="cycle" value={cycle} />
          <input type="hidden" name="measure" value={measure} />
          {state && <input type="hidden" name="state" value={state} />}
          <label className="text-muted" htmlFor="company">
            Company
          </label>
          <select
            id="company"
            name="company"
            defaultValue={sp.company ?? ""}
            className="rounded-md border border-slate-300 bg-white px-2 py-1"
          >
            <option value="">All companies</option>
            {data.companies.map((c) => (
              <option key={c.slug} value={c.slug}>
                {c.name}
              </option>
            ))}
          </select>
          <label className="text-muted" htmlFor="sector">
            or sector
          </label>
          <select
            id="sector"
            name="sector"
            defaultValue={sp.company ? "" : (sp.sector ?? "")}
            className="rounded-md border border-slate-300 bg-white px-2 py-1"
          >
            <option value="">All sectors</option>
            {data.sectors.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
          <button type="submit" className="rounded-md bg-ink px-3 py-1 text-white">
            Show
          </button>
          {(sp.company || sp.sector) && (
            <Link href={href({ company: undefined, sector: undefined })}>Clear</Link>
          )}
        </form>
      </div>

      <div className="grid gap-3 sm:grid-cols-3">
        <Tile
          label={`From ${subject}`}
          value={dollars(total)}
          note={`to House and Senate candidates, ${cycleLabel(cycle)}`}
        />
        <Tile
          label="Biggest share"
          value={ranked.length ? (STATE_NAME[[...data.states].sort((a, b) => (b.share ?? 0) - (a.share ?? 0))[0].state] ?? "—") : "—"}
          note={
            data.states.length
              ? `${percent([...data.states].sort((a, b) => (b.share ?? 0) - (a.share ?? 0))[0].share)} of what its candidates raised`
              : undefined
          }
        />
        <Tile
          label="Most dollars"
          value={data.states[0] ? (STATE_NAME[data.states[0].state] ?? data.states[0].state) : "—"}
          note={data.states[0] ? dollars(data.states[0].amount) : undefined}
        />
      </div>

      <div className="grid gap-6 lg:grid-cols-[1.6fr_1fr]">
        <section className="min-w-0 space-y-2">
          <h2 className="font-semibold text-ink">
            {measure === "share"
              ? `Share of each state's campaign money that came from ${subject}`
              : `Dollars from ${subject} to each state's candidates`}
          </h2>
          <CompanyMoneyMap
            states={data.states}
            measure={measure}
            selected={state}
            hrefFor={hrefFor}
            subject={subject}
          />
        </section>
        <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-4">
          <h2 className="font-semibold text-ink">Top states</h2>
          <ul className="mt-2 space-y-2">
            {ranked.slice(0, 12).map((s) => (
              <li key={s.state} className="text-sm">
                <div className="flex items-baseline justify-between gap-3">
                  <Link href={href({ state: s.state })} scroll={false}>
                    {STATE_NAME[s.state]}
                  </Link>
                  <span className="whitespace-nowrap tabular-nums text-ink">
                    {measure === "share" ? percent(s.share) : dollars(s.amount)}
                    <span className="text-xs text-muted">
                      {" "}
                      · {measure === "share" ? dollars(s.amount) : percent(s.share)}
                    </span>
                  </span>
                </div>
                <SplitBar
                  dem={s.to_dem}
                  rep={s.to_rep}
                  total={s.amount}
                  width={((measure === "share" ? (s.share ?? 0) : s.amount) / maxRank) * 100}
                />
                {s.top && <div className="mt-0.5 text-xs text-muted">Largest: {s.top.name}</div>}
              </li>
            ))}
          </ul>
          <p className="mt-3 flex flex-wrap gap-x-3 text-xs text-muted">
            <span><span className="mr-1 inline-block h-2 w-2 rounded-sm" style={{ backgroundColor: DEM }} />to Democrats</span>
            <span><span className="mr-1 inline-block h-2 w-2 rounded-sm" style={{ backgroundColor: REP }} />to Republicans</span>
            <span><span className="mr-1 inline-block h-2 w-2 rounded-sm" style={{ backgroundColor: OTHER }} />other</span>
          </p>
        </section>
      </div>

      {data.company && data.home.length > 0 && (
        <section className="rounded-lg border border-slate-200 bg-white p-4 text-sm">
          <h2 className="font-semibold text-ink">Where {data.company.name}&apos;s donors live</h2>
          <p className="mb-2 text-xs text-muted">
            All political gifts by people who named the company as their employer, by the state
            they gave from. <Link href={`/companies/${data.company.slug}`}>Company page →</Link>
          </p>
          <p className="flex flex-wrap gap-x-4 gap-y-1">
            {data.home.slice(0, 10).map((h) => (
              <span key={h.state} className="whitespace-nowrap">
                {STATE_NAME[h.state] ?? h.state}{" "}
                <span className="tabular-nums text-muted">
                  {dollars(h.amount)} · {h.donors.toLocaleString()} people
                </span>
              </span>
            ))}
          </p>
        </section>
      )}

      {detail && state && (
        <section id="state" className="space-y-4">
          <div>
            <h2 className="text-xl font-semibold text-ink">{STATE_NAME[state] ?? state}</h2>
            <p className="max-w-3xl text-sm text-muted">
              {detail.companies_total} tracked companies gave {dollars(detail.total)} to this
              state&apos;s House and Senate candidates in {cycleLabel(cycle)},{" "}
              {percent(detail.share)} of the {dollars(detail.raised)} those candidates raised.{" "}
              <Link href={`/map?state=${state}`}>Open {STATE_NAME[state] ?? state} on the map →</Link>
            </p>
          </div>
          <div className="grid gap-6 lg:grid-cols-2">
            <div className="min-w-0 rounded-lg border border-slate-200 bg-white p-4">
              <h3 className="font-medium text-ink">Companies giving the most here</h3>
              <ul className="mt-2 space-y-2">
                {detail.companies.slice(0, 15).map((c) => (
                  <li key={c.slug} className="text-sm">
                    <div className="flex items-baseline justify-between gap-3">
                      <span className="min-w-0 truncate">
                        <Link href={href({ company: c.slug, sector: undefined })}>{c.name}</Link>
                        <span className="text-xs text-muted"> · {c.sector}</span>
                      </span>
                      <span className="whitespace-nowrap tabular-nums text-ink">{dollars(c.amount)}</span>
                    </div>
                    <SplitBar dem={c.to_dem} rep={c.to_rep} total={c.amount} width={(c.amount / maxCompany) * 100} />
                    <div className="mt-0.5 text-xs text-muted">
                      {dollars(c.people)} from employees, {dollars(c.pac)} from its PAC ·{" "}
                      {c.candidates} {c.candidates === 1 ? "candidate" : "candidates"}
                    </div>
                  </li>
                ))}
              </ul>
            </div>
            <div className="min-w-0 rounded-lg border border-slate-200 bg-white p-4">
              <h3 className="font-medium text-ink">Candidates receiving the most company money</h3>
              <ul className="mt-2 space-y-2">
                {detail.candidates.slice(0, 15).map((c) => (
                  <li key={c.cand_id} className="text-sm">
                    <div className="flex items-baseline justify-between gap-3">
                      <span className="min-w-0 truncate">
                        <PartyDot party={c.party} />
                        {c.politician_id ? (
                          <Link href={`/nodes/${encodeURIComponent(c.politician_id)}`}>{c.name}</Link>
                        ) : (
                          <Link href={`/campaigns/${c.cand_id}`}>{c.name}</Link>
                        )}
                        <span className="text-xs text-muted"> · {seat(c)}</span>
                      </span>
                      <span className="whitespace-nowrap tabular-nums text-ink">
                        {dollars(c.amount)}
                        {c.share !== null && (
                          <span className="text-xs text-muted"> · {percent(c.share)} of raised</span>
                        )}
                      </span>
                    </div>
                    <div
                      className="mt-1 h-1.5 rounded-sm"
                      style={{ width: `${Math.max(2, (c.amount / maxCand) * 100)}%`, backgroundColor: "#2c9683" }}
                    />
                    <div className="mt-0.5 text-xs text-muted">
                      {c.companies} {c.companies === 1 ? "company" : "companies"} · most from{" "}
                      {c.top.map((t) => `${t.name} (${dollars(t.amount)})`).join(", ")}
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </section>
      )}

      <details className="rounded-lg border border-slate-200 bg-white p-4 text-sm text-muted">
        <summary className="cursor-pointer font-medium text-ink">How this is worked out</summary>
        <ul className="mt-3 list-disc space-y-1.5 pl-5">
          <li>
            The money counted is gifts from people who named the company as their employer, plus
            gifts from the company&apos;s own PAC, to a candidate&apos;s campaign committee, as
            reported to the FEC. Companies cannot give to candidates directly.
          </li>
          <li>
            A state&apos;s figure is the total for everyone running for House or Senate there.
            The share divides that by everything those candidates raised from all sources.
          </li>
          <li>
            Money to parties, super PACs and joint fundraising committees is not tied to a state
            and is left out, as is lobbying spending, so this understates a company&apos;s reach.
            {data.presidential > 0 &&
              ` Another ${dollars(data.presidential)} went to presidential candidates.`}
          </li>
          <li>
            Employees give their own money by their own choice; it is not the company&apos;s.
            Only {data.companies.length} large companies are tracked, so a state&apos;s biggest
            local employer may be missing.
          </li>
          <li>
            Cities are not shown: federal filings tie money to candidates and states, not to
            city governments, whose campaign money is reported separately in each city.
          </li>
          <li>Giving money does not show that a company controls how anyone votes.</li>
        </ul>
      </details>
    </div>
  );
}
