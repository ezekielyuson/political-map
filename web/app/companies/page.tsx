import Link from "next/link";
import { Tabs, cycleLabel, money } from "@/components/campaign-bits";
import { CompanyMethod, LeanTrack, leanScaleColor, leanText } from "@/components/company-bits";
import { LeanBar, LeanLegend } from "@/components/donor-bits";
import { getCompanies } from "@/lib/api";
import type { Company, CompanyListResponse } from "@/lib/types";

export const dynamic = "force-dynamic";
export const metadata = { title: "Companies — PGE" };

const SORTS = [
  ["total", "Most given"],
  ["dem", "Most Democratic"],
  ["rep", "Most Republican"],
  ["pac", "Biggest company PAC"],
];

// One row per sector, one dot per company, placed by how its people's
// money split. Dot area follows the amount given.
function SectorChart({ companies, sectors }: { companies: Company[]; sectors: string[] }) {
  const W = 720;
  const LEFT = 170;
  const ROW = 44;
  const H = sectors.length * ROW + 34;
  const ranked = companies.filter((c) => c.staff.lean !== null);
  const max = Math.max(1, ...ranked.map((c) => c.staff.donors));
  const x = (lean: number) => LEFT + 14 + ((lean + 1) / 2) * (W - LEFT - 28);
  return (
    <div className="overflow-x-auto">
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="w-full min-w-[560px]"
        role="img"
        aria-label="Each company placed between all-Democratic and all-Republican giving, by sector"
      >
        <line x1={x(0)} x2={x(0)} y1={6} y2={H - 28} stroke="#94a3b8" strokeDasharray="3 3" />
        {sectors.map((s, i) => (
          <g key={s}>
            <line x1={LEFT} x2={W} y1={i * ROW + 28} y2={i * ROW + 28} stroke="#e2e8f0" />
            <text x={0} y={i * ROW + 32} fontSize="12" fill="#334155">
              {s}
            </text>
          </g>
        ))}
        {ranked
          .sort((a, b) => b.staff.donors - a.staff.donors)
          .map((c) => (
            <a key={c.slug} href={`/companies/${c.slug}`}>
              <circle
                cx={x(c.staff.lean as number)}
                cy={sectors.indexOf(c.sector) * ROW + 28}
                r={4 + 12 * Math.sqrt(c.staff.donors / max)}
                fill={leanScaleColor(c.staff.lean)}
                fillOpacity={0.85}
                stroke="#fff"
                strokeWidth={1.5}
              >
                <title>{`${c.name}: ${leanText(c.staff)}, ${money(c.staff.total)} from ${c.staff.donors.toLocaleString()} employees`}</title>
              </circle>
            </a>
          ))}
        <text x={x(-1)} y={H - 8} fontSize="11" fill="#2563eb">
          ← Every donor on the Democratic side
        </text>
        <text x={x(0)} y={H - 8} fontSize="11" fill="#64748b" textAnchor="middle">
          Even
        </text>
        <text x={x(1)} y={H - 8} fontSize="11" fill="#dc2626" textAnchor="end">
          Every donor on the Republican side →
        </text>
      </svg>
    </div>
  );
}

