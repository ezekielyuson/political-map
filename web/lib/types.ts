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
  governor: Official | null;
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

// Roll-call votes
export type VotePosition = "yea" | "nay" | "present" | "not_voting" | "other";
export type VoteCategory = "legislation" | "nomination" | "procedural";

export interface RollCall {
  id: string;
  chamber: "house" | "senate";
  congress: number;
  session: number;
  number: number;
  voted_at: string | null;
  question: string;
  result: string;
  category: VoteCategory;
  measure: string | null;
  title: string | null;
  yeas: number;
  nays: number;
  present: number;
  not_voting: number;
  source_url: string;
  // From the bill's official summary; absent for nominations and for bills
  // too new to have one.
  description?: string | null;
  policy_area?: string | null;
  sponsor_id?: string | null;
  sponsor_name?: string | null;
  sponsor_party?: string | null;
  sponsor_state?: string | null;
}

export interface BillDetail {
  congress: number;
  measure: string;
  title: string | null;
  summary: string | null;
  summary_stage: string | null;
  summary_date: string | null;
  policy_area: string | null;
  sponsor_id: string | null;
  sponsor_name: string | null;
  sponsor_party: string | null;
  sponsor_state: string | null;
  cosponsors: number;
  introduced: string | null;
  latest_action: string | null;
  latest_action_date: string | null;
  url: string | null;
  source_url: string;
}

export interface VoteListResponse {
  votes: RollCall[];
  total: number;
  limit: number;
  offset: number;
}

export type PositionCounts = Record<VotePosition, number>;

export interface VoteMember {
  id: string;
  name: string | null;
  position: VotePosition;
  party: string | null;
  state: string | null;
}

export interface VoteDetailResponse {
  vote: RollCall;
  bill: BillDetail | null;
  members: VoteMember[];
  by_party: (PositionCounts & { party: string })[];
  by_state: (PositionCounts & { state: string })[];
}

export interface Bill {
  congress: number;
  measure: string;
  title: string | null;
  roll_calls: number;
  last_vote_id: string;
  last_chamber: "house" | "senate";
  last_voted_at: string | null;
  last_question: string;
  last_result: string;
  last_yeas: number;
  last_nays: number;
  description?: string | null;
  policy_area?: string | null;
  sponsor_id?: string | null;
  sponsor_name?: string | null;
  sponsor_party?: string | null;
  sponsor_state?: string | null;
}

export interface BillsResponse {
  bills: Bill[];
  total: number;
  limit: number;
  offset: number;
}

export interface PoliticianVotesResponse {
  votes: (RollCall & { position: VotePosition; nearby_trades?: NearbyTrades })[];
  positions: Partial<PositionCounts>;
  limit: number;
  offset: number;
}

export interface StateVote extends RollCall {
  delegation_yea: number;
  delegation_nay: number;
  delegation_present: number;
  delegation_not_voting: number;
}

export interface StateVotesResponse {
  code: string;
  votes: StateVote[];
}

// State and local officials
export interface Official {
  id: string;
  name: string;
  state: string;
  party: string | null;
  level: "state" | "local";
  office: string;
  jurisdiction: string | null;
  district: string | null;
  term_start: string | null;
  term_end: string | null;
  // False when the listed term has ended and the source has not been
  // updated with who holds the office now.
  term_current: boolean;
}

export interface StateOfficialsResponse {
  code: string;
  governor: Official | null;
  executives: Official[];
  legislature: Partial<
    Record<"state_upper" | "state_lower" | "state_legislature", PartyCounts>
  >;
  mayors: Official[];
}

// Presidential results by state. ``margin`` is Democratic minus Republican
// share of all votes, in points; ``shift`` is the change from the election
// before.
export interface PresidentialResult {
  year: number;
  dem_votes: number;
  rep_votes: number;
  total_votes: number;
  dem_candidate: string | null;
  rep_candidate: string | null;
  margin: number | null;
  shift: number | null;
  winner: "DEM" | "REP" | null;
}

export interface PresidentialResponse {
  years: number[];
  national: { year: number; margin: number | null }[];
  states: Record<string, PresidentialResult[]>;
  source_url: string | null;
}

// Campaign finance. All money is in cents.
export interface Campaign {
  cand_id: string;
  cycle: number;
  name: string;
  office: "H" | "S";
  state: string;
  district: string | null;
  party: string | null;
  status: "incumbent" | "challenger" | "open" | null;
  receipts: number;
  disbursements: number;
  cash_on_hand: number;
  debt: number;
  small_individual: number;
  large_individual: number;
  pac: number;
  party_committee: number;
  self_funded: number;
  other: number;
  coverage_end: string | null;
  politician_id: string | null;
  source_url: string;
  outside_support: number;
  outside_oppose: number;
}

