// Small presentational pieces shared by the vote pages and the state panel.

import type { VotePosition } from "@/lib/types";

// Yea/nay use their own pair, so they are never read as party colors.
export const YEA_COLOR = "#1e8a5a";
export const NAY_COLOR = "#6b3fa0";
const OTHER_COLOR = "#cbd5e1";

export const POSITION_LABEL: Record<VotePosition, string> = {
  yea: "Yea",
  nay: "Nay",
  present: "Present",
  not_voting: "Not voting",
  other: "Other",
};

export function formatDate(iso: string | null): string {
  if (!iso) return "date unknown";
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    timeZone: "UTC",
  });
}

export function PositionBadge({ position }: { position: VotePosition }) {
  const color =
    position === "yea" ? YEA_COLOR : position === "nay" ? NAY_COLOR : null;
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap text-ink">
      <span
        className="inline-block h-2.5 w-2.5 rounded-sm"
        style={{ backgroundColor: color ?? OTHER_COLOR }}
      />
      {POSITION_LABEL[position]}
    </span>
  );
}

// A thin yea/nay bar with the counts written out beside it.
export function PositionTally({
  label,
  yea,
  nay,
  other = 0,
}: {
  label?: string;
  yea: number;
  nay: number;
  other?: number;
}) {
  const total = yea + nay + other;
  const segments = [
    { n: yea, color: YEA_COLOR },
    { n: nay, color: NAY_COLOR },
    { n: other, color: OTHER_COLOR },
  ].filter((s) => s.n > 0);
  return (
    <div className="mt-1">
      <div className="flex h-1.5 gap-0.5 overflow-hidden rounded-sm">
        {total === 0 ? (
          <div className="w-full bg-slate-100" />
        ) : (
          segments.map((s) => (
            <div
              key={s.color}
              style={{ width: `${(s.n / total) * 100}%`, backgroundColor: s.color }}
            />
          ))
        )}
      </div>
      <div className="mt-0.5 text-xs text-muted">
        {label ? `${label}: ` : ""}
        <span className="text-ink">{yea}</span> yea ·{" "}
        <span className="text-ink">{nay}</span> nay
        {other > 0 && (
          <>
            {" "}
            · <span className="text-ink">{other}</span> not voting
          </>
        )}
      </div>
    </div>
  );
}

export function Pager({
  basePath,
  params,
  offset,
  limit,
  total,
}: {
  basePath: string;
  params: Record<string, string | undefined>;
  offset: number;
  limit: number;
  total: number;
}) {
  const href = (o: number) => {
    const q = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) if (v) q.set(k, v);
    if (o > 0) q.set("offset", String(o));
    const qs = q.toString();
    return qs ? `${basePath}?${qs}` : basePath;
  };
  if (total <= limit) return null;
  return (
    <div className="flex items-center justify-between text-sm">
      <span className="text-muted">
        {offset + 1}–{Math.min(offset + limit, total)} of {total}
      </span>
      <span className="flex gap-4">
        {offset > 0 && <a href={href(Math.max(0, offset - limit))}>← Newer</a>}
        {offset + limit < total && <a href={href(offset + limit)}>Older →</a>}
      </span>
    </div>
  );
}

// What a recorded vote decides, in plain words, from the wording of the
// question the chamber put. Returns null for wordings not listed here.
const QUESTIONS: [RegExp, string][] = [
  [/veto|objections of the president/i, "A vote on passing the measure over the President\u2019s veto. It needs two-thirds to succeed."],
  [/suspend the rules/i, "A fast-track vote to pass the measure with limited debate and no amendments. It needs two-thirds to succeed."],
  [/previous question/i, "A procedural vote to end debate and move straight to a vote. Voting no would open the measure to changes."],
  [/recommit|commit/i, "A vote to send the measure back to committee, usually the minority\u2019s last attempt to change or stop it."],
  [/cloture/i, "A vote to end debate so the Senate can move to a final decision. Most need 60 votes."],
  [/motion to proceed/i, "A vote on whether to start considering the measure. It does not pass or reject it."],
  [/motion to table|to table/i, "A vote to set the matter aside. If it passes, the matter is dead."],
  [/motion to discharge/i, "A vote to pull the measure out of committee so the full chamber can take it up."],
  [/point of order|decision of the chair|germane/i, "A vote on whether the chamber\u2019s rules allow what is being proposed."],
  [/motion to adjourn/i, "A vote on ending the day\u2019s session, often used to delay other business."],
  [/conference report/i, "A vote on the final version agreed between the House and Senate."],
  [/nomination/i, "A vote on confirming the nominee."],
  [/amendment/i, "A vote on a proposed change to the measure, not on the measure itself."],
  [/passage|on the joint resolution|on the bill|concurrent resolution|motion to concur|concur in/i, "A vote on passing the measure."],
  [/agreeing to the resolution|on the resolution/i, "A vote on adopting the resolution."],
  [/election of the speaker/i, "The vote to choose the Speaker of the House."],
  [/quorum/i, "A roll call to record which members are present. Nothing is decided."],
];

export function explainQuestion(question: string): string | null {
  for (const [pattern, text] of QUESTIONS) if (pattern.test(question)) return text;
  return null;
}

const PARTY_LETTER: Record<string, string> = { R: "R", D: "D", I: "I", ID: "I" };

// "Andy Barr (R-KY)", linked to their profile when we have one.
export function sponsorLabel(b: {
  sponsor_name?: string | null;
  sponsor_party?: string | null;
  sponsor_state?: string | null;
}): string | null {
  if (!b.sponsor_name) return null;
  const tag = [PARTY_LETTER[b.sponsor_party ?? ""] ?? b.sponsor_party, b.sponsor_state]
    .filter(Boolean)
    .join("-");
  return tag ? `${b.sponsor_name} (${tag})` : b.sponsor_name;
}
