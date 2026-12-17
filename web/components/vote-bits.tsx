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