export default async function CompaniesPage({
  searchParams,
}: {
  searchParams: Promise<{ cycle?: string; sector?: string; sort?: string }>;
}) {
  const sp = await searchParams;
  const sort = SORTS.some(([v]) => v === sp.sort) ? (sp.sort as string) : "total";
  const wanted = Number(sp.cycle) || undefined;

  let all: CompanyListResponse | null = null;
  let error: string | null = null;
  try {
    all = await getCompanies({ cycle: wanted, sort });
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
  if (!all || all.cycle === null) {
    return (
      <div className="space-y-2">
        <h1 className="text-2xl font-semibold text-ink">Companies</h1>
        <p className="text-sm">
          <Link href="/companies/map">See company money on a map, state by state →</Link>
        </p>
        <p className="text-sm text-muted">No company data has been loaded yet.</p>
      </div>
    );
  }

  const cycle = all.cycle;
  const sector = all.sectors.includes(sp.sector ?? "") ? (sp.sector as string) : "";
  const companies = sector ? all.companies.filter((c) => c.sector === sector) : all.companies;
  const href = (next: Record<string, string | undefined>) => {
    const merged = { cycle: String(cycle), sector, sort: sort === "total" ? "" : sort, ...next };
    const params = new URLSearchParams();
    for (const [k, v] of Object.entries(merged)) if (v) params.set(k, v);
    return `/companies?${params.toString()}`;
  };

  return (
    <div className="space-y-8">
      <div className="space-y-3">
        <h1 className="text-2xl font-semibold text-ink">Companies</h1>
        <p className="max-w-2xl text-sm text-muted">
          How the people who work at {all.companies.length} of the largest and best-known
          companies give to federal politics, and what each company&apos;s own PAC gives to
          candidates. Built from the Federal Election Commission&apos;s records, using the
          employer each donor reported.
        </p>
        <div className="text-sm">
          <Tabs
            options={all.cycles.map((c) => [String(c), `${cycleLabel(c)} cycle`])}
            current={String(cycle)}
            hrefFor={(v) => href({ cycle: v })}
          />
        </div>
      </div>

      <section className="space-y-3 rounded-lg border border-slate-200 bg-white p-5">
        <div>
          <h2 className="font-semibold text-ink">Where each company&apos;s employees sit</h2>
          <p className="text-xs text-muted">
            One dot per company, placed by the share of its employee donors on each side.
            Executives are left out here and shown separately below. Bigger dots have more
            donors. Hover for the name, or tap to open the company.
          </p>
        </div>
        <SectorChart companies={[...all.companies]} sectors={all.sectors} />
      </section>

      <section className="space-y-4" id="list">
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <Tabs
            options={SORTS}
            current={sort}
            hrefFor={(v) => `${href({ sort: v === "total" ? "" : v })}#list`}
          />
        </div>
        <div className="text-sm">
          <Tabs
            options={[["", "All sectors"], ...all.sectors.map((s) => [s, s])]}
            current={sector}
            hrefFor={(v) => `${href({ sector: v })}#list`}
          />
        </div>
        <LeanLegend />

        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
          <table className="w-full min-w-[720px] text-sm">
            <thead className="text-left text-xs uppercase tracking-wide text-muted">
              <tr>
                <th className="px-4 py-2 font-medium">Company</th>
                <th className="px-4 py-2 text-right font-medium">Employees gave</th>
                <th className="w-[24%] px-4 py-2 font-medium">Blue to red, by people</th>
                <th className="w-[18%] px-4 py-2 font-medium">Executives&apos; dollars</th>
                <th className="w-[18%] px-4 py-2 font-medium">Company PAC&apos;s dollars</th>
              </tr>
            </thead>
            <tbody>
              {companies.map((c) => (
                <tr key={c.slug} className="border-t border-slate-100 align-top">
                  <td className="px-4 py-2.5">
                    <Link href={`/companies/${c.slug}?cycle=${cycle}`} className="font-medium">
                      {c.name}
                    </Link>
                    <div className="text-xs text-muted">{c.sector}</div>
                  </td>
                  <td className="px-4 py-2.5 text-right tabular-nums">
                    {money(c.staff.total)}
                    <div className="text-xs text-muted">
                      {c.staff.donors.toLocaleString()} people
                    </div>
                  </td>
                  <td className="px-4 py-2.5">
                    <div className="pt-1">
                      <LeanTrack split={c.staff} label={c.name} />
                    </div>
                    <div className="mt-1 text-xs text-muted">{leanText(c.staff)}</div>
                  </td>
                  <td className="px-4 py-2.5">
                    {c.executives.total > 0 ? (
                      <>
                        <div className="pt-1.5">
                          <LeanBar split={c.executives} />
                        </div>
                        <div className="mt-1 text-xs text-muted">
                          {money(c.executives.total)} from {c.executives.donors.toLocaleString()}
                        </div>
                      </>
                    ) : (
                      <span className="text-xs text-muted">None on record</span>
                    )}
                  </td>
                  <td className="px-4 py-2.5">
                    {c.pac.total > 0 ? (
                      <>
                        <div className="pt-1.5">
                          <LeanBar split={c.pac} />
                        </div>
                        <div className="mt-1 text-xs text-muted">
                          {money(c.pac.total)} to candidates
                        </div>
                      </>
                    ) : (
                      <span className="text-xs text-muted">No PAC gifts</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <CompanyMethod />
    </div>
  );
}
