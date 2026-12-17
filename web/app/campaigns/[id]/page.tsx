import Link from "next/link";
import { notFound } from "next/navigation";
import {
  CampaignSummary,
  CandidateLink,
  OutsideBar,
  OutsideLegend,
  PartyDot,
  SourceBar,
  SourceLegend,
  SpenderList,
  cycleLabel,
  money,
  partyName,
  seatLabel,
} from "@/components/campaign-bits";
import { formatDate } from "@/components/vote-bits";
import { getCampaign } from "@/lib/api";

export const dynamic = "force-dynamic";

export async function generateMetadata({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const data = await getCampaign(id).catch(() => null);
  return { title: data ? `${data.name} — campaign money` : "Campaign money" };
}

export default async function CampaignPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const data = await getCampaign(id);
  if (!data) notFound();
  const latest = data.cycles[0];

  return (
    <div className="space-y-8">
      <div className="space-y-1">
        <Link href={`/campaigns?cycle=${latest.cycle}`} className="text-sm">
          ← Campaign money
        </Link>
        <h1 className="text-2xl font-semibold text-ink">
          <PartyDot party={latest.party} />
          {data.name}
        </h1>
        <p className="text-sm text-muted">
          {partyName(latest.party)} · {seatLabel(latest)}
          {latest.status
            ? ` · ${latest.status === "open" ? "open seat" : latest.status} (as filed with the FEC)`
            : ""}
        </p>
        {latest.politician_id && (
          <p className="text-sm">
            <Link href={`/nodes/${encodeURIComponent(latest.politician_id)}`}>
              Voting record and donors →
            </Link>
          </p>
        )}
      </div>

      {data.cycles.map((c) => {
        const opponents = c.opponents ?? [];
        const outsideMax = Math.max(
          1,
          ...opponents.map((o) => o.outside_support + o.outside_oppose),
        );
        return (
          <section key={c.cycle} className="space-y-5 rounded-lg border border-slate-200 bg-white p-5">
            <div>
              <h2 className="text-lg font-semibold text-ink">{cycleLabel(c.cycle)} cycle</h2>
              <p className="text-xs text-muted">
                {seatLabel(c)}
                {c.coverage_end ? ` · reports through ${formatDate(c.coverage_end)}` : ""}
              </p>
            </div>

            <CampaignSummary c={c} />

            <div className="space-y-3 border-t border-slate-200 pt-4">
              <div>
                <h3 className="font-medium text-ink">Outside groups</h3>
                <p className="text-xs text-muted">
                  {money(c.outside_support)} spent supporting and {money(c.outside_oppose)}{" "}
                  spent opposing this candidate, by groups acting on their own.
                </p>
              </div>
              {c.spenders.length > 0 && <OutsideLegend />}
              <SpenderList spenders={c.spenders} />
            </div>

            {opponents.length > 0 && (
              <div className="space-y-3 border-t border-slate-200 pt-4">
                <div>
                  <h3 className="font-medium text-ink">
                    Others raising money for {c.office === "S" ? "this state\u2019s Senate seats" : "this seat"}
                  </h3>
                  <p className="text-xs text-muted">
                    Includes primary opponents
                    {c.office === "S" ? " and senators whose own election is in another year" : ""}.
                  </p>
                </div>
                <SourceLegend />
                <table className="w-full text-sm">
                  <tbody>
                    {opponents.map((o) => (
                      <tr key={o.cand_id} className="border-t border-slate-100 align-top">
                        <td className="py-2 pr-3">
                          <PartyDot party={o.party} />
                          <CandidateLink c={o} />
                        </td>
                        <td className="py-2 pr-3 text-right tabular-nums">{money(o.receipts)}</td>
                        <td className="hidden w-[30%] py-2 pr-3 sm:table-cell">
                          <div className="pt-1.5">
                            <SourceBar totals={o} />
                          </div>
                        </td>
                        <td className="hidden w-[28%] py-2 sm:table-cell">
                          <div className="pt-1.5">
                            <OutsideBar
                              support={o.outside_support}
                              oppose={o.outside_oppose}
                              max={outsideMax}
                            />
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        );
      })}

      <p className="text-xs text-muted">
        Source:{" "}
        <a
          href={`https://www.fec.gov/data/candidate/${data.cand_id}/`}
          target="_blank"
          rel="noreferrer"
        >
          FEC filings for {data.name} ↗
        </a>
      </p>
    </div>
  );
}
