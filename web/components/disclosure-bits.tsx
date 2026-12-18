import Link from "next/link";
import { Tile } from "@/components/campaign-bits";
import { formatDate } from "@/components/vote-bits";
import type {
  DisclosureHolding,
  DisclosureOwner,
  DisclosureTrade,
  DisclosuresResponse,
  NearbyTrades,
} from "@/lib/types";

// The House's asset type codes, in plain words.
const ASSET_TYPES: Record<string, string> = {
  ST: "Stock",
  OP: "Stock options",
  MF: "Mutual fund",
  EF: "Exchange-traded fund",
  BA: "Bank account",
  RP: "Real estate",
  GS: "Government bond",
  CS: "Corporate bond",
  OL: "Private company or partnership",
  PS: "Private stock",
  HN: "Hedge or private equity fund",
  HE: "Hedge or private equity fund",
  PE: "Pension",
  DB: "Pension",
  WU: "Life insurance",
  VA: "Annuity",
  FA: "Annuity",
  IR: "Retirement account",
  "5P": "College savings plan",
  "5C": "College savings plan",
  CT: "Cryptocurrency",
  RS: "Restricted stock",
  TR: "Trust",
  FN: "Farm",
  OI: "Ownership interest",
  AB: "Asset-backed security",
  OT: "Other",
};

export const OWNER: Record<DisclosureOwner, string> = {
  self: "Member",
  spouse: "Spouse",
  joint: "Joint",
  dependent: "Dependent child",
};

export const TX: Record<DisclosureTrade["tx_type"], string> = {
  purchase: "Bought",
  sale: "Sold",
  partial_sale: "Sold part",
  exchange: "Exchanged",
};