export interface OutsideSpender {
  spender_id: string;
  spender_name: string;
  support: number;
  oppose: number;
  candidates?: number;
}

export interface CampaignListResponse {
  cycles: number[];
  cycle: number | null;
  total: number;
  limit?: number;
  offset?: number;
  campaigns: Campaign[];
}

export interface CampaignOverviewResponse {
  cycles: number[];
  cycle: number | null;
  totals?: {
    candidates: number;
    receipts: number;
    disbursements: number;
    small_individual: number;
    large_individual: number;
    pac: number;
    party_committee: number;
    self_funded: number;
    other: number;
    outside_support: number;
    outside_oppose: number;
    coverage_end: string | null;
  };
  contests?: {
    state: string;
    office: "H" | "S";
    district: string | null;
    candidates: number;
    receipts: number;
    outside: number;
  }[];
  spenders?: OutsideSpender[];
  states?: { state: string; receipts: number; outside: number }[];
  source_url?: string | null;
}

export interface CampaignCycle extends Campaign {
  spenders: OutsideSpender[];
  opponents?: Campaign[];
}

export interface CampaignDetailResponse {
  cand_id: string;
  name: string;
  cycles: CampaignCycle[];
}

export interface StateCampaignsResponse {
  cycles: number[];
  cycle: number | null;
  state?: string;
  total: number;
  receipts?: number;
  outside?: number;
  campaigns: Campaign[];
}

// --- big donors -------------------------------------------------------------

export type Lean = "DEM" | "REP" | null;

export interface Donor {
  donor_id: string;
  cycle: number;
  name: string;
  city: string | null;
  state: string | null;
  employer: string | null;
  occupation: string | null;
  total: number; // cents, like all money here
  to_dem: number;
  to_rep: number;
  to_unknown: number;
  committees: number;
  source_url: string;
}

export interface DonorListResponse {
  cycles: number[];
  cycle: number | null;
  total: number;
  donors: Donor[];
}

export interface DonorCommittee {
  cmte_id: string;
  cmte_name: string;
  cmte_kind: "candidate" | "party" | "super_pac" | "pac" | "other";
  lean: Lean;
  lean_basis: "party" | "candidate" | "spending" | null;
  amount: number;
}

export interface DonorOverviewResponse {
  cycles: number[];
  cycle: number | null;
  totals: {
    donors: number;
    total: number;
    to_dem: number;
    to_rep: number;
    to_unknown: number;
  } | null;
  committees: (DonorCommittee & { donors: number })[];
}

export interface DonorGift extends DonorCommittee {
  gifts: number;
  backed: {
    cand_id: string;
    name: string;
    party: string | null;
    office: "H" | "S";
    state: string;
    district: string | null;
    support: number;
    oppose: number;
  }[];
}

export interface DonorDetailResponse {
  donor_id: string;
  name: string;
  cycles: (Donor & { gifts: DonorGift[] })[];
}

// --- companies --------------------------------------------------------------

export interface GivingSplit {
  donors: number;
  donors_dem: number; // people whose money went mostly to that side
  donors_rep: number;
  gifts: number;
  to_dem: number;
  to_rep: number;
  to_unknown: number;
  total: number;
  // -1 all on the Democratic side, +1 all on the Republican side; null when
  // there are too few donors to say. By head count for people, by dollars
  // for a PAC.
  lean: number | null;
}

export interface CompanyGiving {
  people: GivingSplit; // executives + staff
  executives: GivingSplit;
  staff: GivingSplit;
  pac: GivingSplit;
}

export interface Company extends CompanyGiving {
  slug: string;
  name: string;
  sector: string;
}

export interface CompanyListResponse {
  cycles: number[];
  cycle: number | null;
  sectors: string[];
  companies: Company[];
}

export interface CompanyRecipient {
  recipient_id: string;
  name: string;
  kind: string;
  lean: Lean;
  amount: number;
  gifts: number;
}

export interface CompanyCycle extends CompanyGiving {
  cycle: number;
  recipients: { exec: CompanyRecipient[]; staff: CompanyRecipient[]; pac: CompanyRecipient[] };
  big_donors: {
    donor_id: string;
    name: string;
    occupation: string | null;
    total: number;
    to_dem: number;
    to_rep: number;
    to_unknown: number;
  }[];
}

export interface CompanyDetailResponse {
  slug: string;
  name: string;
  sector: string;
  cycles: CompanyCycle[];
}

// --- news -------------------------------------------------------------------

