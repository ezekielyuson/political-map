import {
  CampaignSummary,
  OutsideBar,
  cycleLabel,
  seatLabel,
} from "@/components/campaign-bits";
import { notFound } from "next/navigation";
import { DisclosureSection, NearbyTradesNote } from "@/components/disclosure-bits";
import { NodeCard } from "@/components/node-card";
import { EdgeList } from "@/components/edge-list";
import Link from "next/link";
import { PositionBadge, formatDate } from "@/components/vote-bits";
import {
  getNeighbors,
  getNode,
  getPoliticianCampaigns,
  getPoliticianDisclosures,
  getPoliticianNews,
  getPoliticianVotes,
  indexSubgraph,
} from "@/lib/api";

export const dynamic = "force-dynamic";

interface PageProps {
  params: Promise<{ id: string }>;
}

// Server component: fetches the node + 1-hop neighborhood server-side, so
// the page comes back fully rendered. No client-side spinners on the
// initial paint.
export default async function NodePage({ params }: PageProps) {
  const { id: rawId } = await params;
  const id = decodeURIComponent(rawId);

  const node = await getNode(id);
  if (!node) notFound();

  const subgraph = await getNeighbors(id, { depth: 1 });
  const edges = subgraph?.edges ?? [];
  const { nodesById } = indexSubgraph(subgraph ?? { nodes: [], edges: [] });
  const record =
    node.kind === "Politician"
      ? await getPoliticianVotes(node.id, {
          category: "legislation",
          limit: 20,
        }).catch(() => null)
      : null;
  const campaigns =
    node.kind === "Politician"
      ? await getPoliticianCampaigns(node.id)
          .then((res) => res.campaigns)
          .catch(() => [])
      : [];
  const news =
    node.kind === "Politician" ? await getPoliticianNews(node.id).catch(() => null) : null;
  const disclosures =
    node.kind === "Politician" ? await getPoliticianDisclosures(node.id).catch(() => null) : null;
  const cast = (record?.positions.yea ?? 0) + (record?.positions.nay ?? 0);
  const missed = record?.positions.not_voting ?? 0;

  return (
    <div className="space-y-8">
      <NodeCard node={node} />

      {campaigns.length > 0 && (
        <section className="space-y-4">
          <div>
            <h2 className="text-xl font-semibold text-ink mb-1">Campaign money</h2>
            <p className="text-sm text-muted">
              What this member&apos;s campaign raised and where it came from, as reported to
              the FEC.{" "}
              <Link href={`/campaigns/${campaigns[0].cand_id}`}>
                Outside spending and opponents →
              </Link>
            </p>
          </div>
          {campaigns.map((c) => (
            <div
              key={`${c.cand_id}-${c.cycle}`}
              className="space-y-3 rounded-lg border border-slate-200 bg-white p-5"
            >
              <h3 className="font-medium text-ink">
                {cycleLabel(c.cycle)} cycle
                <span className="ml-2 text-sm font-normal text-muted">{seatLabel(c)}</span>
              </h3>
              <CampaignSummary c={c} />
              {c.outside_support + c.outside_oppose > 0 && (
                <div className="border-t border-slate-200 pt-3">
                  <div className="mb-1 text-sm text-ink">Outside groups</div>
                  <OutsideBar support={c.outside_support} oppose={c.outside_oppose} />
                </div>
              )}
            </div>
          ))}
        </section>
      )}

      {disclosures && (
        <DisclosureSection
          data={disclosures}
          name={node.name}
          local={node.attrs?.level === "state" || node.attrs?.level === "local"}
        />
      )}

      {news && news.articles.length > 0 && (
        <section>
          <h2 className="text-xl font-semibold text-ink mb-1">In the news</h2>
          <p className="mb-3 text-sm text-muted">
            Named in {news.total} {news.total === 1 ? "article" : "articles"} from major outlets
            since tracking began. <Link href="/news">Who else is in the news →</Link>
          </p>
          <ul className="divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
            {news.articles.map((a) => (
              <li key={a.link} className="px-4 py-2.5 text-sm">
                <a href={a.link} target="_blank" rel="noreferrer" className="leading-snug">
                  {a.title} ↗
                </a>
                <div className="text-xs text-muted">
                  {a.outlet} · {formatDate(a.published)}
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      {record && record.votes.length > 0 && (
        <section>
          <h2 className="text-xl font-semibold text-ink mb-1">Voting record</h2>
          <p className="mb-3 text-sm text-muted">
            On legislation this Congress: {record.positions.yea ?? 0} yea,{" "}
            {record.positions.nay ?? 0} nay
            {cast + missed > 0 && (
              <>
                , and missed {missed} of {cast + missed} votes
              </>
            )}
            . Showing the latest {record.votes.length}.
            {record.votes.some((v) => v.nearby_trades?.total) &&
              " Trades this member reported within 14 days of a vote are noted beneath it; closeness in time does not show the two are connected."}
          </p>
          <ul className="divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
            {record.votes.map((v) => (
              <li
                key={v.id}
                className="grid grid-cols-[90px_1fr] gap-x-4 px-4 py-2.5 text-sm"
              >
                <PositionBadge position={v.position} />
                <div className="min-w-0">
                  <Link href={`/votes/${v.id}`} className="leading-snug">
                    {v.measure ? `${v.measure}: ` : ""}
                    {v.title ?? v.question}
                  </Link>
                  <div className="text-xs text-muted">
                    {formatDate(v.voted_at)} · {v.question} · {v.result}
                  </div>
                  {v.description && (
                    <p className="mt-0.5 text-xs leading-snug text-slate-700">{v.description}</p>
                  )}
                  <NearbyTradesNote near={v.nearby_trades} />
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section>
        <h2 className="text-xl font-semibold text-ink mb-3">Connections</h2>
        <EdgeList focalId={node.id} edges={edges} nodesById={nodesById} />
      </section>
    </div>
  );
}

export async function generateMetadata({ params }: PageProps) {
  const { id: rawId } = await params;
  const id = decodeURIComponent(rawId);
  const node = await getNode(id).catch(() => null);
  return {
    title: node ? `${node.name} — PGE` : "Not found — PGE",
  };
}