export function money(n: number): string {
  if (n >= 1_000_000_000) return `$${+(n / 1_000_000_000).toFixed(2)}B`;
  if (n >= 1_000_000) return `$${+(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `$${Math.round(n / 1_000)}K`;
  return `$${n}`;
}

export function range(min: number | null, max: number | null, note?: string | null): string {
  if (min === null) return note || "Not stated";
  if (max === null) return `Over ${money(min)}`;
  if (max === min) return money(min);
  return `${money(min)} – ${money(max)}`;
}

function assetType(code: string | null): string {
  return code ? (ASSET_TYPES[code] ?? code) : "—";
}

function daysBetween(a: string, b: string): number {
  return Math.round((Date.parse(b) - Date.parse(a)) / 86_400_000);
}

export function Ticker({ symbol }: { symbol: string | null }) {
  if (!symbol) return null;
  return (
    <span className="ml-1.5 rounded bg-slate-100 px-1 py-0.5 font-mono text-[11px] text-ink">
      {symbol}
    </span>
  );
}

function TradeRow({ t }: { t: DisclosureTrade }) {
  const delay = daysBetween(t.tx_date, t.filed);
  return (
    <tr className="border-t border-slate-200 align-top">
      <td className="whitespace-nowrap py-2 pr-3 tabular-nums">{formatDate(t.tx_date)}</td>
      <td className="whitespace-nowrap py-2 pr-3">
        <span className="font-medium text-ink">{TX[t.tx_type]}</span>
      </td>
      <td className="min-w-0 py-2 pr-3">
        <div>
          {t.asset}
          <Ticker symbol={t.ticker} />
        </div>
        <div className="text-xs text-muted">
          {[assetType(t.asset_type), t.account, t.note].filter(Boolean).join(" · ")}
        </div>
      </td>
      <td className="whitespace-nowrap py-2 pr-3">{OWNER[t.owner]}</td>
      <td className="whitespace-nowrap py-2 pr-3 text-right tabular-nums">
        {range(t.amount_min, t.amount_max)}
      </td>
      <td className="whitespace-nowrap py-2 text-right text-xs text-muted">
        <a href={t.url} target="_blank" rel="noreferrer">
          {formatDate(t.filed)} ↗
        </a>
        {delay >= 0 && <div>{delay} days later</div>}
      </td>
    </tr>
  );
}

function HoldingRows({ rows }: { rows: DisclosureHolding[] }) {
  return (
    <>
      {rows.map((h, i) => (
        <tr key={i} className="border-t border-slate-200 align-top">
          <td className="min-w-0 py-2 pr-3">
            <div>
              {h.asset}
              <Ticker symbol={h.ticker} />
            </div>
            {h.held_in && <div className="text-xs text-muted">Held in {h.held_in}</div>}
          </td>
          <td className="py-2 pr-3 text-muted">{assetType(h.asset_type)}</td>
          <td className="whitespace-nowrap py-2 pr-3">{OWNER[h.owner]}</td>
          <td className="whitespace-nowrap py-2 text-right tabular-nums">
            {range(h.value_min, h.value_max, h.value_note)}
          </td>
        </tr>
      ))}
    </>
  );
}

export function whenFromVote(days: number): string {
  if (days === 0) return "the same day";
  const n = Math.abs(days);
  return `${n} ${n === 1 ? "day" : "days"} ${days < 0 ? "before" : "after"}`;
}

// Trades a member reported close in time to one vote. Timing only.
export function NearbyTradesNote({ near }: { near?: NearbyTrades }) {
  if (!near || near.total === 0) return null;
  return (
    <div className="mt-1.5 rounded border border-amber-200 bg-amber-50 px-2 py-1.5 text-xs text-slate-700">
      <span className="font-medium text-ink">
        {near.total} {near.total === 1 ? "trade" : "trades"} reported within {near.days} days of
        this vote:
      </span>{" "}
      {near.trades.map((t, i) => (
        <span key={i}>
          {i > 0 && "; "}
          <a href={t.url} target="_blank" rel="noreferrer">
            {TX[t.tx_type].toLowerCase()} {t.ticker ?? t.asset}
          </a>{" "}
          ({range(t.amount_min, t.amount_max)}, {whenFromVote(t.days_from_vote)}
          {t.owner !== "self" ? `, ${OWNER[t.owner].toLowerCase()}` : ""})
        </span>
      ))}
      {near.total > near.trades.length && `; and ${near.total - near.trades.length} more`}.
    </div>
  );
}

const TOP = 12;

export function DisclosureSection({
  data,
  name,
  local,
}: {
  data: DisclosuresResponse;
  name: string;
  local?: boolean;
}) {
  if (!data.coverage) {
    // Governors, state legislators, mayors and other state or local officials.
    if (!local) return null;
    return (
      <section>
        <h2 className="mb-1 text-xl font-semibold text-ink">Portfolio and trades</h2>
        <p className="max-w-3xl text-sm text-muted">
          Not available for {name}. Holdings and trades are loaded for members of Congress, who
          file with the House or Senate. State and local officials file with their own
          state&apos;s ethics office, each in a different format, and those are not loaded.{" "}
          <Link href="/trades">See the portfolios that are →</Link>
        </p>
      </section>
    );
  }
  const senate = [data.annual, ...data.trades, ...data.unreadable].some((f) =>
    f?.url.includes("senate.gov"),
  );
  const total = data.holdings_range;
  const top = data.holdings.slice(0, TOP);
  const rest = data.holdings.slice(TOP);
  const nothing = data.holdings_total === 0 && data.trades_total === 0;
  return (
    <section className="space-y-4">
      <div>
        <h2 className="mb-1 text-xl font-semibold text-ink">Portfolio and trades</h2>
        <p className="max-w-3xl text-sm text-muted">
          What {name} reported owning and trading, taken from the member&apos;s own filings with{" "}
          {senate ? "the Secretary of the Senate" : "the Clerk of the House"}. The law asks for value ranges, not exact amounts, and covers a
          spouse&apos;s and dependent children&apos;s assets too. A trade listed here is a
          disclosure, not evidence of wrongdoing.
          {senate &&
            " Links open the Senate\u2019s site, which first asks you to accept its terms of use."}
        </p>
      </div>

      {nothing ? (
        <p className="rounded-lg border border-slate-200 bg-white p-4 text-sm text-muted">
          {data.unreadable.length > 0
            ? "No holdings or trades could be read from this member\u2019s reports."
            : "No trade or annual reports from this member were found since January 2025."}
        </p>
      ) : (
        <div className="grid gap-3 sm:grid-cols-3">
          <Tile
            label="Reported assets"
            value={total ? `${money(total.min)} – ${money(total.max)}${total.open_ended ? "+" : ""}` : "—"}
            note={
              data.annual
                ? `${data.holdings_total} holdings at the end of ${data.annual.year}`
                : "No annual report on file"
            }
          />
          <Tile
            label="Trades reported"
            value={data.trades_total.toLocaleString()}
            note={`in ${data.trade_filings} trade ${data.trade_filings === 1 ? "report" : "reports"} since Jan 2025`}
          />
          <Tile
            label="Latest trade"
            value={data.trades[0] ? formatDate(data.trades[0].tx_date) : "None"}
            note={data.trades[0] ? `${TX[data.trades[0].tx_type]} ${data.trades[0].ticker ?? data.trades[0].asset}` : undefined}
          />
        </div>
      )}

      {data.trades.length > 0 && (
        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <h3 className="font-medium text-ink">Recent trades</h3>
          <p className="mb-2 text-xs text-muted">
            {data.trades_total > data.trades.length
              ? `The latest ${data.trades.length} of ${data.trades_total}. `
              : ""}
            Members must report a trade within 45 days; the last column shows when each was
            filed. Trades close to a vote are flagged in the voting record below.
          </p>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-sm">
              <thead>
                <tr className="text-left text-xs text-muted">
                  <th className="pb-1 pr-3 font-normal">Traded</th>
                  <th className="pb-1 pr-3 font-normal">Action</th>
                  <th className="pb-1 pr-3 font-normal">Asset</th>
                  <th className="pb-1 pr-3 font-normal">Owner</th>
                  <th className="pb-1 pr-3 text-right font-normal">Amount</th>
                  <th className="pb-1 text-right font-normal">Reported</th>
                </tr>
              </thead>
              <tbody>
                {data.trades.map((t, i) => (
                  <TradeRow key={i} t={t} />
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {data.holdings.length > 0 && data.annual && (
        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <h3 className="font-medium text-ink">Holdings</h3>
          <p className="mb-2 text-xs text-muted">
            As of the end of {data.annual.year}, largest first, from the{" "}
            <a href={data.annual.url} target="_blank" rel="noreferrer">
              annual report filed {formatDate(data.annual.filed)} ↗
            </a>
            . Trades since then are not reflected.
          </p>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[560px] text-sm">
              <thead>
                <tr className="text-left text-xs text-muted">
                  <th className="pb-1 pr-3 font-normal">Asset</th>
                  <th className="pb-1 pr-3 font-normal">Kind</th>
                  <th className="pb-1 pr-3 font-normal">Owner</th>
                  <th className="pb-1 text-right font-normal">Value</th>
                </tr>
              </thead>
              <tbody>
                <HoldingRows rows={top} />
              </tbody>
            </table>
          </div>
          {rest.length > 0 && (
            <details className="mt-2 text-sm">
              <summary className="cursor-pointer text-accent">
                Show the other {data.holdings_total - top.length} holdings
              </summary>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[560px] text-sm">
                  <tbody>
                    <HoldingRows rows={rest} />
                  </tbody>
                </table>
              </div>
            </details>
          )}
        </div>
      )}

      {data.unreadable.length > 0 && (
        <p className="text-xs text-muted">
          {data.unreadable.length} {data.unreadable.length === 1 ? "report was" : "reports were"}{" "}
          filed on paper and cannot be read automatically, so {data.unreadable.length === 1 ? "its" : "their"}{" "}
          contents are missing above:{" "}
          {data.unreadable.slice(0, 12).map((f, i) => (
            <span key={f.doc_id}>
              {i > 0 && ", "}
              <a href={f.url} target="_blank" rel="noreferrer">
                {f.kind === "annual" ? `${f.year} annual report` : `trades filed ${formatDate(f.filed)}`} ↗
              </a>
            </span>
          ))}
          {data.unreadable.length > 12 && `, and ${data.unreadable.length - 12} more`}.
        </p>
      )}
    </section>
  );
}
