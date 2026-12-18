// Thin fetch wrapper around the PGE API. All functions throw on non-2xx so
// callers don't have to thread error checks through their UI logic.
//
// The API is the `political-map-api` Vercel project (built from the repo
// root). Set NEXT_PUBLIC_API_URL to point somewhere else, such as a local
// `pge serve`; `next dev` defaults to localhost.

import type {
  CampaignCycle,
  CampaignDetailResponse,
  CampaignListResponse,
  CampaignOverviewResponse,
  NewsHeatResponse,
  CompanyMapResponse,
  CompanyStateResponse,
  DisclosuresResponse,
  TradesOverview,
  VoteTradesResponse,
  PoliticianNewsResponse,
  CompanyDetailResponse,
  CompanyListResponse,
  DonorDetailResponse,
  DonorListResponse,
  DonorOverviewResponse,
  StateCampaignsResponse,
  BillsResponse,
  PoliticianVotesResponse,
  PresidentialResponse,
  StateOfficialsResponse,
  StateVotesResponse,
  VoteCategory,
  VoteDetailResponse,
  VoteListResponse,
  EdgeView,
  HealthResponse,
  MapConnectionsResponse,
  MapPoliticiansResponse,
  MapStatesResponse,
  NodeListResponse,
  NodeView,
  PathsView,
  StateDetailResponse,
  Subgraph,
} from "./types";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL ??
  (process.env.NODE_ENV === "production"
    ? "https://political-map-api.vercel.app"
    : "http://localhost:8000");

class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
    this.name = "ApiError";
  }
}

async function jsonFetch<T>(path: string): Promise<T> {
  const url = `${API_BASE}${path}`;
  const res = await fetch(url, { cache: "no-store" });
  if (!res.ok) {
    const body = await res.text().catch(() => "");
    throw new ApiError(res.status, `${res.status} ${url}: ${body.slice(0, 200)}`);
  }
  return res.json() as Promise<T>;
}

export async function getHealth(): Promise<HealthResponse> {
  return jsonFetch<HealthResponse>("/health");
}

export async function searchNodes(opts: {
  q?: string;
  kind?: string;
  limit?: number;
  offset?: number;
}): Promise<NodeListResponse> {
  const params = new URLSearchParams();
  if (opts.q) params.set("q", opts.q);
  if (opts.kind) params.set("kind", opts.kind);
  if (opts.limit !== undefined) params.set("limit", String(opts.limit));
  if (opts.offset !== undefined) params.set("offset", String(opts.offset));
  const qs = params.toString();
  return jsonFetch<NodeListResponse>(`/nodes${qs ? "?" + qs : ""}`);
}

