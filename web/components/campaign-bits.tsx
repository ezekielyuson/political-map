// Shared pieces for campaign finance: money formatting, the "where the
// money came from" bar and the outside-spending bar.

import Link from "next/link";
import { NAY_COLOR, YEA_COLOR } from "@/components/vote-bits";
import { STATE_NAME } from "@/lib/states";
import type { Campaign, OutsideSpender } from "@/lib/types";

// Funding sources keep one fixed colour each wherever they appear. None is
// blue or red, so a source is never read as a party.
export const SOURCES = [
  { key: "small_individual", label: "Small donors", hint: "gifts of $200 or less", color: "#00b894" },
  { key: "large_individual", label: "Large donors", hint: "individual gifts over $200", color: "#f2a600" },
  { key: "party_committee", label: "Party", hint: "party committees", color: "#ee7fac" },
  { key: "pac", label: "PACs", hint: "PACs and other committees", color: "#6a4ce2" },
  { key: "self_funded", label: "Own money", hint: "the candidate\u2019s own gifts and loans", color: "#f47230" },
  { key: "other", label: "Other", hint: "transfers, loans, refunds and interest", color: "#b6bec8" },
] as const;

type SourceTotals = Record<(typeof SOURCES)[number]["key"], number>;

const PARTY_DOT: Record<string, string> = { DEM: "#2563eb", REP: "#dc2626" };
const PARTY_NAME: Record<string, string> = {
  DEM: "Democrat",
  REP: "Republican",
  IND: "Independent",
  LIB: "Libertarian",
  GRE: "Green",
};

// "$1.2M", "$340K", "$950": short enough for a table cell.
export function money(cents: number): string {
  const sign = cents < 0 ? "-" : "";
  const d = Math.abs(cents) / 100;
  if (d >= 1e9) return `${sign}$${(d / 1e9).toFixed(2)}B`;
  if (d >= 1e6) return `${sign}$${(d / 1e6).toFixed(d >= 1e7 ? 0 : 1)}M`;
  if (d >= 1e4) return `${sign}$${Math.round(d / 1e3)}K`;
  return `${sign}$${Math.round(d).toLocaleString("en-US")}`;
}

export function fullMoney(cents: number): string {
  return `$${Math.round(cents / 100).toLocaleString("en-US")}`;
}

export function pct(part: number, whole: number): string {
  if (whole <= 0) return "0%";
  const v = (part / whole) * 100;
  return v > 0 && v < 1 ? "<1%" : `${Math.round(v)}%`;
}

export function cycleLabel(cycle: number): string {
  return `${cycle - 1}\u2013${String(cycle).slice(2)}`;
}

export function seatLabel(c: Pick<Campaign, "office" | "state" | "district">): string {
  const state = STATE_NAME[c.state] ?? c.state;
  if (c.office === "S") return `${state} Senate`;
  const d = c.district === "00" || !c.district ? "at large" : `district ${Number(c.district)}`;
  return `${state} House, ${d}`;
}

export function shortSeat(c: Pick<Campaign, "office" | "state" | "district">): string {
  if (c.office === "S") return `${c.state} Senate`;
  return `${c.state}-${c.district === "00" || !c.district ? "AL" : Number(c.district)}`;
}

export function PartyDot({ party }: { party: string | null }) {
  return (
    <span
      className="mr-1.5 inline-block h-2 w-2 shrink-0 rounded-full align-middle"
      style={{ backgroundColor: PARTY_DOT[party ?? ""] ?? "#94a3b8" }}
      title={PARTY_NAME[party ?? ""] ?? party ?? "No party listed"}
    />
  );
}

export function partyName(party: string | null): string {
  return PARTY_NAME[party ?? ""] ?? party ?? "No party listed";
}

export function CandidateLink({ c }: { c: Pick<Campaign, "cand_id" | "name"> }) {
  return (
    <Link href={`/campaigns/${c.cand_id}`} className="font-medium">
      {c.name}
    </Link>
  );
}

// One stacked bar: the share of receipts from each source. Segments are
// separated by a gap, and each names itself on hover.
export function SourceBar({ totals, height = 8 }: { totals: SourceTotals; height?: number }) {
  const whole = SOURCES.reduce((sum, s) => sum + Math.max(0, totals[s.key]), 0);
  if (whole <= 0) return <div className="rounded-sm bg-slate-100" style={{ height }} />;
  return (
    <div className="flex gap-0.5 overflow-hidden rounded-sm" style={{ height }}>
      {SOURCES.filter((s) => totals[s.key] > 0).map((s) => (
        <div
          key={s.key}
          title={`${s.label}: ${fullMoney(totals[s.key])} (${pct(totals[s.key], whole)})`}
          style={{
            width: `${(totals[s.key] / whole) * 100}%`,
            minWidth: 2,
            backgroundColor: s.color,
          }}
        />
      ))}
    </div>
  );
}

