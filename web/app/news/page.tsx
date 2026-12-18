import Link from "next/link";
import { PartyDot, Tabs, Tile } from "@/components/campaign-bits";
import { formatDate } from "@/components/vote-bits";
import { getNewsHeat } from "@/lib/api";
import { STATE_NAME } from "@/lib/states";
import type { NewsHeatResponse, NewsMember } from "@/lib/types";

export const dynamic = "force-dynamic";
export const metadata = { title: "In the news — PGE" };

const WINDOWS = [
  ["7", "Last 7 days"],
  ["14", "Last 14 days"],
  ["30", "Last 30 days"],
];

// Cold to hot: one hue, darker with more coverage. Zero is a cool gray so
// "not mentioned" reads as absent rather than as a low value.
const HEAT = [
  { min: 0, color: "#e2e8f0", label: "Not named" },
  { min: 1, color: "#fed7aa", label: "1" },
  { min: 2, color: "#fdba74", label: "2–3" },
  { min: 4, color: "#f97316", label: "4–7" },
  { min: 8, color: "#c2410c", label: "8–15" },
  { min: 16, color: "#7c2d12", label: "16 or more" },
];

function heatColor(n: number): string {
  let color = HEAT[0].color;
  for (const step of HEAT) if (n >= step.min) color = step.color;
  return color;
}

function profile(m: NewsMember): string {
  return `/nodes/${encodeURIComponent(m.id)}`;
}

// The District of Columbia's mayor sits in the governors' list.
function role(m: NewsMember): string {
  if (m.chamber === "president") return "President";
  if (m.chamber === "vice_president") return "Vice President";
  if (m.chamber === "governor") return m.state === "DC" ? "Mayor, DC" : `Governor, ${m.state}`;
  return `${m.chamber === "senate" ? "Senate" : "House"}, ${m.state}`;
}

function inCongress(m: NewsMember): boolean {
  return m.chamber === "house" || m.chamber === "senate";
}

function articles(n: number): string {
  return `${n} ${n === 1 ? "article" : "articles"}`;
}

function HeatGrid({
  title,
  members,
  note,
  keepOrder,
}: {
  title: string;
  members: NewsMember[];
  note?: string;
  keepOrder?: boolean;
}) {
  const sorted = keepOrder ? members : [...members].sort(
    (a, b) => (a.state ?? "").localeCompare(b.state ?? "") || a.name.localeCompare(b.name),
  );
  return (
    <div className="space-y-1.5">
      <h3 className="text-sm font-medium text-ink">
        {title}{" "}
        <span className="font-normal text-muted">· {note ?? `${members.length} members, by state`}</span>
      </h3>
      <div className="flex flex-wrap gap-[3px]">
        {sorted.map((m) => (
          <Link
            key={m.id}
            href={profile(m)}
            title={`${m.name} (${role(m)}): ${m.recent === 0 ? "not named" : articles(m.recent)}`}
            aria-label={`${m.name}, ${role(m)}: ${articles(m.recent)}`}
            className="h-4 w-4 rounded-sm hover:ring-2 hover:ring-ink"
            style={{ backgroundColor: heatColor(m.recent) }}
          />
        ))}
      </div>
    </div>
  );
}

function Ranked({
  members,
  max,
  detail,
}: {
  members: NewsMember[];
  max: number;
  detail: (m: NewsMember) => string;
}) {
  return (
    <ul className="space-y-2.5">
      {members.map((m) => (
        <li key={m.id} className="text-sm">
          <div className="flex items-baseline justify-between gap-3">
            <span className="min-w-0 truncate">
              <PartyDot party={m.party} />
              <Link href={profile(m)}>{m.name}</Link>
              <span className="text-xs text-muted">
                {" "}
                · {role(m)}
              </span>
            </span>
            <span className="tabular-nums text-ink">{m.recent}</span>
          </div>
          <div
            className="mt-1 h-1.5 rounded-sm"
            style={{
              width: `${Math.max(1, (m.recent / max) * 100)}%`,
              backgroundColor: heatColor(m.recent),
            }}
          />
          <div className="mt-0.5 text-xs text-muted">{detail(m)}</div>
        </li>
      ))}
    </ul>
  );
}

