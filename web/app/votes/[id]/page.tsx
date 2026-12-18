import Link from "next/link";
import { notFound } from "next/navigation";
import {
  POSITION_LABEL,
  PositionBadge,
  PositionTally,
  explainQuestion,
  formatDate,
  sponsorLabel,
} from "@/components/vote-bits";
import { VoteMap } from "@/components/vote-map";
import { OWNER, TX, Ticker, range, whenFromVote } from "@/components/disclosure-bits";
import { getVote, getVoteTrades } from "@/lib/api";
import { STATE_NAME } from "@/lib/states";
import type { VoteMember, VotePosition } from "@/lib/types";

export const dynamic = "force-dynamic";

interface PageProps {
  params: Promise<{ id: string }>;
}

const PARTY_NAME: Record<string, string> = {
  DEM: "Democrats",
  REP: "Republicans",
  IND: "Independents",
};
const PARTY_LETTER: Record<string, string> = { DEM: "D", REP: "R", IND: "I" };
const ORDER: VotePosition[] = ["yea", "nay", "present", "not_voting", "other"];

export default async function VotePage({ params }: PageProps) {
  const { id } = await params;
  const data = await getVote(decodeURIComponent(id));
  if (!data) notFound();
  const near = await getVoteTrades(decodeURIComponent(id)).catch(() => null);
  const { vote, bill, members, by_party, by_state } = data;
  const meaning = explainQuestion(vote.question);
  const sponsor = bill ? sponsorLabel(bill) : null;

  const groups = ORDER.map((position) => ({
    position,
    members: members.filter((m) => m.position === position),
  })).filter((g) => g.members.length > 0);

  return (
    <div className="space-y-8">
      <section className="rounded-lg border border-slate-200 bg-white p-6">
        <div className="text-xs text-muted">
          {vote.chamber === "house" ? "House" : "Senate"} vote {vote.number} ·{" "}
          {formatDate(vote.voted_at)} · {vote.congress}th Congress
        </div>
        <h1 className="mt-1 text-2xl font-semibold leading-tight text-ink">
          {vote.measure ? `${vote.measure}: ` : ""}
          {vote.title ?? vote.question}
        </h1>
        <p className="mt-1 text-sm text-muted">{vote.question}</p>
        {meaning && (
          <p className="mt-2 max-w-3xl text-sm text-slate-700">
            <span className="font-medium text-ink">What this vote decides: </span>
            {meaning}
          </p>
        )}

        <div className="mt-4 grid gap-6 sm:grid-cols-[1fr_1fr]">
          <div>
            <div className="text-xl font-semibold text-ink">{vote.result}</div>
            <PositionTally
              yea={vote.yeas}
              nay={vote.nays}
              other={vote.present + vote.not_voting}
            />
          </div>
          <div className="space-y-2">
            {by_party.map((p) => (
              <div key={p.party}>
                <div className="text-xs text-muted">
                  {PARTY_NAME[p.party] ?? p.party}
                </div>
                <PositionTally
                  yea={p.yea}
                  nay={p.nay}
                  other={p.present + p.not_voting + p.other}
                />
              </div>
            ))}
          </div>
        </div>

        <div className="mt-4 flex flex-wrap gap-x-5 gap-y-1 text-sm">
          {vote.measure && vote.category === "legislation" && (
            <Link href={`/votes?measure=${encodeURIComponent(vote.measure)}`}>
              All votes on {vote.measure}
            </Link>
          )}
          <a href={vote.source_url} target="_blank" rel="noreferrer">
            Official record ↗
          </a>
        </div>
      </section>

      {bill && (bill.summary || bill.latest_action) && (
        <section className="rounded-lg border border-slate-200 bg-white p-6">
          <h2 className="text-xl font-semibold text-ink">What {bill.measure} does</h2>
          <p className="mt-1 text-xs text-muted">
            {[
              bill.policy_area,
              sponsor ? `Sponsored by ${sponsor}` : null,
              bill.cosponsors > 0
                ? `${bill.cosponsors} ${bill.cosponsors === 1 ? "cosponsor" : "cosponsors"}`
                : null,
              bill.introduced ? `introduced ${formatDate(bill.introduced)}` : null,
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
          {bill.summary ? (
            <div className="mt-3 max-w-3xl space-y-3 text-sm leading-relaxed text-slate-700">
              {bill.summary.split("\n\n").map((para, i) => (
                <p key={i}>{para}</p>
              ))}
            </div>
          ) : (
            <p className="mt-3 text-sm text-muted">
              No official summary has been published for this measure yet.
            </p>
          )}
          {bill.latest_action && (
            <p className="mt-4 max-w-3xl text-sm text-slate-700">
              <span className="font-medium text-ink">Where it stands: </span>
              {bill.latest_action}
              {bill.latest_action_date ? ` (${formatDate(bill.latest_action_date)})` : ""}
            </p>
          )}
          <p className="mt-4 flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted">
            {bill.summary && (
              <span>
                Summary by the Congressional Research Service
                {bill.summary_stage ? `, of the version ${bill.summary_stage.toLowerCase()}` : ""}
                . Later amendments may not be reflected.
              </span>
            )}
            {bill.sponsor_id && (
              <Link href={`/nodes/${encodeURIComponent(bill.sponsor_id)}`}>
                Sponsor&apos;s profile
              </Link>
            )}
            {bill.url && (
              <a href={bill.url} target="_blank" rel="noreferrer">
                Full text and history on congress.gov ↗
              </a>
            )}
          </p>
        </section>
      )}

      <section>
        <h2 className="mb-3 text-xl font-semibold text-ink">By state</h2>
        <div className="max-w-3xl">
          <VoteMap byState={by_state} />
        </div>
      </section>

      {near && near.total > 0 && (
        <section>
          <h2 className="mb-1 text-xl font-semibold text-ink">Trades around this vote</h2>
          <p className="mb-3 max-w-3xl text-sm text-muted">
            {near.members} {near.members === 1 ? "member" : "members"} who took part reported{" "}
            {near.total} {near.total === 1 ? "trade" : "trades"} dated within {near.days} days of
            it, closest first. This shows timing only: most trades have nothing to do with any
            one vote, and many are made by advisers or a spouse.
          </p>
          <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
            <table className="w-full min-w-[720px] text-sm">
              <thead>
                <tr className="border-b border-slate-200 text-left text-xs text-muted">
                  <th className="px-3 py-2 font-normal">Member</th>
                  <th className="px-3 py-2 font-normal">Voted</th>
                  <th className="px-3 py-2 font-normal">Trade</th>
                  <th className="px-3 py-2 font-normal">Owner</th>
                  <th className="px-3 py-2 text-right font-normal">Amount</th>
                  <th className="px-3 py-2 text-right font-normal">When</th>
                </tr>
              </thead>
              <tbody>
                {near.trades.slice(0, 40).map((t, i) => (
                  <tr key={i} className="border-b border-slate-100 align-top last:border-0">
                    <td className="whitespace-nowrap px-3 py-2">
                      <Link href={`/nodes/${encodeURIComponent(t.id)}`}>{t.name}</Link>
                      <span className="text-xs text-muted">
                        {" "}
                        {PARTY_LETTER[t.party ?? ""] ?? ""}-{t.state}
                      </span>
                    </td>
                    <td className="whitespace-nowrap px-3 py-2">
                      <PositionBadge position={t.position as VotePosition} />
                    </td>
                    <td className="min-w-0 px-3 py-2">
                      <span className="font-medium text-ink">{TX[t.tx_type]}</span> {t.asset}
                      <Ticker symbol={t.ticker} />
                    </td>
                    <td className="whitespace-nowrap px-3 py-2">{OWNER[t.owner]}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">
                      {range(t.amount_min, t.amount_max)}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-right text-xs">
                      <a href={t.url} target="_blank" rel="noreferrer">
                        {whenFromVote(t.days_from_vote)} ↗
                      </a>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {near.total > 40 && (
            <p className="mt-2 text-xs text-muted">Showing the 40 closest of {near.total}.</p>
          )}
        </section>
      )}

      <section>
        <h2 className="mb-3 text-xl font-semibold text-ink">How each member voted</h2>
        <div className="space-y-5">
          {groups.map((g) => (
            <div key={g.position}>
              <h3 className="mb-2 flex items-center gap-2 text-sm font-medium text-ink">
                <PositionBadge position={g.position} />
                <span className="text-muted">{g.members.length}</span>
              </h3>
              <ul className="grid grid-cols-1 gap-x-6 gap-y-0.5 text-sm sm:grid-cols-2 lg:grid-cols-3">
                {g.members.map((m) => (
                  <MemberItem key={m.id} member={m} />
                ))}
              </ul>
            </div>
          ))}
        </div>
      </section>

      <details className="text-sm">
        <summary className="cursor-pointer text-muted">View state totals as a table</summary>
        <div className="mt-2 overflow-x-auto rounded-md border border-slate-200 bg-white">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 text-muted">
              <tr>
                <th className="px-3 py-2 font-medium">State</th>
                {ORDER.slice(0, 4).map((p) => (
                  <th key={p} className="px-3 py-2 text-right font-medium">
                    {POSITION_LABEL[p]}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {by_state.map((s) => (
                <tr key={s.state} className="border-b border-slate-100 last:border-0">
                  <td className="px-3 py-1.5">{STATE_NAME[s.state] ?? s.state}</td>
                  {ORDER.slice(0, 4).map((p) => (
                    <td key={p} className="px-3 py-1.5 text-right tabular-nums">
                      {s[p]}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}

function MemberItem({ member }: { member: VoteMember }) {
  // Members who have since left office have no profile in the graph.
  if (!member.name) {
    return <li className="text-muted">{member.id.replace("pol:", "")} (former member)</li>;
  }
  return (
    <li className="flex justify-between gap-2">
      <Link href={`/nodes/${encodeURIComponent(member.id)}`} className="truncate">
        {member.name}
      </Link>
      <span className="shrink-0 text-xs text-muted">
        {PARTY_LETTER[member.party ?? ""] ?? member.party ?? "?"}-{member.state ?? "?"}
      </span>
    </li>
  );
}

export async function generateMetadata({ params }: PageProps) {
  const { id } = await params;
  const data = await getVote(decodeURIComponent(id)).catch(() => null);
  return {
    title: data
      ? `${data.vote.measure ?? data.vote.question} — PGE`
      : "Not found — PGE",
  };
}
