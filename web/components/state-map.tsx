"use client";

import {
  CandidateLink,
  PartyDot,
  SourceBar,
  SourceLegend,
  cycleLabel,
  money,
  shortSeat,
} from "@/components/campaign-bits";
import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  getMapConnections,
  getState,
  getStateCampaigns,
  getStateOfficials,
  getStateVotes,
} from "@/lib/api";
import { PositionTally, formatDate } from "@/components/vote-bits";
import { OFF_MAP_CODES, STATE_NAME } from "@/lib/states";
import {
  MAP_HEIGHT as HEIGHT,
  MAP_WIDTH as WIDTH,
  STATE_CENTROID as CENTROID,
  STATE_SHAPES,
  projection,
} from "@/lib/us-shapes";
import type {
  DonationPeriod,
  MapConnectionsResponse,
  Official,
  PartyCounts,
  StateCampaignsResponse,
  PresidentialResponse,
  PresidentialResult,
  StateDetailResponse,
  StateMember,
  StateOfficialsResponse,
  StateSummary,
  StateVote,
} from "@/lib/types";

const PARTY_COLOR: Record<string, string> = {
  DEM: "#2563eb",
  REP: "#dc2626",
  IND: "#7c3aed",
};
const PARTY_LABEL: Record<string, string> = {
  DEM: "D",
  REP: "R",
  IND: "I",
};
const NO_DATA = "#f1f1f1";
const MONEY_COLOR = "#d96d1c";

// Diverging: two hues around a neutral midpoint.
const PARTY_BINS = [
  { min: 0.8, color: "#1b64be", label: "80%+ Democratic" },
  { min: 0.6, color: "#84b9f3", label: "60–80% Democratic" },
  { min: 0.4, color: "#e2e2e2", label: "Closely split" },
  { min: 0.2, color: "#f0a3a3", label: "60–80% Republican" },
  { min: -1, color: "#c9302f", label: "80%+ Republican" },
];
// Sequential: one hue, light to dark.
const MONEY_RAMP = ["#fde6d0", "#f9c08f", "#f0964f", "#d96d1c", "#a34a08"];

type Mode = "party" | "governor" | "president" | "shift" | "money";

// Diverging, three steps per arm. The lightest step still carries the
// winner's hue: a state won by a point was still won.
const MARGIN_BINS = [
  { min: 15, color: "#1b64be", label: "D +15 or more" },
  { min: 5, color: "#6aabf1", label: "D +5 to 15" },
  { min: 0, color: "#cce3fd", label: "D under 5" },
  { min: -5, color: "#f8d4d3", label: "R under 5" },
  { min: -15, color: "#e98584", label: "R +5 to 15" },
  { min: -Infinity, color: "#c9302f", label: "R +15 or more" },
];
// Diverging around no change.
const SHIFT_BINS = [
  { min: 10, color: "#1b64be", label: "10+ toward Democrats" },
  { min: 3, color: "#84b9f3", label: "3 to 10 toward Democrats" },
  { min: -3, color: "#e2e2e2", label: "Under 3 either way" },
  { min: -10, color: "#f0a3a3", label: "3 to 10 toward Republicans" },
  { min: -Infinity, color: "#c9302f", label: "10+ toward Republicans" },
];

// "D +3.2" / "R +12.0" from a signed margin.
export function marginLabel(margin: number | null): string {
  if (margin === null) return "no result";
  if (margin === 0) return "Even";
  return `${margin > 0 ? "D" : "R"} +${Math.abs(margin).toFixed(1)}`;
}

function lastName(name: string | null): string {
  if (!name) return "?";
  const parts = name.replace(/,? (Jr|Sr|II|III)\.?$/i, "").split(" ");
  return parts[parts.length - 1];
}

// Categorical: the governor's party.
const GOVERNOR_COLOR: Record<string, string> = {
  DEM: "#1b64be",
  REP: "#c9302f",
};
const GOVERNOR_OTHER = "#7c3aed";

const OFFICE_LABEL: Record<string, string> = {
  governor: "Governor",
  lt_governor: "Lieutenant Governor",
  attorney_general: "Attorney General",
  secretary_of_state: "Secretary of State",
  chief_election_officer: "Chief Election Officer",
  treasurer: "Treasurer",
  auditor: "Auditor",
  state_upper: "State Senate",
  state_lower: "State House",
  state_legislature: "Legislature",
};

function partyName(party: string | null): string {
  if (!party) return "no party listed";
  return (
    { DEM: "Democrat", REP: "Republican", IND: "Independent" }[party] ?? party
  );
}

function dollars(cents: number): string {
  return (
    "$" + (cents / 100).toLocaleString("en-US", { maximumFractionDigits: 0 })
  );
}