export function SourceLegend() {
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
      {SOURCES.map((s) => (
        <span key={s.key} className="inline-flex items-center gap-1.5" title={s.hint}>
          <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: s.color }} />
          {s.label}
        </span>
      ))}
    </div>
  );
}

// The same breakdown written out, for the detail views.
export function SourceTable({ totals }: { totals: SourceTotals }) {
  const whole = SOURCES.reduce((sum, s) => sum + Math.max(0, totals[s.key]), 0);
  return (
    <table className="w-full text-sm">
      <tbody>
        {SOURCES.map((s) => (
          <tr key={s.key} className="border-t border-slate-100">
            <td className="py-1.5 pr-3">
              <span
                className="mr-2 inline-block h-2.5 w-2.5 rounded-sm align-middle"
                style={{ backgroundColor: s.color }}
              />
              {s.label}
              <span className="ml-2 text-xs text-muted">{s.hint}</span>
            </td>
            <td className="py-1.5 text-right tabular-nums">{fullMoney(totals[s.key])}</td>
            <td className="w-14 py-1.5 text-right tabular-nums text-muted">
              {pct(totals[s.key], whole)}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

// Outside money for and against. Same green and purple as yea and nay.
export function OutsideBar({
  support,
  oppose,
  max,
}: {
  support: number;
  oppose: number;
  max?: number;
}) {
  const total = support + oppose;
  if (total <= 0) return <span className="text-xs text-muted">none reported</span>;
  const scale = max && max > 0 ? Math.max(0.04, total / max) : 1;
  return (
    <div>
      <div className="flex h-1.5 gap-0.5" style={{ width: `${scale * 100}%` }}>
        {support > 0 && (
          <div
            className="rounded-sm"
            title={`Spent supporting: ${fullMoney(support)}`}
            style={{ width: `${(support / total) * 100}%`, minWidth: 2, backgroundColor: YEA_COLOR }}
          />
        )}
        {oppose > 0 && (
          <div
            className="rounded-sm"
            title={`Spent opposing: ${fullMoney(oppose)}`}
            style={{ width: `${(oppose / total) * 100}%`, minWidth: 2, backgroundColor: NAY_COLOR }}
          />
        )}
      </div>
      <div className="mt-0.5 whitespace-nowrap text-xs text-muted">
        <span className="text-ink">{money(support)}</span> for ·{" "}
        <span className="text-ink">{money(oppose)}</span> against
      </div>
    </div>
  );
}

export function OutsideLegend() {
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
      <span className="inline-flex items-center gap-1.5">
        <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: YEA_COLOR }} />
        Spent supporting the candidate
      </span>
      <span className="inline-flex items-center gap-1.5">
        <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: NAY_COLOR }} />
        Spent opposing the candidate
      </span>
    </div>
  );
}

export function SpenderList({ spenders }: { spenders: OutsideSpender[] }) {
  if (spenders.length === 0) {
    return <p className="text-sm text-muted">No outside spending reported.</p>;
  }
  const max = Math.max(...spenders.map((s) => s.support + s.oppose));
  return (
    <ul className="space-y-2.5">
      {spenders.map((s) => (
        <li key={s.spender_id} className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)] gap-3 text-sm">
          <span className="truncate" title={s.spender_name}>
            {s.spender_name}
            {s.candidates !== undefined && (
              <span className="ml-2 text-xs text-muted">
                {s.candidates} {s.candidates === 1 ? "candidate" : "candidates"}
              </span>
            )}
          </span>
          <OutsideBar support={s.support} oppose={s.oppose} max={max} />
        </li>
      ))}
    </ul>
  );
}

// The summary block reused on a member's profile and the candidate page.
export function CampaignSummary({ c }: { c: Campaign }) {
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[
          ["Raised", c.receipts],
          ["Spent", c.disbursements],
          ["Cash left", c.cash_on_hand],
          ["Debt", c.debt],
        ].map(([label, value]) => (
          <div key={label as string}>
            <div className="text-xs text-muted">{label}</div>
            <div className="text-lg font-semibold tabular-nums text-ink">
              {money(value as number)}
            </div>
          </div>
        ))}
      </div>
      <SourceBar totals={c} height={10} />
      <SourceTable totals={c} />
    </div>
  );
}

export function Tabs({
  options,
  current,
  hrefFor,
}: {
  options: string[][];
  current: string;
  hrefFor: (value: string) => string;
}) {
  return (
    <div className="inline-flex max-w-full flex-wrap rounded-md border border-slate-300 bg-white p-0.5">
      {options.map(([value, label]) => (
        <Link
          key={value}
          href={hrefFor(value)}
          scroll={false}
          className={`rounded px-3 py-1 no-underline ${
            current === value ? "bg-ink text-white" : "text-ink hover:bg-slate-100"
          }`}
        >
          {label}
        </Link>
      ))}
    </div>
  );
}

export function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4">
      <div className="text-xs uppercase tracking-wide text-muted">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums text-ink">{value}</div>
      {note && <div className="mt-0.5 text-xs text-muted">{note}</div>}
    </div>
  );
}
