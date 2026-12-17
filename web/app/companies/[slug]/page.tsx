import Link from "next/link";
import { notFound } from "next/navigation";
import { PartyDot, cycleLabel, fullMoney, money } from "@/components/campaign-bits";
import { CompanyMethod, LeanTrack, leanText } from "@/components/company-bits";
import { LeanBar, LeanLegend, kindLabel, leanColor, leanSummary } from "@/components/donor-bits";
import { getCompany } from "@/lib/api";
import type { CompanyRecipient, GivingSplit } from "@/lib/types";

export const dynamic = "force-dynamic";

export async function generateMetadata({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  const data = await getCompany(slug).catch(() => null);
  return { title: data ? `${data.name} — political giving` : "Company" };
}

function SplitRow({
  label,
  note,
  split,
  people = true,
}: {
  label: string;
  note: string;
  split: GivingSplit;
  people?: boolean;
}) {
  return (
    <div className="grid items-center gap-x-4 gap-y-1 sm:grid-cols-[12rem_1fr_11rem]">
      <div>
        <div className="text-sm font-medium text-ink">{label}</div>
        <div className="text-xs text-muted">{note}</div>
      </div>
      {split.total > 0 ? <LeanBar split={split} height={12} /> : <div className="h-3 rounded-sm bg-slate-100" />}
      <div className="text-sm tabular-nums text-ink sm:text-right">
        {money(split.total)}
        {people && <div className="text-xs text-muted">{leanText(split)}</div>}
      </div>
    </div>
  );
}

function Recipients({
  title,
  note,
  rows,
  candidates = false,
}: {
  title: string;
  note?: string;
  rows: CompanyRecipient[];
  candidates?: boolean;
}) {
  if (rows.length === 0) return null;
  const max = Math.max(1, ...rows.map((r) => r.amount));
  return (
    <div className="min-w-0 space-y-2">
      <div>
        <h3 className="text-sm font-semibold text-ink">{title}</h3>
        {note && <p className="text-xs text-muted">{note}</p>}
      </div>
      <ul className="space-y-2">
        {rows.slice(0, 10).map((r) => (
          <li key={r.recipient_id} className="min-w-0 text-sm">
            <div className="flex items-baseline justify-between gap-3">
              <span className="min-w-0 truncate text-ink" title={r.name}>
                {candidates ? (
                  <>
                    <PartyDot party={r.lean} />
                    <Link href={`/campaigns/${r.recipient_id}`}>{r.name}</Link>
                  </>
                ) : (
                  r.name
                )}
              </span>
              <span className="tabular-nums text-ink">{money(r.amount)}</span>
            </div>
            <div
              className="mt-1 h-1.5 rounded-sm"
              style={{
                width: `${Math.max(1, (r.amount / max) * 100)}%`,
                backgroundColor: leanColor(r.lean),
              }}
            />
            {!candidates && (
              <div className="mt-0.5 text-xs text-muted">
                {kindLabel(r.kind)} · {r.gifts.toLocaleString()} {r.gifts === 1 ? "gift" : "gifts"}
              </div>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

export default async function CompanyPage({
  params,
  searchParams,
}: {
  params: Promise<{ slug: string }>;
  searchParams: Promise<{ cycle?: string }>;
}) {
  const { slug } = await params;
  const data = await getCompany(slug);
  if (!data) notFound();
  const wanted = Number((await searchParams).cycle);
  const cycles = [...data.cycles].sort(
    (a, b) => Number(b.cycle === wanted) - Number(a.cycle === wanted) || b.cycle - a.cycle,
  );

  return (
    <div className="space-y-8">
      <div className="space-y-1">
        <Link href={`/companies${cycles[0] ? `?cycle=${cycles[0].cycle}` : ""}`} className="text-sm">
          ← Companies
        </Link>
        <h1 className="text-2xl font-semibold text-ink">{data.name}</h1>
        <p className="text-sm text-muted">{data.sector}</p>
      </div>

      {cycles.length === 0 && (
        <p className="text-sm text-muted">No gifts on record for this company.</p>
      )}

      {cycles.map((c) => (
        <section key={c.cycle} className="space-y-6 rounded-lg border border-slate-200 bg-white p-5">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="font-semibold text-ink">{cycleLabel(c.cycle)} cycle</h2>
            <span className="text-sm text-muted">
              <span className="text-lg font-semibold tabular-nums text-ink">
                {fullMoney(c.people.total)}
              </span>{" "}
              from {c.people.donors.toLocaleString()} people who named this employer
            </span>
          </div>

          <div className="space-y-1.5">
            <LeanTrack split={c.staff} label={`${data.name} employees`} />
            <div className="flex justify-between gap-2 text-xs text-muted">
              <span>All Democratic side</span>
              <span className="text-center font-medium text-ink">
                Employees: {leanText(c.staff)}
              </span>
              <span className="text-right">All Republican side</span>
            </div>
          </div>

          <div className="space-y-4">
            <SplitRow
              label="Executives"
              note={`${c.executives.donors.toLocaleString()} people with a top title`}
              split={c.executives}
            />
            <SplitRow
              label="Other employees"
              note={`${c.staff.donors.toLocaleString()} people`}
              split={c.staff}
            />
            <SplitRow
              label="Company PAC"
              note="its gifts to candidates"
              split={c.pac}
              people={false}
            />
            <LeanLegend />
          </div>

          {c.big_donors.length > 0 && (
            <div className="space-y-2">
              <h3 className="text-sm font-semibold text-ink">
                On the biggest-donors list ($1 million or more)
              </h3>
              <ul className="space-y-1.5 text-sm">
                {c.big_donors.map((d) => (
                  <li key={d.donor_id} className="flex flex-wrap items-baseline justify-between gap-x-3">
                    <span>
                      <Link href={`/donors/${d.donor_id}?cycle=${c.cycle}`}>{d.name}</Link>
                      {d.occupation && (
                        <span className="text-xs text-muted"> · {d.occupation}</span>
                      )}
                    </span>
                    <span className="tabular-nums text-ink">
                      {money(d.total)}{" "}
                      <span className="text-xs text-muted">· {leanSummary(d)}</span>
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="grid grid-cols-1 gap-8 lg:grid-cols-2">
            <Recipients title="Where executives gave most" rows={c.recipients.exec} />
            <Recipients title="Where other employees gave most" rows={c.recipients.staff} />
          </div>
          <Recipients
            title="Candidates the company PAC gave most to"
            rows={c.recipients.pac}
            candidates
          />
        </section>
      ))}

      <CompanyMethod />
    </div>
  );
}
