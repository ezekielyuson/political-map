"use client";

import { useState } from "react";
import { NAY_COLOR, YEA_COLOR } from "@/components/vote-bits";
import { OFF_MAP_CODES, STATE_NAME } from "@/lib/states";
import { MAP_HEIGHT, MAP_WIDTH, STATE_SHAPES } from "@/lib/us-shapes";
import type { PositionCounts } from "@/lib/types";

type StateTally = PositionCounts & { state: string };

// Diverging: yea and nay hues around a neutral midpoint.
const BINS = [
  { min: 0.8, color: YEA_COLOR, label: "80%+ yea" },
  { min: 0.6, color: "#6fc49a", label: "60–80% yea" },
  { min: 0.4, color: "#e2e2e2", label: "Closely split" },
  { min: 0.2, color: "#ad8fe0", label: "60–80% nay" },
  { min: -1, color: NAY_COLOR, label: "80%+ nay" },
];
const NO_VOTE = "#f6f6f6";

function fill(t: StateTally | undefined): string {
  if (!t || t.yea + t.nay === 0) return NO_VOTE;
  const share = t.yea / (t.yea + t.nay);
  return BINS.find((b) => share >= b.min)!.color;
}

// How each state's delegation split on one roll call.
export function VoteMap({ byState }: { byState: StateTally[] }) {
  const tallies = new Map(byState.map((t) => [t.state, t]));
  const [hover, setHover] = useState<{ code: string; x: number; y: number } | null>(
    null,
  );
  const hovered = hover ? tallies.get(hover.code) : undefined;
  const offMap = OFF_MAP_CODES.filter((c) => tallies.has(c));

  return (
    <div className="space-y-3">
      <div
        className="relative rounded-lg border border-slate-200 bg-white p-2"
        onMouseLeave={() => setHover(null)}
      >
        <svg
          viewBox={`0 0 ${MAP_WIDTH} ${MAP_HEIGHT}`}
          className="block h-auto w-full"
          role="img"
          aria-label="How each state's delegation voted"
        >
          {STATE_SHAPES.map((s) => (
            <path
              key={s.code}
              d={s.d}
              fill={fill(tallies.get(s.code))}
              stroke="#ffffff"
              strokeWidth={1}
              strokeLinejoin="round"
              className="hover:brightness-95"
              onMouseMove={(e) => {
                const box =
                  e.currentTarget.ownerSVGElement!.parentElement!.getBoundingClientRect();
                setHover({
                  code: s.code,
                  x: e.clientX - box.left,
                  y: e.clientY - box.top,
                });
              }}
            />
          ))}
        </svg>
        {hover && (
          <div
            className="pointer-events-none absolute z-10 w-44 rounded-md border border-slate-200 bg-white p-2.5 text-xs shadow-md"
            style={{
              left: Math.max(8, hover.x - (hover.x > 400 ? 188 : -12)),
              top: hover.y + 12,
            }}
          >
            <div className="text-sm font-semibold text-ink">
              {STATE_NAME[hover.code] ?? hover.code}
            </div>
            {hovered ? (
              <div className="mt-1 text-muted">
                <span className="text-ink">{hovered.yea}</span> yea ·{" "}
                <span className="text-ink">{hovered.nay}</span> nay
                {hovered.present + hovered.not_voting + hovered.other > 0 && (
                  <>
                    {" "}
                    ·{" "}
                    <span className="text-ink">
                      {hovered.present + hovered.not_voting + hovered.other}
                    </span>{" "}
                    other
                  </>
                )}
              </div>
            ) : (
              <div className="mt-1 text-muted">No votes recorded.</div>
            )}
          </div>
        )}
      </div>

      {offMap.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
          <span>Not shown on the map:</span>
          {offMap.map((code) => {
            const t = tallies.get(code)!;
            return (
              <span
                key={code}
                title={STATE_NAME[code]}
                className="flex items-center gap-1.5 rounded border border-slate-300 bg-white px-2 py-0.5 text-ink"
              >
                <span
                  className="inline-block h-2.5 w-2.5 rounded-sm"
                  style={{ backgroundColor: fill(t) }}
                />
                {code} {t.yea}–{t.nay}
              </span>
            );
          })}
        </div>
      )}

      <div className="space-y-1.5 text-xs text-muted">
        <div>Share of each state&apos;s members voting yea, of those voting yea or nay</div>
        <div className="flex flex-wrap gap-x-4 gap-y-1">
          {BINS.map((b) => (
            <span key={b.label} className="flex items-center gap-1.5">
              <span
                className="inline-block h-3 w-3 rounded-sm border border-black/10"
                style={{ backgroundColor: b.color }}
              />
              {b.label}
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}