function partyBreakdown(counts: PartyCounts): string {
  const order = ["DEM", "REP", "IND"];
  const keys = [
    ...order.filter((k) => counts[k]),
    ...Object.keys(counts).filter((k) => !order.includes(k)),
  ];
  return keys.map((k) => `${counts[k]} ${PARTY_LABEL[k] ?? k}`).join(", ");
}

function count(counts: PartyCounts): number {
  return Object.values(counts).reduce((a, b) => a + b, 0);
}

function demShare(s: StateSummary): number | null {
  const dem = s.parties.DEM ?? 0;
  const rep = s.parties.REP ?? 0;
  return dem + rep === 0 ? null : dem / (dem + rep);
}

function perMember(s: StateSummary): number {
  return s.members ? s.total_cents / s.members : 0;
}

function periodLabel(p: DonationPeriod): string {
  if (!p.first || !p.last) return "no donation data loaded";
  const a = p.first.slice(0, 4);
  const b = p.last.slice(0, 4);
  return a === b ? a : `${a}–${b}`;
}

interface Props {
  states: StateSummary[];
  donationPeriod: DonationPeriod;
  initialState?: string | null;
  elections?: PresidentialResponse | null;
}

export function StateMap({
  states,
  donationPeriod,
  initialState,
  elections = null,
}: Props) {
  const years = elections?.years ?? [];
  const [year, setYear] = useState<number>(years[years.length - 1] ?? 0);
  const resultFor = (code: string, y: number = year): PresidentialResult | null =>
    elections?.states[code]?.find((r) => r.year === y) ?? null;
  const byCode = useMemo(
    () => new Map(states.map((s) => [s.code, s])),
    [states],
  );
  const [mode, setMode] = useState<Mode>("party");
  const [hover, setHover] = useState<{ code: string; x: number; y: number } | null>(
    null,
  );
  const [selected, setSelected] = useState<string | null>(
    initialState && byCode.has(initialState) ? initialState : null,
  );
  const [detail, setDetail] = useState<StateDetailResponse | null>(null);
  const [detailError, setDetailError] = useState(false);
  const [stateVotes, setStateVotes] = useState<StateVote[] | null>(null);
  const [officials, setOfficials] = useState<StateOfficialsResponse | null>(null);
  const [campaigns, setCampaigns] = useState<StateCampaignsResponse | null>(null);
  const [member, setMember] = useState<StateMember | null>(null);
  const [connections, setConnections] = useState<MapConnectionsResponse | null>(
    null,
  );

  useEffect(() => {
    if (mode === "shift" && years.length > 1 && year === years[0]) setYear(years[1]);
  }, [mode, year, years]);

  // Money bins: quintiles of per-member dollars across states with any.
  const moneyBreaks = useMemo(() => {
    const vals = states
      .map(perMember)
      .filter((v) => v > 0)
      .sort((a, b) => a - b);
    if (vals.length === 0) return [];
    // Rounded to whole thousands of dollars so the legend reads cleanly.
    const breaks = [0.2, 0.4, 0.6, 0.8].map((q) => {
      const v = vals[Math.min(vals.length - 1, Math.floor(q * vals.length))];
      return Math.max(100_000, Math.round(v / 100_000) * 100_000);
    });
    return [...new Set(breaks)];
  }, [states]);

  function fill(code: string): string {
    if (mode === "president" || mode === "shift") {
      const r = resultFor(code);
      const v = mode === "president" ? r?.margin : r?.shift;
      if (v === null || v === undefined) return NO_DATA;
      const bins = mode === "president" ? MARGIN_BINS : SHIFT_BINS;
      return bins.find((b) => v >= b.min)!.color;
    }
    const s = byCode.get(code);
    if (!s) return NO_DATA;
    if (mode === "governor") {
      const party = s.governor?.party;
      if (!party) return NO_DATA;
      return GOVERNOR_COLOR[party] ?? GOVERNOR_OTHER;
    }
    if (mode === "party") {
      const share = demShare(s);
      if (share === null) return NO_DATA;
      return PARTY_BINS.find((b) => share >= b.min)!.color;
    }
    const v = perMember(s);
    if (v <= 0) return NO_DATA;
    return MONEY_RAMP[moneyBreaks.filter((b) => v >= b).length];
  }

  useEffect(() => {
    setDetail(null);
    setDetailError(false);
    setMember(null);
    setStateVotes(null);
    setOfficials(null);
    setCampaigns(null);
    if (!selected) return;
    let cancelled = false;
    getStateCampaigns(selected, { limit: 5 })
      .then((res) => !cancelled && setCampaigns(res))
      .catch(() => undefined);
    getStateOfficials(selected)
      .then((res) => !cancelled && setOfficials(res))
      .catch(() => undefined);
    getStateVotes(selected, 6)
      .then((res) => !cancelled && setStateVotes(res?.votes ?? []))
      .catch(() => !cancelled && setStateVotes([]));
    getState(selected)
      .then((res) => {
        if (cancelled) return;
        if (res) setDetail(res);
        else setDetailError(true);
      })
      .catch(() => !cancelled && setDetailError(true));
    const url = new URL(window.location.href);
    url.searchParams.set("state", selected);
    window.history.replaceState(null, "", url);
    return () => {
      cancelled = true;
    };
  }, [selected]);

  useEffect(() => {
    setConnections(null);
    if (!member) return;
    let cancelled = false;
    getMapConnections(member.id)
      .then((res) => !cancelled && setConnections(res))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [member]);

  // Arcs from the selected member's state to each donor company's HQ.
  const arcs = useMemo(() => {
    if (!member || !connections) return [];
    const origin = CENTROID[member.state];
    if (!origin) return [];
    const max = Math.max(...connections.connections.map((c) => c.total_cents), 1);
    return connections.connections.flatMap((c) => {
      const p = projection([c.longitude, c.latitude]);
      if (!p) return [];
      const [x1, y1] = origin;
      const [x2, y2] = p;
      const dist = Math.hypot(x2 - x1, y2 - y1);
      // Control point lifted above the midpoint so arcs bow upward.
      const mx = (x1 + x2) / 2;
      const my = (y1 + y2) / 2 - dist * 0.25;
      return [
        {
          id: c.company_id,
          name: c.name,
          total: c.total_cents,
          d: `M${x1},${y1} Q${mx},${my} ${x2},${y2}`,
          x: x2,
          y: y2,
          width: 1 + 3 * (c.total_cents / max),
        },
      ];
    });
  }, [member, connections]);

  const hovered = hover ? byCode.get(hover.code) : null;
  const period = periodLabel(donationPeriod);
  const offMap = OFF_MAP_CODES.filter((c) => byCode.has(c));
  const selectedShape = STATE_SHAPES.find((s) => s.code === selected);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="text-muted">Color states by</span>
        <div className="inline-flex max-w-full flex-wrap rounded-md border border-slate-300 bg-white p-0.5">
          {(
            [
              ["party", "Delegation party"],
              ["governor", "Governor"],
              ...(elections
                ? ([
                    ["president", "Presidential vote"],
                    ["shift", "Shift"],
                  ] as [Mode, string][])
                : []),
              ["money", "Corporate PAC money"],
            ] as [Mode, string][]
          ).map(([m, label]) => (
            <button
              key={m}
              onClick={() => setMode(m)}
              aria-pressed={mode === m}
              className={`rounded px-3 py-1 ${
                mode === m ? "bg-ink text-white" : "text-ink hover:bg-slate-100"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {(mode === "president" || mode === "shift") && (
        <div className="flex flex-wrap items-center gap-1.5 text-sm">
          <span className="mr-1.5 text-muted">Election</span>
          {years.map((y, i) => {
            const disabled = mode === "shift" && i === 0;
            return (
              <button
                key={y}
                onClick={() => setYear(y)}
                disabled={disabled}
                aria-pressed={year === y}
                className={`rounded border px-2 py-0.5 tabular-nums ${
                  year === y
                    ? "border-ink bg-ink text-white"
                    : disabled
                      ? "border-slate-200 text-slate-300"
                      : "border-slate-300 bg-white text-ink hover:bg-slate-100"
                }`}
              >
                {y}
              </button>
            );
          })}
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="space-y-3">
          <div
            className="relative rounded-lg border border-slate-200 bg-white p-2"
            onMouseLeave={() => setHover(null)}
          >
            <svg
              viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
              className="block h-auto w-full"
              role="group"
              aria-label="Map of US states"
            >
              {STATE_SHAPES.map((s) => (
                <path
                  key={s.code}
                  d={s.d}
                  fill={fill(s.code)}
                  stroke="#ffffff"
                  strokeWidth={1}
                  strokeLinejoin="round"
                  className="cursor-pointer outline-none hover:brightness-95 focus-visible:brightness-90"
                  role="button"
                  tabIndex={0}
                  aria-label={s.name}
                  aria-pressed={selected === s.code}
                  onClick={() => setSelected(s.code)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      setSelected(s.code);
                    }
                  }}
                  onMouseMove={(e) => {
                    const box = e.currentTarget.ownerSVGElement!.parentElement!.getBoundingClientRect();
                    setHover({
                      code: s.code,
                      x: e.clientX - box.left,
                      y: e.clientY - box.top,
                    });
                  }}
                />
              ))}
              {selectedShape && (
                <path
                  d={selectedShape.d}
                  fill="none"
                  stroke="#0f172a"
                  strokeWidth={2.5}
                  strokeLinejoin="round"
                  pointerEvents="none"
                />
              )}
              {arcs.map((a) => (
                <path
                  key={a.id}
                  d={a.d}
                  fill="none"
                  stroke={MONEY_COLOR}
                  strokeWidth={a.width}
                  strokeLinecap="round"
                  opacity={0.8}
                  pointerEvents="none"
                />
              ))}
              {arcs.map((a) => (
                <circle
                  key={a.id}
                  cx={a.x}
                  cy={a.y}
                  r={5}
                  fill={MONEY_COLOR}
                  stroke="#ffffff"
                  strokeWidth={2}
                >
                  <title>{`${a.name}: ${dollars(a.total)}`}</title>
                </circle>
              ))}
            </svg>

            {hover && (
              <div
                className="pointer-events-none absolute z-10 w-56 rounded-md border border-slate-200 bg-white p-2.5 text-xs shadow-md"
                style={{
                  left: Math.max(8, hover.x - (hover.x > 500 ? 236 : -12)),
                  top: hover.y + 12,
                }}
              >
                <div className="text-sm font-semibold text-ink">
                  {STATE_NAME[hover.code] ?? hover.code}
                </div>
                {hovered ? (
                  <dl className="mt-1 space-y-0.5 text-muted">
                    {(mode === "president" || mode === "shift") &&
                      (() => {
                        const r = resultFor(hover.code);
                        if (!r) return null;
                        return (
                          <>
                            <div>
                              {r.year} president:{" "}
                              <span className="text-ink">
                                {marginLabel(r.margin)} (
                                {lastName(
                                  r.winner === "DEM" ? r.dem_candidate : r.rep_candidate,
                                )}
                                )
                              </span>
                            </div>
                            {r.shift !== null && (
                              <div>
                                Shift from {r.year - 4}:{" "}
                                <span className="text-ink">
                                  {Math.abs(r.shift).toFixed(1)} toward{" "}
                                  {r.shift >= 0 ? "Democrats" : "Republicans"}
                                </span>
                              </div>
                            )}
                          </>
                        );
                      })()}
                    {hovered.governor && (
                      <div>
                        Governor:{" "}
                        <span className="text-ink">
                          {hovered.governor.name} (
                          {PARTY_LABEL[hovered.governor.party ?? ""] ??
                            hovered.governor.party ??
                            "?"}
                          )
                        </span>
                      </div>
                    )}
                    <div>
                      Senate: <span className="text-ink">{partyBreakdown(hovered.senate) || "none"}</span>
                    </div>
                    <div>
                      House: <span className="text-ink">{partyBreakdown(hovered.house) || "none"}</span>
                    </div>
                    <div>
                      Corporate PAC money:{" "}
                      <span className="text-ink">{dollars(hovered.total_cents)}</span>
                    </div>
                    <div>
                      Per member:{" "}
                      <span className="text-ink">{dollars(perMember(hovered))}</span>
                    </div>
                  </dl>
                ) : (
                  <div className="mt-1 text-muted">No members loaded.</div>
                )}
              </div>
            )}
          </div>

          {offMap.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
              <span>Not shown on the map:</span>
              {offMap.map((code) => (
                <button
                  key={code}
                  onClick={() => setSelected(code)}
                  aria-pressed={selected === code}
                  title={STATE_NAME[code]}
                  className={`flex items-center gap-1.5 rounded border bg-white px-2 py-0.5 text-ink ${
                    selected === code ? "border-ink" : "border-slate-300"
                  }`}
                >
                  <span
                    className="inline-block h-2.5 w-2.5 rounded-sm"
                    style={{ backgroundColor: fill(code) }}
                  />
                  {code}
                </button>
              ))}
            </div>
          )}

          <Legend mode={mode} moneyBreaks={moneyBreaks} period={period} year={year} />
        </div>

        <StatePanel
          code={selected}
          summary={selected ? byCode.get(selected) ?? null : null}
          detail={detail}
          votes={stateVotes}
          officials={officials}
          history={selected ? elections?.states[selected] ?? null : null}
          year={mode === "president" || mode === "shift" ? year : null}
          sourceUrl={elections?.source_url ?? null}
          campaigns={campaigns}
          error={detailError}
          period={period}
          member={member}
          onMember={(m) => setMember(member?.id === m.id ? null : m)}
          connections={connections}
        />
      </div>

      <details className="text-sm">
        <summary className="cursor-pointer text-muted">
          View all states as a table
        </summary>
        <div className="mt-2 overflow-x-auto rounded-md border border-slate-200 bg-white">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 text-muted">
              <tr>
                <th className="px-3 py-2 font-medium">State</th>
                <th className="px-3 py-2 font-medium">Senate</th>
                <th className="px-3 py-2 font-medium">House</th>
                <th className="px-3 py-2 text-right font-medium">
                  Corporate PAC money
                </th>
                <th className="px-3 py-2 text-right font-medium">Per member</th>
              </tr>
            </thead>
            <tbody>
              {states.map((s) => (
                <tr key={s.code} className="border-b border-slate-100 last:border-0">
                  <td className="px-3 py-1.5">
                    <button
                      className="underline"
                      onClick={() => setSelected(s.code)}
                    >
                      {STATE_NAME[s.code] ?? s.code}
                    </button>
                  </td>
                  <td className="px-3 py-1.5">{partyBreakdown(s.senate) || "–"}</td>
                  <td className="px-3 py-1.5">{partyBreakdown(s.house) || "–"}</td>
                  <td className="px-3 py-1.5 text-right tabular-nums">
                    {dollars(s.total_cents)}
                  </td>
                  <td className="px-3 py-1.5 text-right tabular-nums">
                    {dollars(perMember(s))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}

function Legend({
  mode,
  moneyBreaks,
  period,
  year,
}: {
  mode: Mode;
  moneyBreaks: number[];
  period: string;
  year: number;
}) {
  const items =
    mode === "president"
      ? MARGIN_BINS.map((b) => ({ color: b.color, label: b.label }))
      : mode === "shift"
      ? SHIFT_BINS.map((b) => ({ color: b.color, label: b.label }))
      : mode === "governor"
      ? [
          { color: GOVERNOR_COLOR.DEM, label: "Democrat" },
          { color: GOVERNOR_COLOR.REP, label: "Republican" },
          { color: GOVERNOR_OTHER, label: "Other party" },
        ]
      : mode === "party"
      ? [...PARTY_BINS].reverse().map((b) => ({ color: b.color, label: b.label }))
      : moneyBreaks.length === 0
        ? []
        : MONEY_RAMP.slice(0, moneyBreaks.length + 1).map((color, i) => ({
            color,
            label:
              i === 0
                ? `under ${dollars(moneyBreaks[0])}`
                : i === moneyBreaks.length
                  ? `${dollars(moneyBreaks[i - 1])}+`
                  : `${dollars(moneyBreaks[i - 1])}–${dollars(moneyBreaks[i])}`,
          }));
  return (
    <div className="space-y-1.5 text-xs text-muted">
      <div>
        {mode === "president"
          ? `${year} presidential vote: winner's lead in percentage points of all votes cast`
          : mode === "shift"
          ? `Change in the presidential margin from ${year - 4} to ${year}, in percentage points`
          : mode === "governor"
          ? "Party of each state's governor"
          : mode === "party"
          ? "Share of each state's members of Congress, by party"
          : `Donations from tracked corporate PACs per member of Congress, ${period}`}
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1">
        {items.map((it) => (
          <span key={it.label} className="flex items-center gap-1.5">
            <span
              className="inline-block h-3 w-3 rounded-sm border border-black/10"
              style={{ backgroundColor: it.color }}
            />
            {it.label}
          </span>
        ))}
        {mode === "money" && items.length === 0 && (
          <span>No donation data loaded.</span>
        )}
      </div>
    </div>
  );
}

function PartyBar({ counts }: { counts: PartyCounts }) {
  const total = count(counts);
  if (total === 0) return null;
  const order = ["DEM", "IND", "REP"];
  const keys = [
    ...order.filter((k) => counts[k]),
    ...Object.keys(counts).filter((k) => !order.includes(k)),
  ];
  return (
    <div className="flex h-2 gap-0.5 overflow-hidden rounded-sm">
      {keys.map((k) => (
        <div
          key={k}
          style={{
            width: `${(counts[k] / total) * 100}%`,
            backgroundColor: PARTY_COLOR[k] ?? "#94a3b8",
          }}
        />
      ))}
    </div>
  );
}

function StatePanel({
  code,
  summary,
  detail,
  votes,
  officials,
  history,
  year,
  sourceUrl,
  campaigns,
  error,
  period,
  member,
  onMember,
  connections,
}: {
  code: string | null;
  summary: StateSummary | null;
  detail: StateDetailResponse | null;
  votes: StateVote[] | null;
  officials: StateOfficialsResponse | null;
  history: PresidentialResult[] | null;
  year: number | null;
  sourceUrl: string | null;
  campaigns: StateCampaignsResponse | null;
  error: boolean;
  period: string;
  member: StateMember | null;
  onMember: (m: StateMember) => void;
  connections: MapConnectionsResponse | null;
}) {
  if (!code || !summary) {
    return (
      <aside className="rounded-lg border border-dashed border-slate-300 bg-white p-5 text-sm text-muted">
        Select a state to see its senators and representatives, and which
        companies&apos; PACs fund them.
      </aside>
    );
  }
  const senate = count(summary.senate);
  const house = count(summary.house);
  return (
    <aside className="space-y-4 rounded-lg border border-slate-200 bg-white p-5 text-sm lg:max-h-[640px] lg:overflow-y-auto">
      <div>
        <h2 className="text-lg font-semibold text-ink">
          {STATE_NAME[code] ?? code}
        </h2>
        <p className="text-xs text-muted">
          In Congress: {senate} {senate === 1 ? "senator" : "senators"} ·{" "}
          {house} {house === 1 ? "House member" : "House members"}
        </p>
      </div>

      <div className="space-y-2">
        {senate > 0 && (
          <div>
            <div className="mb-1 flex justify-between text-xs">
              <span className="text-muted">U.S. Senate</span>
              <span>{partyBreakdown(summary.senate)}</span>
            </div>
            <PartyBar counts={summary.senate} />
          </div>
        )}
        {house > 0 && (
          <div>
            <div className="mb-1 flex justify-between text-xs">
              <span className="text-muted">U.S. House</span>
              <span>{partyBreakdown(summary.house)}</span>
            </div>
            <PartyBar counts={summary.house} />
          </div>
        )}
      </div>

      {history && history.length > 0 && (
        <PresidentialHistory history={history} year={year} sourceUrl={sourceUrl} />
      )}

      {officials && <StateGovernment officials={officials} />}

      <h3 className="!mb-0 border-t border-slate-200 pt-4 text-xs font-medium uppercase tracking-wide text-muted">
        In Congress
      </h3>

      <div>
        <div className="text-2xl font-semibold tabular-nums text-ink">
          {dollars(summary.total_cents)}
        </div>
        <div className="text-xs text-muted">
          from tracked corporate PACs to this delegation, {period}
        </div>
      </div>

      {campaigns && campaigns.cycle !== null && campaigns.campaigns.length > 0 && (
        <section className="space-y-2">
          <h3 className="text-xs font-medium uppercase tracking-wide text-muted">
            Campaign money, {cycleLabel(campaigns.cycle)}
          </h3>
          <p className="leading-snug">
            <span className="font-medium text-ink">{money(campaigns.receipts ?? 0)}</span> raised
            by {campaigns.total} House and Senate candidates, plus{" "}
            <span className="font-medium text-ink">{money(campaigns.outside ?? 0)}</span> spent
            by outside groups.
          </p>
          <ul className="space-y-2">
            {campaigns.campaigns.map((c) => (
              <li key={c.cand_id}>
                <div className="flex items-baseline justify-between gap-2">
                  <span className="min-w-0 truncate">
                    <PartyDot party={c.party} />
                    <CandidateLink c={c} />
                    <span className="ml-1.5 text-xs text-muted">{shortSeat(c)}</span>
                  </span>
                  <span className="tabular-nums text-ink">{money(c.receipts)}</span>
                </div>
                <div className="mt-1">
                  <SourceBar totals={c} height={6} />
                </div>
              </li>
            ))}
          </ul>
          <SourceLegend />
          <a
            href={`/campaigns?cycle=${campaigns.cycle}&state=${campaigns.state}#candidates`}
            className="inline-block text-xs"
          >
            All {campaigns.total} candidates →
          </a>
        </section>
      )}

      {error && <p className="text-red-700">Couldn&apos;t load this state.</p>}
      {!detail && !error && <p className="text-muted">Loading…</p>}

      {detail && detail.companies.length > 0 && (
        <section>
          <h3 className="mb-1.5 text-xs font-medium uppercase tracking-wide text-muted">
            Top donor companies
          </h3>
          <ol className="space-y-1">
            {detail.companies.slice(0, 5).map((c) => (
              <li key={c.company_id} className="flex justify-between gap-2">
                <Link
                  href={`/nodes/${encodeURIComponent(c.company_id)}`}
                  className="truncate"
                >
                  {c.name}
                </Link>
                <span className="shrink-0 tabular-nums text-muted">
                  {dollars(c.total_cents)}
                </span>
              </li>
            ))}
          </ol>
        </section>
      )}

      {votes && votes.length > 0 && (
        <section>
          <h3 className="mb-1.5 text-xs font-medium uppercase tracking-wide text-muted">
            Recent votes on legislation
          </h3>
          <ul className="space-y-2.5">
            {votes.map((v) => (
              <li key={v.id}>
                <Link href={`/votes/${v.id}`} className="block leading-snug">
                  {v.measure}
                  {v.title ? `: ${v.title}` : ""}
                </Link>
                <div className="text-xs text-muted">
                  {v.chamber === "house" ? "House" : "Senate"} ·{" "}
                  {formatDate(v.voted_at)} · {v.question} · {v.result}
                </div>
                {v.description && (
                  <p className="mt-0.5 text-xs leading-snug text-slate-700">{v.description}</p>
                )}
                <PositionTally
                  label="This delegation"
                  yea={v.delegation_yea}
                  nay={v.delegation_nay}
                  other={v.delegation_present + v.delegation_not_voting}
                />
              </li>
            ))}
          </ul>
        </section>
      )}

      {detail && (
        <section>
          <h3 className="mb-1.5 text-xs font-medium uppercase tracking-wide text-muted">
            Delegation
          </h3>
          <p className="mb-2 text-xs text-muted">
            Select a member to draw their donor companies on the map.
          </p>
          <ul className="-mx-2">
            {detail.members.map((m) => {
              const active = member?.id === m.id;
              return (
                <li key={m.id}>
                  <button
                    onClick={() => onMember(m)}
                    aria-pressed={active}
                    className={`flex w-full items-center gap-2 rounded px-2 py-1 text-left ${
                      active ? "bg-slate-100" : "hover:bg-slate-50"
                    }`}
                  >
                    <span
                      className="inline-block h-2.5 w-2.5 shrink-0 rounded-full"
                      style={{
                        backgroundColor: PARTY_COLOR[m.party ?? ""] ?? "#94a3b8",
                      }}
                    />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-ink">{m.name}</span>
                      <span className="block text-xs text-muted">
                        {PARTY_LABEL[m.party ?? ""] ?? m.party ?? "?"} ·{" "}
                        {m.chamber === "senate"
                          ? "Senate"
                          : m.district && m.district !== "0"
                            ? `House, district ${m.district}`
                            : "House"}
                      </span>
                    </span>
                    <span className="shrink-0 text-xs tabular-nums text-muted">
                      {dollars(m.total_cents)}
                    </span>
                  </button>
                  {active && (
                    <div className="mx-2 mb-2 rounded border border-slate-200 p-2 text-xs">
                      {!connections ? (
                        <span className="text-muted">Loading donors…</span>
                      ) : connections.connections.length === 0 ? (
                        <span className="text-muted">
                          No donations from tracked corporate PACs.
                        </span>
                      ) : (
                        <ul className="space-y-0.5">
                          {connections.connections.slice(0, 8).map((c) => (
                            <li key={c.company_id} className="flex justify-between gap-2">
                              <span className="truncate">{c.name}</span>
                              <span className="shrink-0 tabular-nums text-muted">
                                {dollars(c.total_cents)}
                              </span>
                            </li>
                          ))}
                          {connections.connections.length > 8 && (
                            <li className="text-muted">
                              and {connections.connections.length - 8} more
                            </li>
                          )}
                        </ul>
                      )}
                      <Link
                        href={`/nodes/${encodeURIComponent(m.id)}`}
                        className="mt-1.5 inline-block"
                      >
                        Full profile →
                      </Link>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      )}
    </aside>
  );
}

function OfficialLine({ person, label }: { person: Official; label: string }) {
  return (
    <div className="flex items-start gap-2">
      <span
        className="mt-1.5 inline-block h-2.5 w-2.5 shrink-0 rounded-full"
        style={{ backgroundColor: PARTY_COLOR[person.party ?? ""] ?? "#94a3b8" }}
      />
      <div className="min-w-0">
        <Link href={`/nodes/${encodeURIComponent(person.id)}`}>{person.name}</Link>
        <div className="text-xs text-muted">
          {label} · {partyName(person.party)}
          {!person.term_current && person.term_end && (
            <> · listed term ended {formatDate(person.term_end)}</>
          )}
        </div>
      </div>
    </div>
  );
}

function StateGovernment({ officials }: { officials: StateOfficialsResponse }) {
  const [allMayors, setAllMayors] = useState(false);
  const { governor, executives, legislature, mayors } = officials;
  const chambers = Object.entries(legislature) as [string, PartyCounts][];
  if (!governor && executives.length === 0 && chambers.length === 0 && mayors.length === 0) {
    return null;
  }
  const shownMayors = allMayors ? mayors : mayors.slice(0, 6);
  return (
    <section className="space-y-3 border-t border-slate-200 pt-4">
      <h3 className="text-xs font-medium uppercase tracking-wide text-muted">
        State government
      </h3>
      {governor && <OfficialLine person={governor} label="Governor" />}
      {executives.map((e) => (
        <OfficialLine key={e.id} person={e} label={OFFICE_LABEL[e.office] ?? e.office} />
      ))}
      {chambers.map(([office, counts]) => (
        <div key={office}>
          <div className="mb-1 flex justify-between gap-2 text-xs">
            <span className="text-muted">{OFFICE_LABEL[office] ?? office}</span>
            <span>{partyBreakdown(counts)}</span>
          </div>
          <PartyBar counts={counts} />
        </div>
      ))}

      {mayors.length > 0 && (
        <div>
          <h3 className="mb-1.5 mt-4 text-xs font-medium uppercase tracking-wide text-muted">
            Mayors ({mayors.length})
          </h3>
          <ul className="space-y-1">
            {shownMayors.map((m) => (
              <li key={m.id} className="flex justify-between gap-2">
                <span className="min-w-0 truncate">
                  <span className="text-muted">{m.jurisdiction ?? "?"}: </span>
                  <Link href={`/nodes/${encodeURIComponent(m.id)}`}>{m.name}</Link>
                </span>
                <span className="shrink-0 text-xs text-muted">
                  {m.party
                    ? (PARTY_LABEL[m.party] ?? m.party)
                    : ""}
                  {!m.term_current && m.term_end
                    ? ` term to ${m.term_end.slice(0, 4)}`
                    : ""}
                </span>
              </li>
            ))}
          </ul>
          {mayors.length > 6 && (
            <button
              className="mt-1.5 text-xs underline"
              onClick={() => setAllMayors(!allMayors)}
            >
              {allMayors ? "Show fewer" : `Show all ${mayors.length}`}
            </button>
          )}
        </div>
      )}
    </section>
  );
}

// Margin in each presidential election: Democratic wins rise above the
// line, Republican wins fall below it.
function PresidentialHistory({
  history,
  year,
  sourceUrl,
}: {
  history: PresidentialResult[];
  year: number | null;
  sourceUrl: string | null;
}) {
  const [hoverYear, setHoverYear] = useState<number | null>(null);
  const latest = history[history.length - 1];
  const focus =
    history.find((r) => r.year === (hoverYear ?? year)) ?? latest;

  const W = 280;
  const H = 96;
  const mid = H / 2;
  const scale = Math.max(...history.map((r) => Math.abs(r.margin ?? 0)), 10);
  const slot = W / history.length;
  const bar = Math.min(14, slot - 4);

  // Elections where the winning party changed from the one before.
  const flips = history.filter(
    (r, i) => i > 0 && r.winner && history[i - 1].winner && r.winner !== history[i - 1].winner,
  );
  const streakStart = (() => {
    let i = history.length - 1;
    while (i > 0 && history[i - 1].winner === latest.winner) i--;
    return history[i].year;
  })();
  const party = (w: string | null) => (w === "DEM" ? "Democratic" : "Republican");

  return (
    <section className="space-y-2 border-t border-slate-200 pt-4">
      <h3 className="text-xs font-medium uppercase tracking-wide text-muted">
        Presidential vote, {history[0].year}–{latest.year}
      </h3>
      <p className="leading-snug">
        {flips.length === 0 ? (
          <>
            Voted {party(latest.winner)} in every election since {history[0].year}.
          </>
        ) : (
          <>
            Voted {party(latest.winner)}{" "}
            {streakStart === latest.year
              ? `in ${latest.year}`
              : `in every election since ${streakStart}`}
            . Changed party {flips.length} {flips.length === 1 ? "time" : "times"}:{" "}
            {flips
              .map((f) => `${f.year} to ${f.winner === "DEM" ? "D" : "R"}`)
              .join(", ")}
            .
          </>
        )}
      </p>

      <svg
        viewBox={`0 0 ${W} ${H + 14}`}
        className="block w-full"
        role="img"
        aria-label="Presidential margin by election"
        onMouseLeave={() => setHoverYear(null)}
      >
        <line x1={0} x2={W} y1={mid} y2={mid} stroke="#cbd5e1" strokeWidth={1} />
        {history.map((r, i) => {
          const m = r.margin ?? 0;
          const h = Math.max(1.5, (Math.abs(m) / scale) * (mid - 4));
          const x = i * slot + (slot - bar) / 2;
          const active = r.year === focus.year;
          return (
            <g key={r.year} onMouseEnter={() => setHoverYear(r.year)}>
              <rect x={i * slot} y={0} width={slot} height={H + 14} fill="transparent" />
              <rect
                x={x}
                y={m >= 0 ? mid - h : mid}
                width={bar}
                height={h}
                rx={2}
                fill={m >= 0 ? PARTY_COLOR.DEM : PARTY_COLOR.REP}
                opacity={active ? 1 : 0.55}
              />
              {(i % 2 === 0 || active) && (
                <text
                  x={i * slot + slot / 2}
                  y={H + 11}
                  textAnchor="middle"
                  fontSize={9}
                  fill={active ? "#0f172a" : "#64748b"}
                  fontWeight={active ? 600 : 400}
                >
                  {`\u2019${String(r.year).slice(2)}`}
                </text>
              )}
            </g>
          );
        })}
      </svg>

      <div className="text-xs text-muted">
        <span className="font-medium text-ink">
          {focus.year}: {marginLabel(focus.margin)}
        </span>{" "}
        · {lastName(focus.dem_candidate)} (D){" "}
        {((focus.dem_votes / focus.total_votes) * 100).toFixed(1)}%,{" "}
        {lastName(focus.rep_candidate)} (R){" "}
        {((focus.rep_votes / focus.total_votes) * 100).toFixed(1)}%
        {focus.shift !== null && (
          <>
            {" "}
            · shifted {Math.abs(focus.shift).toFixed(1)} toward{" "}
            {focus.shift >= 0 ? "Democrats" : "Republicans"}
          </>
        )}
      </div>
      {sourceUrl && (
        <a href={sourceUrl} target="_blank" rel="noreferrer" className="text-xs">
          Source: MIT Election Lab ↗
        </a>
      )}
    </section>
  );
}
