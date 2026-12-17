import { notFound } from "next/navigation";
import { NodeCard } from "@/components/node-card";
import { EdgeList } from "@/components/edge-list";
import Link from "next/link";
import { PositionBadge, formatDate } from "@/components/vote-bits";
import {
  getNeighbors,
  getNode,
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
  const cast = (record?.positions.yea ?? 0) + (record?.positions.nay ?? 0);
  const missed = record?.positions.not_voting ?? 0;

  return (
    <div className="space-y-8">
      <NodeCard node={node} />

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
