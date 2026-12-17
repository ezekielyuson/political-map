import Link from "next/link";
import { notFound } from "next/navigation";
import {
  CandidateLink,
  PartyDot,
  cycleLabel,
  fullMoney,
  money,
  shortSeat,
} from "@/components/campaign-bits";
import {
  LeanBar,
  LeanLegend,
  Method,
  kindLabel,
  leanColor,
  leanLabel,
  leanSummary,
} from "@/components/donor-bits";
import { getDonor } from "@/lib/api";

export const dynamic = "force-dynamic";

export async function generateMetadata({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const data = await getDonor(id).catch(() => null);
  return { title: data ? `${data.name} — political giving` : "Donor" };
}

export default async function DonorPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ cycle?: string }>;
}) {
  const { id } = await params;
  const data = await getDonor(id);
  if (!data) notFound();
  const wanted = Number((await searchParams).cycle);
  // The cycle the reader came from first, then the rest, newest first.
  const cycles = [...data.cycles].sort(
    (a, b) => Number(b.cycle === wanted) - Number(a.cycle === wanted) || b.cycle - a.cycle,
  );
  const first = cycles[0];

  return (
    <div className="space-y-8">
      <div className="space-y-1">
        <Link href={`/donors?cycle=${first.cycle}`} className="text-sm">
          ← Biggest donors
        </Link>
        <h1 className="text-2xl font-semibold text-ink">{data.name}</h1>
        <p className="text-sm text-muted">
          {[
            first.occupation && first.employer
              ? `${first.occupation}, ${first.employer}`
              : (first.employer ?? first.occupation),
            [first.city, first.state].filter(Boolean).join(", "),
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
        <p className="text-xs text-muted">
          Employer, occupation and city are as the donor reported them on FEC filings.
        </p>
      </div>

      {cycles.map((c) => {
        const max = Math.max(1, ...c.gifts.map((g) => Math.abs(g.amount)));
        return (
          <section key={c.cycle} className="space-y-4 rounded-lg border border-slate-200 bg-white p-5">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="font-semibold text-ink">{cycleLabel(c.cycle)} cycle</h2>
              <span className="text-sm text-muted">
                <span className="text-lg font-semibold tabular-nums text-ink">
                  {fullMoney(c.total)}
                </span>{" "}
                to {c.committees} {c.committees === 1 ? "committee" : "committees"}
              </span>
            </div>
            <div className="space-y-1.5">
              <LeanBar split={c} height={14} />
              <div className="flex flex-wrap items-center justify-between gap-2">
                <LeanLegend />
                <span className="text-xs text-muted">{leanSummary(c)}</span>
              </div>
            </div>

            <ul className="divide-y divide-slate-100">
              {c.gifts.map((g) => (
                <li key={g.cmte_id} className="py-3 text-sm">
                  <div className="flex items-baseline justify-between gap-3">
                    <span className="min-w-0 text-ink">{g.cmte_name}</span>
                    <span className="tabular-nums text-ink">{money(g.amount)}</span>
                  </div>
                  <div
                    className="mt-1 h-1.5 rounded-sm"
                    style={{
                      width: `${Math.max(1, (Math.abs(g.amount) / max) * 100)}%`,
                      backgroundColor: leanColor(g.lean),
                    }}
                  />
                  <div className="mt-1 text-xs text-muted">
                    {kindLabel(g.cmte_kind)} · {leanLabel(g)} · {g.gifts}{" "}
                    {g.gifts === 1 ? "gift" : "gifts"}
                  </div>
                  {g.backed.length > 0 && (
                    <div className="mt-1.5 text-xs text-muted">
                      This committee&apos;s biggest spending, from all its donors:{" "}
                      {g.backed.map((b, i) => (
                        <span key={b.cand_id}>
                          {i > 0 && "; "}
                          <PartyDot party={b.party} />
                          <CandidateLink c={b} /> ({shortSeat(b)}
                          {b.support > 0 ? `, ${money(b.support)} for` : ""}
                          {b.oppose > 0 ? `, ${money(b.oppose)} against` : ""})
                        </span>
                      ))}
                    </div>
                  )}
                </li>
              ))}
            </ul>
          </section>
        );
      })}

      <Method />
    </div>
  );
}