export default async function NewsPage({
  searchParams,
}: {
  searchParams: Promise<{ days?: string }>;
}) {
  const sp = await searchParams;
  const days = WINDOWS.some(([v]) => v === sp.days) ? Number(sp.days) : 14;
  let data: NewsHeatResponse | null = null;
  let error: string | null = null;
  try {
    data = await getNewsHeat(days);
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
  if (!data || !data.last_date || !data.first_date) {
    return (
      <div className="space-y-2">
        <h1 className="text-2xl font-semibold text-ink">In the news</h1>
        <p className="text-sm text-muted">No news scan has been loaded yet.</p>
      </div>
    );
  }

  const members = data.members;
  const named = members.filter((m) => m.recent > 0);
  const quiet = members.filter((m) => m.recent === 0);
  const top = [...named].sort((a, b) => b.recent - a.recent || b.outlets - a.outlets).slice(0, 15);
  const max = Math.max(1, ...top.map((m) => m.recent));
  const rising = members
    .filter((m) => m.recent - m.prior >= 2)
    .sort((a, b) => b.recent - b.prior - (a.recent - a.prior))
    .slice(0, 10);
  const fading = members
    .filter((m) => m.prior - m.recent >= 2)
    .sort((a, b) => b.prior - b.recent - (a.prior - a.recent))
    .slice(0, 10);
  const tracked =
    Math.round((Date.parse(data.last_date) - Date.parse(data.first_date)) / 86_400_000) + 1;
  const totalArticles = data.outlets.reduce((sum, o) => sum + o.articles, 0);

  return (
    <div className="space-y-8">
      <div className="space-y-3">
        <h1 className="text-2xl font-semibold text-ink">In the news</h1>
        <p className="max-w-2xl text-sm text-muted">
          Who the major outlets are writing about, among the President, Vice President,
          governors and members of Congress: who is getting more attention and who has dropped
          out of view. Counted from the politics coverage of{" "}
          {data.outlets.map((o) => o.outlet).join(", ")}, through {formatDate(data.last_date)}.
        </p>
        <div className="text-sm">
          <Tabs options={WINDOWS} current={String(days)} hrefFor={(v) => `/news?days=${v}`} />
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-3">
        <Tile
          label="Named at least once"
          value={`${named.length} of ${members.length}`}
          note={`politicians tracked, in ${totalArticles.toLocaleString()} articles`}
        />
        <Tile
          label="Not named at all"
          value={`${quiet.length}`}
          note={`${Math.round((quiet.length / Math.max(1, members.length)) * 100)}% of those tracked`}
        />
        <Tile
          label="Most covered"
          value={top[0]?.name ?? "—"}
          note={top[0] ? `${articles(top[0].recent)} across ${top[0].outlets} outlets` : undefined}
        />
      </div>

      <section className="space-y-4 rounded-lg border border-slate-200 bg-white p-5">
        <div>
          <h2 className="font-semibold text-ink">Hot and cold</h2>
          <p className="text-xs text-muted">
            One square per person, coloured by the number of articles naming them. Hover for the
            name, or tap to open their profile.
          </p>
        </div>
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
          {HEAT.map((h) => (
            <span key={h.label} className="inline-flex items-center gap-1.5">
              <span className="inline-block h-3 w-3 rounded-sm" style={{ backgroundColor: h.color }} />
              {h.label}
            </span>
          ))}
        </div>
        <div className="grid gap-4 sm:grid-cols-[auto_1fr]">
          <HeatGrid
            title="White House"
            note="President, Vice President"
            members={members
              .filter((m) => m.chamber === "president" || m.chamber === "vice_president")
              .sort((a, b) => a.chamber.localeCompare(b.chamber))}
            keepOrder
          />
          <HeatGrid
            title="Governors"
            note={`${members.filter((m) => m.chamber === "governor").length}, by state`}
            members={members.filter((m) => m.chamber === "governor")}
          />
        </div>
        <HeatGrid title="Senate" members={members.filter((m) => m.chamber === "senate")} />
        <HeatGrid title="House" members={members.filter((m) => m.chamber === "house")} />
      </section>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="space-y-3 rounded-lg border border-slate-200 bg-white p-5">
          <h2 className="font-semibold text-ink">Most covered</h2>
          <Ranked
            members={top}
            max={max}
            detail={(m) => `${articles(m.recent)} across ${m.outlets} ${m.outlets === 1 ? "outlet" : "outlets"}`}
          />
        </section>

        <div className="space-y-6">
          {data.has_prior ? (
            <>
              <section className="space-y-3 rounded-lg border border-slate-200 bg-white p-5">
                <div>
                  <h2 className="font-semibold text-ink">Rising</h2>
                  <p className="text-xs text-muted">
                    More coverage than in the {days} days before.
                  </p>
                </div>
                {rising.length > 0 ? (
                  <Ranked
                    members={rising}
                    max={Math.max(1, ...rising.map((m) => m.recent))}
                    detail={(m) => `up from ${m.prior}`}
                  />
                ) : (
                  <p className="text-sm text-muted">No one is up by two or more.</p>
                )}
              </section>
              <section className="space-y-3 rounded-lg border border-slate-200 bg-white p-5">
                <div>
                  <h2 className="font-semibold text-ink">Fading</h2>
                  <p className="text-xs text-muted">
                    Less coverage than in the {days} days before.
                  </p>
                </div>
                {fading.length > 0 ? (
                  <Ranked
                    members={fading}
                    max={Math.max(1, ...fading.map((m) => m.prior))}
                    detail={(m) => `down from ${m.prior}`}
                  />
                ) : (
                  <p className="text-sm text-muted">No one is down by two or more.</p>
                )}
              </section>
            </>
          ) : (
            <section className="space-y-2 rounded-lg border border-slate-200 bg-white p-5">
              <h2 className="font-semibold text-ink">Rising and fading</h2>
              <p className="text-sm text-muted">
                Not enough history yet. The record starts on {formatDate(data.first_date)} (
                {tracked} {tracked === 1 ? "day" : "days"} so far); comparing two {days}-day
                periods needs {days * 2} days. Try a shorter window, or check back.
              </p>
            </section>
          )}

          <section className="space-y-3 rounded-lg border border-slate-200 bg-white p-5">
            <h2 className="font-semibold text-ink">By outlet</h2>
            <ul className="space-y-1 text-sm">
              {data.outlets.map((o) => (
                <li key={o.outlet} className="flex justify-between gap-3">
                  <span>{o.outlet}</span>
                  <span className="tabular-nums text-muted">
                    {articles(o.articles)} naming someone tracked
                  </span>
                </li>
              ))}
            </ul>
          </section>
        </div>
      </div>

      <details className="rounded-lg border border-slate-200 bg-white p-4 text-sm">
        <summary className="cursor-pointer font-medium text-ink">
          Out of the news: {quiet.length} not named in the last {days} days
        </summary>
        <p className="mt-3 flex flex-wrap gap-x-3 gap-y-1 text-muted">
          {quiet.map((m) => (
            <Link key={m.id} href={profile(m)} className="whitespace-nowrap">
              {m.name} ({inCongress(m) ? m.state : role(m)})
            </Link>
          ))}
        </p>
      </details>

      <details className="rounded-lg border border-slate-200 bg-white p-4 text-sm text-muted">
        <summary className="cursor-pointer font-medium text-ink">How this is worked out</summary>
        <ul className="mt-3 list-disc space-y-1.5 pl-5">
          <li>
            Every six hours the site reads each outlet&apos;s politics feed and records which
            current members of Congress, governors, and the President and Vice President each
            new article names. The counts here are refreshed
            every two days.
          </li>
          <li>
            A person is matched by full name (&ldquo;Chuck Schumer&rdquo;) or by title and last
            name (&ldquo;Sen. Schumer&rdquo;, &ldquo;Gov. Newsom&rdquo;) when only one person
            fits. A last name on its own is not counted, so some mentions are missed. The one
            exception is the President, whom headlines name by surname alone; that makes his
            count far higher than anyone else&apos;s and not comparable with theirs.
          </li>
          <li>
            Feeds differ: some carry the whole article and some only a headline and a sentence,
            so outlets with fuller feeds contribute more mentions. Treat the numbers as a
            measure of attention, not an exact count.
          </li>
          <li>
            Being named says nothing about why. Coverage can be praise, criticism or a passing
            reference.
          </li>
          <li>
            History began on {formatDate(data.first_date)}. The President, Vice President and
            governors were added on Dec 18, 2026, so their earlier coverage is undercounted.
            Mayors, cabinet members and candidates are not tracked.
          </li>
        </ul>
      </details>
    </div>
  );
}
