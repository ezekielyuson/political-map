// Shared pieces for the big-donor pages: the Democratic / Republican /
// unclear split of a donor's money, and labels for committees.

import { fullMoney, pct } from "@/components/campaign-bits";
import type { DonorCommittee, Lean } from "@/lib/types";

// The split is about party, so it uses the site's party blue and red, with
// gray for money whose side the filings don't settle.
export const LEAN_COLOR = { DEM: "#2563eb", REP: "#dc2626", unknown: "#b6bec8" } as const;

const KIND: Record<string, string> = {
  candidate: "Candidate committee",
  party: "Party committee",
  super_pac: "Super PAC",
  pac: "PAC",
  other: "Committee",
};

export function kindLabel(kind: string): string {
  return KIND[kind] ?? "Committee";
}

export function leanColor(lean: Lean): string {
  return LEAN_COLOR[lean ?? "unknown"];
}

export function leanLabel(c: Pick<DonorCommittee, "lean" | "lean_basis">): string {
  if (!c.lean) return "Side unclear";
  const side = c.lean === "DEM" ? "Democratic" : "Republican";
  if (c.lean_basis === "party") return `${side} party committee`;
  if (c.lean_basis === "candidate") return `${side} candidate`;
  return `Spends for ${side === "Democratic" ? "Democrats" : "Republicans"}`;
}

interface Split {
  total: number;
  to_dem: number;
  to_rep: number;
  to_unknown: number;
}

const PARTS = [
  ["to_dem", "Democratic side", LEAN_COLOR.DEM],
  ["to_unknown", "Side unclear", LEAN_COLOR.unknown],
  ["to_rep", "Republican side", LEAN_COLOR.REP],
] as const;

// One bar: blue from the left, red from the right, unclear in between.
// `max` scales the bar against the biggest donor in a list.
export function LeanBar({ split, max, height = 8 }: { split: Split; max?: number; height?: number }) {
  const whole = Math.max(1, split.to_dem + split.to_rep + split.to_unknown);
  const label = PARTS.filter(([k]) => split[k] > 0)
    .map(([k, name]) => `${name} ${fullMoney(split[k])} (${pct(split[k], whole)})`)
    .join(", ");
  return (
    <div
      className="flex gap-px overflow-hidden rounded-sm"
      role="img"
      aria-label={label}
      title={label}
      style={{ height, width: max ? `${Math.max(2, (whole / max) * 100)}%` : "100%" }}
    >
      {PARTS.map(([k, , color]) =>
        split[k] > 0 ? (
          <div key={k} style={{ flexGrow: split[k], flexBasis: 0, backgroundColor: color }} />
        ) : null,
      )}
    </div>
  );
}

export function LeanLegend() {
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
      {PARTS.map(([k, name, color]) => (
        <span key={k} className="inline-flex items-center gap-1.5">
          <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: color }} />
          {name}
        </span>
      ))}
    </div>
  );
}

// "94% Republican side", or the two-way split when neither side dominates.
export function leanSummary(split: Split): string {
  const whole = Math.max(1, split.total);
  if (split.to_rep / whole >= 0.85) return `${pct(split.to_rep, whole)} Republican side`;
  if (split.to_dem / whole >= 0.85) return `${pct(split.to_dem, whole)} Democratic side`;
  const parts = [];
  if (split.to_dem > 0) parts.push(`${pct(split.to_dem, whole)} Dem.`);
  if (split.to_rep > 0) parts.push(`${pct(split.to_rep, whole)} Rep.`);
  if (split.to_unknown > 0) parts.push(`${pct(split.to_unknown, whole)} unclear`);
  return parts.join(" · ");
}

export function Method() {
  return (
    <details className="rounded-lg border border-slate-200 bg-white p-4 text-sm text-muted">
      <summary className="cursor-pointer font-medium text-ink">How this is worked out</summary>
      <ul className="mt-3 list-disc space-y-1.5 pl-5">
        <li>
          Totals add up each person&apos;s gifts of $10,000 or more in the Federal Election
          Commission&apos;s file of individual contributions, less refunds. Smaller gifts are
          left out, so a total can run slightly under the true figure.
        </li>
        <li>
          The FEC gives donors no ID number, so people are matched by last and first name.
          Someone who gives under two different first names (&ldquo;Andy&rdquo; and &ldquo;D.
          Andrew&rdquo;) can appear twice, and two people who share a name could be combined.
        </li>
        <li>
          A committee counts for a side when it is a party or candidate committee, or when at
          least 85% of the money it passed on or spent went to help that party&apos;s candidates
          and committees. Everything else is shown as unclear, including groups that back
          candidates of both parties.
        </li>
        <li>
          The FEC does not record anyone&apos;s wealth. This is a list of the biggest givers,
          not a list of billionaires, and it covers only money reported to the FEC: gifts to
          nonprofits that don&apos;t disclose donors, and to state campaigns, are not here.
        </li>
        <li>
          Giving to a committee is not the same as directing its spending: a gift to a super
          PAC funds whatever that group chooses to do.
        </li>
      </ul>
    </details>
  );
}