export async function getNode(id: string): Promise<NodeView | null> {
  try {
    return await jsonFetch<NodeView>(`/nodes/${encodeURIComponent(id)}`);
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
}

export async function getNeighbors(
  id: string,
  opts: { depth?: number; edgeKind?: string; nodeKind?: string } = {},
): Promise<Subgraph | null> {
  const params = new URLSearchParams();
  if (opts.depth !== undefined) params.set("depth", String(opts.depth));
  if (opts.edgeKind) params.set("edge_kind", opts.edgeKind);
  if (opts.nodeKind) params.set("node_kind", opts.nodeKind);
  const qs = params.toString();
  try {
    return await jsonFetch<Subgraph>(
      `/nodes/${encodeURIComponent(id)}/neighbors${qs ? "?" + qs : ""}`,
    );
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
}

export async function findPaths(opts: {
  from: string;
  to: string;
  maxDepth?: number;
  maxPaths?: number;
}): Promise<PathsView> {
  const params = new URLSearchParams({
    from: opts.from,
    to: opts.to,
  });
  if (opts.maxDepth !== undefined) params.set("max_depth", String(opts.maxDepth));
  if (opts.maxPaths !== undefined) params.set("max_paths", String(opts.maxPaths));
  return jsonFetch<PathsView>(`/paths?${params.toString()}`);
}

// Convenience: build an index of edges and nodes so renderers don't have to
// scan arrays repeatedly.
export function indexSubgraph(sg: { nodes: NodeView[]; edges: EdgeView[] }) {
  const nodesById = new Map<string, NodeView>(sg.nodes.map((n) => [n.id, n]));
  const edgesById = new Map<string, EdgeView>(sg.edges.map((e) => [e.id, e]));
  return { nodesById, edgesById };
}

export async function getMapPoliticians(opts: {
  chamber?: string;
  party?: string;
} = {}): Promise<MapPoliticiansResponse> {
  const params = new URLSearchParams();
  if (opts.chamber) params.set("chamber", opts.chamber);
  if (opts.party) params.set("party", opts.party);
  const qs = params.toString();
  return jsonFetch<MapPoliticiansResponse>(`/map/politicians${qs ? "?" + qs : ""}`);
}

export async function getMapConnections(
  id: string,
): Promise<MapConnectionsResponse | null> {
  try {
    return await jsonFetch<MapConnectionsResponse>(
      `/map/connections/${encodeURIComponent(id)}`,
    );
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
}

export async function getMapStates(): Promise<MapStatesResponse> {
  return jsonFetch<MapStatesResponse>("/map/states");
}

export async function getState(
  code: string,
): Promise<StateDetailResponse | null> {
  try {
    return await jsonFetch<StateDetailResponse>(
      `/states/${encodeURIComponent(code)}`,
    );
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
}

async function orNull<T>(path: string): Promise<T | null> {
  try {
    return await jsonFetch<T>(path);
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
}

export async function getVotes(opts: {
  chamber?: string;
  category?: VoteCategory;
  measure?: string;
  limit?: number;
  offset?: number;
} = {}): Promise<VoteListResponse> {
  const params = new URLSearchParams();
  if (opts.chamber) params.set("chamber", opts.chamber);
  if (opts.category) params.set("category", opts.category);
  if (opts.measure) params.set("measure", opts.measure);
  if (opts.limit !== undefined) params.set("limit", String(opts.limit));
  if (opts.offset !== undefined) params.set("offset", String(opts.offset));
  return jsonFetch<VoteListResponse>(`/votes?${params.toString()}`);
}

export async function getVote(id: string): Promise<VoteDetailResponse | null> {
  return orNull<VoteDetailResponse>(`/votes/${encodeURIComponent(id)}`);
}

export async function getBills(opts: {
  limit?: number;
  offset?: number;
} = {}): Promise<BillsResponse> {
  const params = new URLSearchParams();
  if (opts.limit !== undefined) params.set("limit", String(opts.limit));
  if (opts.offset !== undefined) params.set("offset", String(opts.offset));
  return jsonFetch<BillsResponse>(`/bills?${params.toString()}`);
}

export async function getPoliticianVotes(
  id: string,
  opts: { category?: VoteCategory; limit?: number } = {},
): Promise<PoliticianVotesResponse | null> {
  const params = new URLSearchParams();
  if (opts.category) params.set("category", opts.category);
  if (opts.limit !== undefined) params.set("limit", String(opts.limit));
  return orNull<PoliticianVotesResponse>(
    `/politicians/${encodeURIComponent(id)}/votes?${params.toString()}`,
  );
}

export async function getStateVotes(
  code: string,
  limit = 8,
): Promise<StateVotesResponse | null> {
  return orNull<StateVotesResponse>(
    `/states/${encodeURIComponent(code)}/votes?limit=${limit}`,
  );
}

export async function getStateOfficials(
  code: string,
): Promise<StateOfficialsResponse | null> {
  return orNull<StateOfficialsResponse>(
    `/states/${encodeURIComponent(code)}/officials`,
  );
}

export async function getPresidentialResults(): Promise<PresidentialResponse> {
  return jsonFetch<PresidentialResponse>("/elections/president");
}

export async function getCampaigns(opts: {
  cycle?: number;
  state?: string;
  office?: string;
  q?: string;
  sort?: string;
  limit?: number;
  offset?: number;
} = {}): Promise<CampaignListResponse> {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(opts)) {
    if (v !== undefined && v !== "") params.set(k, String(v));
  }
  return jsonFetch<CampaignListResponse>(`/campaigns?${params.toString()}`);
}

export async function getCampaignOverview(cycle?: number): Promise<CampaignOverviewResponse> {
  return jsonFetch<CampaignOverviewResponse>(
    `/campaigns/overview${cycle ? `?cycle=${cycle}` : ""}`,
  );
}

export async function getCampaign(candId: string): Promise<CampaignDetailResponse | null> {
  return orNull<CampaignDetailResponse>(`/campaigns/${encodeURIComponent(candId)}`);
}

export async function getStateCampaigns(
  code: string,
  opts: { cycle?: number; limit?: number } = {},
): Promise<StateCampaignsResponse> {
  const params = new URLSearchParams();
  if (opts.cycle) params.set("cycle", String(opts.cycle));
  if (opts.limit) params.set("limit", String(opts.limit));
  return jsonFetch<StateCampaignsResponse>(
    `/states/${encodeURIComponent(code)}/campaigns?${params.toString()}`,
  );
}

export async function getPoliticianCampaigns(id: string): Promise<{ campaigns: CampaignCycle[] }> {
  return jsonFetch<{ campaigns: CampaignCycle[] }>(
    `/politicians/${encodeURIComponent(id)}/campaigns`,
  );
}

export { ApiError };

export async function getDonors(
  opts: {
    cycle?: number;
    q?: string;
    state?: string;
    lean?: string;
    sort?: string;
    limit?: number;
    offset?: number;
  } = {},
): Promise<DonorListResponse> {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(opts)) {
    if (v !== undefined && v !== "") params.set(k, String(v));
  }
  return jsonFetch<DonorListResponse>(`/donors?${params.toString()}`);
}

export async function getDonorOverview(cycle?: number): Promise<DonorOverviewResponse> {
  return jsonFetch<DonorOverviewResponse>(`/donors/overview${cycle ? `?cycle=${cycle}` : ""}`);
}

export async function getDonor(id: string): Promise<DonorDetailResponse | null> {
  return orNull<DonorDetailResponse>(`/donors/${encodeURIComponent(id)}`);
}

export async function getCompanies(
  opts: { cycle?: number; sector?: string; sort?: string } = {},
): Promise<CompanyListResponse> {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(opts)) {
    if (v !== undefined && v !== "") params.set(k, String(v));
  }
  return jsonFetch<CompanyListResponse>(`/companies?${params.toString()}`);
}

export async function getCompanyMap(
  opts: { cycle?: number; slug?: string; sector?: string } = {},
): Promise<CompanyMapResponse> {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(opts)) {
    if (v !== undefined && v !== "") params.set(k, String(v));
  }
  return jsonFetch<CompanyMapResponse>(`/companies/map?${params.toString()}`);
}

export async function getCompanyState(
  code: string,
  cycle?: number,
): Promise<CompanyStateResponse> {
  return jsonFetch<CompanyStateResponse>(
    `/companies/states/${encodeURIComponent(code)}${cycle ? `?cycle=${cycle}` : ""}`,
  );
}

export async function getCompany(slug: string): Promise<CompanyDetailResponse | null> {
  return orNull<CompanyDetailResponse>(`/companies/${encodeURIComponent(slug)}`);
}

export async function getNewsHeat(days?: number): Promise<NewsHeatResponse> {
  return jsonFetch<NewsHeatResponse>(`/news/heat${days ? `?days=${days}` : ""}`);
}

export async function getPoliticianDisclosures(id: string): Promise<DisclosuresResponse> {
  return jsonFetch<DisclosuresResponse>(
    `/politicians/${encodeURIComponent(id)}/disclosures?trades=40`,
  );
}

export async function getVoteTrades(id: string): Promise<VoteTradesResponse> {
  return jsonFetch<VoteTradesResponse>(`/votes/${encodeURIComponent(id)}/trades`);
}

export async function getTradesOverview(): Promise<TradesOverview> {
  return jsonFetch<TradesOverview>("/trades?limit=60");
}

export async function getPoliticianNews(id: string): Promise<PoliticianNewsResponse> {
  return jsonFetch<PoliticianNewsResponse>(`/politicians/${encodeURIComponent(id)}/news`);
}
