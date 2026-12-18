"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { OFF_MAP_CODES, STATE_NAME } from "@/lib/states";
import { MAP_HEIGHT, MAP_WIDTH, STATE_SHAPES } from "@/lib/us-shapes";
import { dollars, percent } from "@/lib/company-money";
import type { CompanyMapState } from "@/lib/types";

// Light to dark, one hue that is neither party's. Gray means no money found.
const RAMP = ["#d5efe9", "#a3d9cd", "#63bcab", "#2c9683", "#0f6b5c"];
const NONE = "#eef1f5";

// Five groups with roughly equal numbers of states in each.
function thresholds(values: number[]): number[] {
  const sorted = values.filter((v) => v > 0).sort((a, b) => a - b);
  if (sorted.length === 0) return [];
  return [0.2, 0.4, 0.6, 0.8].map((q) => sorted[Math.floor(q * (sorted.length - 1))]);
}

export function CompanyMoneyMap({
  states,
  measure,
  selected,
  hrefFor,
  subject,
}: {
  states: CompanyMapState[];
  measure: "amount" | "share";
  selected?: string;
  hrefFor: Record<string, string>; // state code -> link
  subject: string; // "tracked companies", "Tech companies", "Alphabet"
}) {
  const router = useRouter();
  const byCode = new Map(states.map((s) => [s.state, s]));
  const value = (s?: CompanyMapState) =>
    !s ? 0 : measure === "share" ? (s.share ?? 0) : s.amount;
  const cuts = thresholds(states.map(value));
  const fill = (s?: CompanyMapState) => {
    const v = value(s);
    if (v <= 0) return NONE;
    return RAMP[cuts.filter((c) => v > c).length];
  };
  const fmt = (v: number) => (measure === "share" ? percent(v) : dollars(v));
  const [hover, setHover] = useState<{ code: string; x: number; y: number } | null>(null);
  const hovered = hover ? byCode.get(hover.code) : undefined;
  const offMap = OFF_MAP_CODES.filter((c) => byCode.has(c));
  const labels =
    cuts.length === 4
      ? [`up to ${fmt(cuts[0])}`, `to ${fmt(cuts[1])}`, `to ${fmt(cuts[2])}`, `to ${fmt(cuts[3])}`, `over ${fmt(cuts[3])}`]
      : [];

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
          aria-label={`Money from ${subject} to each state's candidates`}
        >
          {STATE_SHAPES.map((s) => (
            <path
              key={s.code}
              d={s.d}
              fill={fill(byCode.get(s.code))}
              stroke={selected === s.code ? "#0f172a" : "#ffffff"}
              strokeWidth={selected === s.code ? 2.5 : 1}
              strokeLinejoin="round"
              className="cursor-pointer hover:brightness-95"
              onClick={() => hrefFor[s.code] && router.push(hrefFor[s.code], { scroll: false })}
              onMouseMove={(e) => {
                const box =
                  e.currentTarget.ownerSVGElement!.parentElement!.getBoundingClientRect();
                setHover({ code: s.code, x: e.clientX - box.left, y: e.clientY - box.top });
              }}
            />
          ))}
        </svg>
        {hover && (
          <div
            className="pointer-events-none absolute z-10 w-52 rounded-md border border-slate-200 bg-white p-2.5 text-xs shadow-md"
            style={{
              left: Math.max(8, hover.x - (hover.x > 400 ? 220 : -12)),
              top: hover.y + 12,
            }}
          >
            <div className="text-sm font-semibold text-ink">
              {STATE_NAME[hover.code] ?? hover.code}
            </div>
            {hovered ? (
              <div className="mt-1 space-y-0.5 text-muted">
                <div>
                  <span className="text-ink">{dollars(hovered.amount)}</span> from {subject}
                </div>
                <div>
                  <span className="text-ink">{percent(hovered.share)}</span> of all money its
                  candidates raised
                </div>
                {hovered.top && (
                  <div>
                    Largest: <span className="text-ink">{hovered.top.name}</span> (
                    {dollars(hovered.top.amount)})
                  </div>
                )}
                <div className="pt-0.5 text-accent">Click for the breakdown</div>
              </div>
            ) : (
              <div className="mt-1 text-muted">No money found.</div>
            )}
          </div>
        )}
      </div>

      {offMap.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
          <span>Not shown on the map:</span>
          {offMap.map((code) => (
            <a
              key={code}
              href={hrefFor[code]}
              title={STATE_NAME[code]}
              className="flex items-center gap-1.5 rounded border border-slate-300 bg-white px-2 py-0.5 text-ink no-underline"
            >
              <span
                className="inline-block h-2.5 w-2.5 rounded-sm"
                style={{ backgroundColor: fill(byCode.get(code)) }}
              />
              {code} {fmt(value(byCode.get(code)))}
            </a>
          ))}
        </div>
      )}

      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-3 w-3 rounded-sm border border-black/10" style={{ backgroundColor: NONE }} />
          None
        </span>
        {labels.map((label, i) => (
          <span key={label} className="flex items-center gap-1.5">
            <span
              className="inline-block h-3 w-3 rounded-sm border border-black/10"
              style={{ backgroundColor: RAMP[i] }}
            />
            {label}
          </span>
        ))}
      </div>
    </div>
  );
}
