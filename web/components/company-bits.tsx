// Shared pieces for the company pages: the blue-to-red lean scale.

import { pct } from "@/components/campaign-bits";
import { LEAN_COLOR } from "@/components/donor-bits";
import type { GivingSplit } from "@/lib/types";

const MID = [148, 163, 184]; // slate gray at the centre
const DEM = [37, 99, 235];
const REP = [220, 38, 38];

// Colour for a lean of -1 (Democratic) to +1 (Republican), gray in the middle.
export function leanScaleColor(lean: number | null): string {
  if (lean === null) return "#cbd5e1";
  const end = lean < 0 ? DEM : REP;
  const t = Math.min(1, Math.abs(lean));
  const c = MID.map((m, i) => Math.round(m + (end[i] - m) * t));
  return `rgb(${c[0]}, ${c[1]}, ${c[2]})`;
}

// "78% of donors on the Democratic side": the share of people, among
// those whose side is known.
export function leanText(s: GivingSplit): string {
  if (s.total <= 0 && s.donors === 0) return "No gifts on record";
  if (s.lean === null) return "Too few donors to say";
  if (Math.abs(s.lean) < 0.1) return "Evenly split";
  const known = s.donors_dem + s.donors_rep;
  return s.lean < 0
    ? `${pct(s.donors_dem, known)} of donors Democratic side`
    : `${pct(s.donors_rep, known)} of donors Republican side`;
}

// A track from all-Democratic (left) to all-Republican (right) with one
// marker at the company's position.
export function LeanTrack({ split, label }: { split: GivingSplit; label: string }) {
  const text = `${label}: ${leanText(split)}`;
  return (
    <div className="relative h-3" role="img" aria-label={text} title={text}>
      <div
        className="absolute inset-x-0 top-1 h-1 rounded-full"
        style={{
          background: `linear-gradient(to right, ${LEAN_COLOR.DEM}55, #e2e8f0 50%, ${LEAN_COLOR.REP}55)`,
        }}
      />
      <div className="absolute left-1/2 top-0 h-3 w-px bg-slate-400" />
      {split.lean !== null && (
        <div
          className="absolute top-0 h-3 w-3 -translate-x-1/2 rounded-full border-2 border-white"
          style={{
            left: `${((split.lean + 1) / 2) * 100}%`,
            backgroundColor: leanScaleColor(split.lean),
          }}
        />
      )}
    </div>
  );
}

export function CompanyMethod() {
  return (
    <details className="rounded-lg border border-slate-200 bg-white p-4 text-sm text-muted">
      <summary className="cursor-pointer font-medium text-ink">How this is worked out</summary>
      <ul className="mt-3 list-disc space-y-1.5 pl-5">
        <li>
          People are counted for a company when they named it as their employer on a
          contribution reported to the Federal Election Commission. Employer is whatever the
          donor typed: unusual spellings are missed, and nothing verifies it.
        </li>
        <li>
          Only itemized gifts are in the FEC&apos;s file, which in practice means people who
          gave a committee more than $200. They are a small and better-paid slice of any
          workforce, so this shows how a company&apos;s donors lean, not how its employees vote.
        </li>
        <li>
          &ldquo;Executives&rdquo; are people who reported a title such as CEO, president,
          founder, chair or chief officer. Vice presidents are counted with other employees.
        </li>
        <li>
          Each gift counts for the side its receiving committee works for: a party or candidate
          committee&apos;s own party, or the side that got at least 85% of a group&apos;s
          spending. The rest is shown as unclear.
        </li>
        <li>
          The blue-to-red scale counts people, not dollars: each donor counts once, for the
          side most of their money went to, so one very large donor cannot move a whole
          company. Companies with fewer than 20 such donors are not placed. The bars show
          dollars.
        </li>
        <li>
          The company PAC is a separate fund, paid for by employees&apos; voluntary
          contributions and directed by the company. Its gifts to candidates are split by the
          candidate&apos;s party. Companies may not give to candidates from their own treasury.
        </li>
        <li>
          These are individuals&apos; own choices with their own money. A company&apos;s
          position on this scale is not a statement of the company&apos;s politics.
        </li>
      </ul>
    </details>
  );
}
