// Mirror of pge.graph.queries Pydantic models. Keep in sync when the API
// schema changes. We intentionally don't generate these from OpenAPI -- the
// surface is small enough that hand-typed beats a build step.

export interface NodeView {
  id: string;
  kind: string;
  name: string;
  attrs: Record<string, unknown>;
}

export interface EdgeView {
  id: string;
  kind: string;
  src_id: string;
  dst_id: string;
  evidence_type: "VERIFIED" | "REPORTED" | "INFERRED";
  source_name: string;
  source_id: string;
  as_of_date: string | null;
  strength: string | null;
  confidence: string | null;
  attrs: Record<string, unknown>;
}

export interface Subgraph {
  nodes: NodeView[];
  edges: EdgeView[];
}

export interface PathHop {
  edge_id: string;
  from_node: string;
  to_node: string;
}

export interface PathsView {
  paths: PathHop[][];
  nodes: NodeView[];
  edges: EdgeView[];
}

export interface NodeListResponse {
  nodes: NodeView[];
  limit: number;
  offset: number;
}

export interface HealthResponse {
  ok: boolean;
  nodes_total: number;
  edges_total: number;
  nodes_by_kind: Record<string, number>;
  edges_by_kind: Record<string, number>;
  edges_by_evidence: Record<string, number>;
}

// /map/politicians payload
export interface MapPolitician {
  id: string;
  name: string;
  party: string | null;
  state: string | null;
  chamber: "house" | "senate" | "executive" | null;
  district: string | null;
  latitude: number;
  longitude: number;
}

export interface MapPoliticiansResponse {
  politicians: MapPolitician[];
}

// /map/connections/{id} payload
export interface MapConnectionPac {
  id: string;
  name: string;
  amount_cents: number;
}

export interface MapConnectionCompany {
  company_id: string;
  name: string;
  domain: string | null;
  logo_url: string | null;
  hq_city: string | null;
  hq_state: string | null;
  latitude: number;
  longitude: number;
  total_cents: number;
  pacs: MapConnectionPac[];
}

export interface MapConnectionsResponse {
  politician: {
    id: string;
    name: string;
    party: string | null;
    state: string | null;
    chamber: string | null;
    district: string | null;
    latitude: number | null;
    longitude: number | null;
  };
  connections: MapConnectionCompany[];
}

// What a node "is" determines how we render it. Keep this in sync with the
// NodeKind literal in src/pge/schema/nodes.py.
export const NODE_KINDS = [
  "Politician",
  "PoliticalParty",
  "GovernmentBody",
  "Company",
  "PAC",
  "LobbyingFirm",
  "Individual",
  "Bill",
] as const;
export type NodeKind = (typeof NODE_KINDS)[number];

// /map/states payload
export type PartyCounts = Record<string, number>;

export interface StateSummary {
  code: string;
  members: number;
  senate: PartyCounts;
  house: PartyCounts;
  parties: PartyCounts;
  total_cents: number;
}

export interface DonationPeriod {
  first: string | null;
  last: string | null;
}

export interface MapStatesResponse {
  states: StateSummary[];
  donation_period: DonationPeriod;
}

// /states/{code} payload
export interface StateMember {
  id: string;
  name: string;
  state: string;
  party: string | null;
  chamber: "house" | "senate" | "executive" | null;
  district: string | null;
  total_cents: number;
}

export interface StateCompany {
  company_id: string;
  name: string;
  total_cents: number;
  recipients: number;
}

export interface StateDetailResponse {
  code: string;
  members: StateMember[];
  total_cents: number;
  companies: StateCompany[];
  donation_period: DonationPeriod;
}
