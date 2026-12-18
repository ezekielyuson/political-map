import Link from "next/link";
import { PartyDot, Tile } from "@/components/campaign-bits";
import { TX, Ticker, money, range } from "@/components/disclosure-bits";
import { formatDate } from "@/components/vote-bits";
import { getTradesOverview } from "@/lib/api";
import type { TradesOverview } from "@/lib/types";

export const dynamic = "force-dynamic";
export const metadata = { title: "Trades and portfolios — PGE" };

type Person = { id: string; name: string; party: string | null; state: string | null; chamber: string | null };

function Who({ p }: { p: Person }) {
  return (
    <span className="min-w-0">
      <PartyDot party={p.party} />
      <Link href={`/nodes/${encodeURIComponent(p.id)}`}>{p.name}</Link>
      <span className="text-xs text-muted">
        {" "}
        · {p.chamber === "senate" ? "Senate" : "House"}, {p.state}
      </span>
    </span>
  );
}

export default async function TradesPage() {
  let data: TradesOverview | null = null;
  let error: string | null = null;
  try {
    data = await getTradesOverview();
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
  if (!data || !data.totals || data.totals.trades === 0) {
    return (
      <div className="space-y-2">
        <h1 className="text-2xl font-semibold text-ink">Trades and portfolios</h1>
        <p className="text-sm text-muted">No financial disclosures have been loaded yet.</p>
      </div>
    );
  }
  const { totals } = data;
  const maxTrades = Math.max(1, ...data.most_active.map((m) => m.trades));
  const maxValue = Math.max(1, ...data.largest.map((m) => m.value_min));

  return (
    <div className="space-y-8">
      <div className="space-y-2">
        <h1 className="text-2xl font-semibold text-ink">Trades and portfolios</h1>
        <p className="max-w-2xl text-sm text-muted">
          What members of Congress report owning and trading, from their own filings with the
          House and Senate. Open any member to see their full portfolio, their trades, and the
          trades that fell close to their votes.
        </p>
      </div>

      <div className="grid gap-3 sm:grid-cols-3">
        <Tile
          label="Trades reported"
          value={totals.trades.toLocaleString()}
          note="by members of Congress since Jan 2025"
        />
        <Tile
          label="Members who traded"
          value={`${totals.traders} of ${totals.members}`}
          note="members with a report on file"
        />
        <Tile
          label="Latest filing"
          value={totals.last_filed ? formatDate(totals.last_filed) : "—"}
          note="refreshed daily"
        />
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="space-y-3 rounded-lg border border-slate-200 bg-white p-5">
          <div>
            <h2 className="font-semibold text-ink">Largest reported portfolios</h2>
            <p className="text-xs text-muted">
              Total of the low end of each holding&apos;s value range, from the latest annual
              report. Includes a spouse&apos;s assets; homes are not required to be listed.
            </p>
          </div>
          <ul className="space-y-2.5">
            {data.largest.map((m) => (
              <li key={m.id} className="text-sm">
                <div className="flex items-baseline justify-between gap-3">
                  <Who p={m} />
                  <span className="whitespace-nowrap tabular-nums text-ink">
                    {money(m.value_min)} – {money(m.value_max)}
                    {m.open_ended ? "+" : ""}
                  </span>
                </div>
                <div
                  className="mt-1 h-1.5 rounded-sm bg-slate-500"
                  style={{ width: `${Math.max(1, (m.value_min / maxValue) * 100)}%` }}
                />
                <div className="mt-0.5 text-xs text-muted">
                  {m.holdings} holdings at the end of {m.year}
                </div>
              </li>
            ))}
          </ul>
        </section>

        <section className="space-y-3 rounded-lg border border-slate-200 bg-white p-5">
          <div>
            <h2 className="font-semibold text-ink">Most active traders</h2>
            <p className="text-xs text-muted">
              Number of trades reported since January 2025, with the reported dollar range.
            </p>
          </div>
          <ul className="space-y-2.5">
            {data.most_active.map((m) => (
              <li key={m.id} className="text-sm">
                <div className="flex items-baseline justify-between gap-3">
                  <Who p={m} />
                  <span className="whitespace-nowrap tabular-nums text-ink">
                    {m.trades.toLocaleString()}
                  </span>
                </div>
                <div
                  className="mt-1 h-1.5 rounded-sm bg-slate-500"
                  style={{ width: `${Math.max(1, (m.trades / maxTrades) * 100)}%` }}
                />
                <div className="mt-0.5 text-xs text-muted">
                  {m.bought} bought, {m.sold} sold · {money(m.volume_min)} – {money(m.volume_max)}{" "}
                  · latest {formatDate(m.latest)}
                </div>
              </li>
            ))}
          </ul>
        </section>
      </div>

      <section className="rounded-lg border border-slate-200 bg-white p-5">
        <h2 className="font-semibold text-ink">Latest trades</h2>
        <p className="mb-2 text-xs text-muted">
          The {data.recent.length} most recent by trade date. Members have up to 45 days to
          report, so newer trades may not have been filed yet.
        </p>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[720px] text-sm">
            <thead>
              <tr className="text-left text-xs text-muted">
                <th className="pb-1 pr-3 font-normal">Traded</th>
                <th className="pb-1 pr-3 font-normal">Member</th>
                <th className="pb-1 pr-3 font-normal">Trade</th>
                <th className="pb-1 pr-3 text-right font-normal">Amount</th>
                <th className="pb-1 text-right font-normal">Reported</th>
              </tr>
            </thead>
            <tbody>
              {data.recent.map((t, i) => (
                <tr key={i} className="border-t border-slate-200 align-top">
                  <td className="whitespace-nowrap py-2 pr-3 tabular-nums">
                    {formatDate(t.tx_date)}
                  </td>
                  <td className="whitespace-nowrap py-2 pr-3">
                    <Who p={t} />
                  </td>
                  <td className="min-w-0 py-2 pr-3">
                    <span className="font-medium text-ink">{TX[t.tx_type]}</span> {t.asset}
                    <Ticker symbol={t.ticker} />
                    {t.owner !== "self" && (
                      <span className="text-xs text-muted"> · {t.owner}</span>
                    )}
                  </td>
                  <td className="whitespace-nowrap py-2 pr-3 text-right tabular-nums">
                    {range(t.amount_min, t.amount_max)}
                  </td>
                  <td className="whitespace-nowrap py-2 text-right text-xs">
                    <a href={t.url} target="_blank" rel="noreferrer">
                      {formatDate(t.filed)} ↗
                    </a>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <details className="rounded-lg border border-slate-200 bg-white p-4 text-sm text-muted">
        <summary className="cursor-pointer font-medium text-ink">How this is worked out</summary>
        <ul className="mt-3 list-disc space-y-1.5 pl-5">
          <li>
            Everything here comes from reports members file themselves: periodic transaction
            reports for trades, and the yearly report for holdings. House reports come from the
            Clerk of the House and Senate reports from the Secretary of the Senate.
          </li>
          <li>
            The law asks for value ranges, not exact amounts, so totals are ranges too. The
            rankings use the low end.
          </li>
          <li>
            Reports cover a spouse&apos;s and dependent children&apos;s assets. Many accounts are
            run by an adviser or held in a trust, and the member may not direct each trade.
          </li>
          <li>
            Reports filed on paper cannot be read automatically; they are linked from the
            member&apos;s page instead, so those members are undercounted here.
          </li>
          <li>
            Only members of Congress are covered. Governors, state legislators and mayors file
            with their own states and are not included.
          </li>
          <li>A trade appearing here is a disclosure, not evidence of wrongdoing.</li>
        </ul>
      </details>
    </div>
  );
}