export interface NewsMember {
  id: string;
  name: string;
  party: string | null;
  state: string | null;
  chamber: "house" | "senate" | "governor" | "president" | "vice_president";
  recent: number; // articles naming them in the latest window
  prior: number; // and in the window before it
  outlets: number;
}

export interface NewsHeatResponse {
  first_date: string | null;
  last_date: string | null;
  days: number;
  has_prior: boolean;
  outlets: { outlet: string; articles: number; mentions: number }[];
  members: NewsMember[];
}

export interface PoliticianNewsResponse {
  total: number;
  articles: { link: string; outlet: string; published: string; title: string }[];
}

export type DisclosureOwner = "self" | "spouse" | "joint" | "dependent";

export interface DisclosureFiling {
  doc_id: string;
  kind: "trades" | "annual";
  year: number;
  filed: string;
  url: string;
  readable: number;
  items: number;
}

export interface DisclosureHolding {
  asset: string;
  held_in: string | null;
  ticker: string | null;
  asset_type: string | null;
  owner: DisclosureOwner;
  value_min: number | null;
  value_max: number | null;
  value_note: string | null;
}

export interface DisclosureTrade {
  asset: string;
  ticker: string | null;
  asset_type: string | null;
  owner: DisclosureOwner;
  tx_type: "purchase" | "sale" | "partial_sale" | "exchange";
  tx_date: string;
  notified: string;
  amount_min: number;
  amount_max: number | null;
  account: string | null;
  note: string | null;
  filed: string;
  url: string;
}

export interface DisclosuresResponse {
  coverage: boolean; // false when this member's chamber is not loaded
  annual: DisclosureFiling | null;
  holdings: DisclosureHolding[];
  holdings_total: number;
  holdings_range: { min: number; max: number; open_ended: boolean } | null;
  trades: DisclosureTrade[];
  trades_total: number;
  trade_filings: number;
  unreadable: DisclosureFiling[];
}

export interface NearbyTrade {
  asset: string;
  ticker: string | null;
  asset_type: string | null;
  owner: DisclosureOwner;
  tx_type: DisclosureTrade["tx_type"];
  tx_date: string;
  amount_min: number;
  amount_max: number | null;
  filed: string;
  url: string;
  days_from_vote: number; // negative = before the vote
}

export interface NearbyTrades {
  total: number;
  days: number;
  trades: NearbyTrade[];
}

export interface VoteTradesResponse {
  days: number;
  members: number;
  total: number;
  trades: (NearbyTrade & {
    id: string;
    name: string;
    position: string;
    party: string | null;
    state: string | null;
  })[];
}

interface TradePerson {
  id: string;
  name: string;
  party: string | null;
  state: string | null;
  chamber: string | null;
}

export interface TradesOverview {
  recent: (TradePerson & Omit<NearbyTrade, "days_from_vote">)[];
  most_active: (TradePerson & {
    trades: number;
    bought: number;
    sold: number;
    volume_min: number;
    volume_max: number;
    latest: string;
  })[];
  largest: (TradePerson & {
    holdings: number;
    year: number;
    value_min: number;
    value_max: number;
    open_ended: number;
  })[];
  totals: {
    trades: number;
    traders: number;
    members: number;
    first_date: string | null;
    last_filed: string | null;
  } | null;
}

export interface CompanyMapState {
  state: string;
  amount: number; // cents, to House and Senate candidates in the state
  people: number;
  pac: number;
  to_dem: number;
  to_rep: number;
  candidates: number;
  companies: number;
  raised: number; // everything the state's candidates raised
  share: number | null; // amount / raised
  top: { slug: string; name: string; amount: number } | null;
}

export interface CompanyMapResponse {
  cycle: number | null;
  cycles: number[];
  company: { slug: string; name: string; sector: string } | null;
  sector: string | null;
  sectors: string[];
  companies: { slug: string; name: string }[];
  states: CompanyMapState[];
  presidential: number;
  home: { state: string; amount: number; donors: number }[];
}

export interface CompanyStateResponse {
  state: string;
  cycle: number | null;
  total: number;
  raised: number;
  share: number | null;
  companies_total: number;
  companies: {
    slug: string;
    name: string;
    sector: string;
    amount: number;
    people: number;
    pac: number;
    to_dem: number;
    to_rep: number;
    candidates: number;
  }[];
  candidates: {
    cand_id: string;
    name: string;
    party: string | null;
    office: string;
    district: string | null;
    amount: number;
    people: number;
    pac: number;
    companies: number;
    receipts: number | null;
    share: number | null;
    politician_id: string | null;
    top: { slug: string; name: string; amount: number }[];
  }[];
}
