import { StateMap } from "@/components/state-map";
import { getMapStates } from "@/lib/api";
import type { MapStatesResponse } from "@/lib/types";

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
  try {
    data = await getMapStates();
  } catch (e) {
    error = e instanceof Error ? e.message : String(e);
  }
  const members = data?.states.reduce((n, s) => n + s.members, 0) ?? 0;

  return (
    <div className="space-y-4">
      <div className="space-y-2">
        <h1 className="text-2xl font-semibold text-ink">Congress by state</h1>
        <p className="text-sm text-muted max-w-2xl">
          {members} members of Congress, grouped by the state they represent.
          Select a state to see its delegation and the corporate PACs that
          fund it.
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
          initialState={state?.toUpperCase() ?? null}
        />
      )}
    </div>
  );
}
