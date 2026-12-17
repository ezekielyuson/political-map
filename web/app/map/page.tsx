import { StateMap } from "@/components/state-map";
import { getMapStates, getPresidentialResults } from "@/lib/api";
import type { MapStatesResponse, PresidentialResponse } from "@/lib/types";

export const dynamic = "force-dynamic";
export const metadata = { title: "Map — PGE" };

// Server-fetch the per-state rollup so the map paints with data. Selecting
// a state or a member fetches the detail client-side.
export default async function MapPage({
  searchParams,
}: {
  searchParams: Promise<{ state?: string }>;
}) {
  const { state } = await searchParams;
  let data: MapStatesResponse | null = null;
  let error: string | null = null;
  // History is optional: the map still works on a database without it.
  const elections: PresidentialResponse | null = await getPresidentialResults()
    .then((res) => (res.years.length > 0 ? res : null))
    .catch(() => null);
  try {
    data = await getMapStates();
  } catch (e) {
    error = e instanceof Error ? e.message : String(e);
  }

  return (
    <div className="space-y-4">
      <div className="space-y-2">
        <h1 className="text-2xl font-semibold text-ink">US politics by state</h1>
        <p className="text-sm text-muted max-w-2xl">
          Select a state to see who governs and represents it: the governor,
          state legislature and mayors, its members of Congress and how they
          vote, the corporate PACs that fund them, and how the state has voted
          for president since 1976.
        </p>
      </div>

      {error || !data ? (
        <div className="rounded-md border border-red-300 bg-red-50 p-4 text-sm text-red-800">
          Couldn&apos;t reach the API ({error}).
        </div>
      ) : (
        <StateMap
          states={data.states}
          donationPeriod={data.donation_period}
          elections={elections}
          initialState={state?.toUpperCase() ?? null}
        />
      )}
    </div>
  );
}
