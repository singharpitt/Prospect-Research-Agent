/**
 * Typed API client.
 *
 * All requests go to same-origin `/api/*`. In development Vite proxies that to
 * the backend; in production a reverse proxy does. Keeping it same-origin means
 * the operator token never has to live in browser storage, where any XSS would
 * reach it.
 */

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly requestId?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    // Send the session cookie on every request so a logged-in browser is
    // authenticated without the UI holding the token.
    credentials: "same-origin",
    headers: { Accept: "application/json", ...(init?.headers ?? {}) },
  });

  if (!response.ok) {
    const requestId = response.headers.get("x-request-id") ?? undefined;
    let detail = response.statusText;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
      // FastAPI reports a malformed field as a list; the first is enough to act on.
      else if (typeof body?.detail?.[0]?.msg === "string") detail = body.detail[0].msg;
    } catch {
      /* a non-JSON error body is not itself an error worth reporting */
    }
    throw new ApiError(response.status, detail, requestId);
  }

  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

function withBody(method: string, body?: unknown): RequestInit {
  if (body === undefined) return { method };
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}

export const api = {
  get: <T,>(path: string) => request<T>(path),
  post: <T,>(path: string, body?: unknown) => request<T>(path, withBody("POST", body)),
  patch: <T,>(path: string, body?: unknown) => request<T>(path, withBody("PATCH", body)),
  put: <T,>(path: string, body?: unknown) => request<T>(path, withBody("PUT", body)),
  del: <T,>(path: string) => request<T>(path, withBody("DELETE")),
};

// --- Types (mirroring app/api/schemas.py) ---------------------------------

export type BlockerGroup = "ready" | "more_work" | "nothing_published" | "no_email";
export type Decision = "keep" | "research" | "not_fit";

export interface BlockerSummary {
  /** Everyone found, including people marked not a fit. */
  found: number;
  /** Everyone in the four groups. */
  total: number;
  groups: Record<BlockerGroup, number>;
  undecided: Record<BlockerGroup, number>;
  decisions: Record<Decision, number>;
}

export interface Review {
  id: string;
  person_id: string;
  prospect_id: string | null;
  full_name: string;
  decision: Decision;
}

export type OrgStatus =
  | "discovered" | "enriching" | "qualified" | "active"
  | "dormant" | "archived" | "rejected" | "merged";

export interface OrganizationSummary {
  id: string;
  canonical_name: string;
  primary_domain: string | null;
  country_code: string | null;
  industry: string | null;
  employee_count: number | null;
  status: OrgStatus;
  icp_score: number | null;
  icp_tier: "a" | "b" | "c" | "d" | null;
  priority_score: number;
  buyer_count: number;
  evidence_count: number;
  top_signal: string | null;
  buyers_by_blocker: Record<BlockerGroup, number>;
  rejected_because: string | null;
  phone: string | null;
  contact_email: string | null;
  first_seen_at: string | null;
  last_seen_at: string | null;
  refresh_due_at: string | null;
}

export interface DomainOut {
  id: string;
  hostname: string;
  registrable_domain: string;
  status: string;
  is_primary: boolean;
  resolves: boolean | null;
  http_status: number | null;
  title: string | null;
  is_parked: boolean | null;
  confidence: number;
  last_checked_at: string | null;
}

export interface SignalOut {
  id: string;
  signal_type: string;
  value_text: string | null;
  value_json: Record<string, unknown> | null;
  strength: number;
  observed_at: string;
  decays_at: string | null;
  is_active: boolean;
}

export interface EmailOut {
  id: string;
  address: string;
  status: string;
  origin: string;
  pattern_used: string | null;
  has_mx: boolean | null;
  is_role_account: boolean | null;
  confidence: number;
  last_validated_at: string | null;
}

export interface PersonOut {
  id: string;
  full_name: string;
  title_raw: string | null;
  buyer_tier: string;
  function: string | null;
  seniority_rank: number;
  confidence: number;
  verification_state: string;
  linkedin_url: string | null;
  phone: string | null;
  emails: EmailOut[];
}

export interface ResolvedAttribute {
  value: string | null;
  value_json: Record<string, unknown> | null;
  confidence: number;
  verification_state: string;
  source: string | null;
  source_trust: number | null;
  observed_at: string;
  evidence_id: string;
}

export interface OrganizationDetail extends OrganizationSummary {
  description: string | null;
  legal_form: string | null;
  founded_year: number | null;
  icp_profile_key: string | null;
  icp_reasons: IcpReasons | null;
  icp_evaluated_at: string | null;
  phone_country: string | null;
  headquarters_address: string | null;
  identity_confidence: number;
  refresh_interval_days: number;
  dormancy_level: number;
  merged_into_id: string | null;
  names: { name: string; name_type: string; is_primary: boolean }[];
  domains: DomainOut[];
  identifiers: { scheme: string; value: string; country_code: string | null }[];
  locations: { city: string | null; region: string | null; country_code: string | null }[];
  signals: SignalOut[];
  people: PersonOut[];
  technologies: { technology: string; category: string | null; confidence: number }[];
  resolved_attributes: Record<string, ResolvedAttribute>;
}

export interface IcpReasons {
  gates?: Record<string, string>;
  weights?: Record<string, { points: number; of: number; [k: string]: unknown }>;
  total?: number;
}

export interface EvidenceOut {
  id: string;
  attribute: string;
  subject_type: string;
  value_text: string | null;
  value_json: Record<string, unknown> | null;
  source_key: string | null;
  source_trust: number | null;
  source_url: string | null;
  collector: string;
  collector_version: string;
  extraction_locator: string | null;
  context_snippet: string | null;
  confidence: number;
  verification_state: string;
  is_current: boolean;
  observation_count: number;
  observed_at: string;
  last_seen_at: string;
  has_raw_document: boolean;
}

export type ProspectStatus =
  | "pending" | "accepted" | "company_contact_only" | "missing_contact"
  | "insufficient_evidence" | "rejected" | "suppressed";

export interface ProspectSummary {
  id: string;
  person_id: string;
  organization_id: string;
  full_name: string;
  title: string | null;
  buyer_tier: string;
  function: string | null;
  company_name: string;
  domain: string | null;
  country_code: string | null;
  city: string | null;
  industry: string | null;
  size_band: string | null;
  /** The organization's contact points. Never the person's. */
  company_email: string | null;
  company_phone: string | null;
  professional_url: string | null;
  personal_site: string | null;
  /** person_email | person_contact | company_only | none */
  contactability: string;
  email_address: string | null;
  email_status: string | null;
  /** How the address was obtained — separate from whether it validates. */
  email_acquisition: string | null;
  phone: string | null;
  /** A scheduling link the person published. */
  booking_url: string | null;
  icp_score: number | null;
  status: ProspectStatus;
  confidence: number;
  buyer_relevance: number;
  evidence_count: number;
  origin_source_key: string | null;
  first_accepted_at: string | null;
  last_evaluated_at: string | null;
  last_verified_at: string | null;
  refresh_due_at: string | null;
  blocker: BlockerGroup | null;
  blocker_why: string | null;
  blocker_next: string | null;
  tried: string[];
  review: Decision | null;
}

export interface AcceptanceCriterion {
  passed: boolean;
  detail: string;
  blocking: boolean;
}

export interface AcceptanceReasons {
  status: string;
  criteria: Record<string, AcceptanceCriterion>;
  confidence: Record<string, number>;
  buyer_relevance: number;
  blocking_failures: string[];
}

export interface ProspectEvidence {
  id: string;
  attribute: string;
  value: string | null;
  value_json: Record<string, unknown> | null;
  source: string | null;
  source_trust: number | null;
  source_url: string | null;
  collector: string;
  collector_version: string;
  extraction_locator: string | null;
  context_snippet: string | null;
  confidence: number;
  verification_state: string;
  observed_at: string;
  observation_count: number;
}

export interface ProspectDetail extends ProspectSummary {
  acceptance_reasons: AcceptanceReasons | null;
  organization_confidence: number;
  identity_confidence: number;
  role_confidence: number;
  contact_confidence: number;
  linkedin_url: string | null;
  company_address: string | null;
  company_email: string | null;
  industry: string | null;
  employee_count: number | null;
  emails: {
    address: string; status: string; acquisition: string;
    pattern_used: string | null; confidence: number;
    has_mx: boolean | null; last_validated_at: string | null;
  }[];
  domains: {
    hostname: string; status: string; is_primary: boolean;
    confidence: number; title: string | null;
  }[];
  person_evidence: ProspectEvidence[];
  organization_evidence: ProspectEvidence[];
}

export interface ProspectListResponse {
  total: number;
  limit: number;
  offset: number;
  items: ProspectSummary[];
  funnel: Record<string, number>;
  blockers: Record<BlockerGroup, number>;
}

export interface Paginated<T> {
  total: number;
  limit: number;
  offset: number;
  items: T[];
}

export interface QueueStat {
  job_type: string;
  pending: number;
  running: number;
  succeeded: number;
  failed: number;
  dead: number;
  cancelled: number;
  oldest_pending_age_seconds: number | null;
}

export interface DashboardStats {
  prospects_total: number;
  prospects_accepted: number;
  prospects_missing_contact: number;
  prospects_insufficient_evidence: number;
  prospects_rejected: number;
  organizations_total: number;
  organizations_qualified: number;
  organizations_active: number;
  organizations_rejected: number;
  organizations_discovered: number;
  organizations_imported: number;
  organizations_imported_waiting: number;
  domains_verified: number;
  buyers_total: number;
  emails_deliverable: number;
  evidence_rows: number;
  raw_documents: number;
  raw_bytes: number;
  deduplicated_fetches: number;
  /** Any contact detail at all — the top of the contact funnel. */
  contact_candidates: number;
  /** Contacts strong enough to act on. */
  usable_contacts: number;
  buyer_to_contact_pct: number;
  buyer_to_accepted_pct: number;
  merge_reviews_pending: number;
  hosts_in_cooldown: number;
  hosts_banned: number;
  queue: QueueStat[];
}

export interface FieldCoverage {
  field: string;
  populated: number;
  missing: number;
  coverage_pct: number;
  observed: number;
  inferred: number;
  stale: number;
  source_count: number;
  mean_confidence: number;
}

export interface CoverageReport {
  total_buyers: number;
  fields: FieldCoverage[];
  contactability: Record<string, number>;
  prospect_status: Record<string, number>;
  direct_person_contact_pct: number;
  company_contact_only_pct: number;
  useful_prospects: number;
  useful_prospect_pct: number;
  direct_contact_prospects: number;
  company_contact_prospects: number;
  no_contact_prospects: number;
  no_contact_pct: number;
}

export interface JobOut {
  id: string;
  job_type: string;
  status: string;
  attempts: number;
  max_attempts: number;
  last_error: string | null;
  subject: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface JobList {
  total: number;
  counts: Record<string, number>;
  items: JobOut[];
}

export interface Suppression {
  id: string;
  entry_type: "email" | "domain" | "organization" | "person";
  value_normalized: string;
  reason: string | null;
  created_at: string;
}

export interface SourceOut {
  key: string;
  name: string;
  kind: string;
  enabled: boolean;
  /** False for a source that only labels evidence; there is nothing to run. */
  runnable: boolean;
  trust_score: number;
  records_seen: number;
  organizations_created: number;
  organizations_qualified: number;
  domains_resolved: number;
  buyers_found: number;
  contacts_found: number;
  prospects: number;
  prospects_accepted: number;
  accepted_per_organization: number | null;
  buyer_rate: number | null;
  contact_rate: number | null;
  qualification_rate: number | null;
  creation_rate: number | null;
  fetch_success_rate: number | null;
  corroborations: number;
  contradictions: number;
  last_run_at: string | null;
  last_success_at: string | null;
}

export interface HostHealthOut {
  hostname: string;
  total_requests: number;
  total_failures: number;
  total_blocks: number;
  consecutive_failures: number;
  consecutive_blocks: number;
  min_interval_ms: number;
  avg_latency_ms: number | null;
  cooldown_until: string | null;
  is_banned: boolean;
  ban_reason: string | null;
  last_request_at: string | null;
}

export interface MergeReviewOut {
  id: string;
  survivor_id: string;
  candidate_id: string;
  survivor_name: string | null;
  candidate_name: string | null;
  decision: string;
  score: number;
  rules_matched: { rules?: Record<string, number>; vetoes?: string[] } | null;
  notes: string | null;
  decided_at: string;
}

// --- Briefs (v2 control surface) ------------------------------------------

export type WantedField =
  | "company_email" | "phone" | "linkedin_url" | "socials"
  | "person_email" | "address" | "booking_url";

export const WANTED_FIELDS: WantedField[] = [
  "company_email", "phone", "linkedin_url", "socials",
  "person_email", "address", "booking_url",
];

export type FieldStrictness = "keep_blank" | "reject_if_missing";
export type BriefStatus = "draft" | "active" | "paused" | "done";

export interface BriefGeography {
  country: string;
  regions: string[];
  cities: string[];
}

export interface Brief {
  id: string;
  name: string;
  status: BriefStatus;
  geography: BriefGeography;
  target_roles: string[];
  company_filters: {
    keywords: string[];
    name_excludes: string[];
    size_band: string | null;
    websites?: string[];
  };
  wanted_fields: WantedField[];
  field_strictness: Record<string, FieldStrictness>;
  company_limit: number;
  budget_cap: number;
  icp_profile_key: string | null;
  size_is_hard_gate: boolean;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface BriefRun {
  id: string;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  counters: Record<string, number> | null;
  budget_spent: number;
  last_error: string | null;
  created_at: string;
}

export interface BriefResults {
  counts: Record<string, number>;
  /** People found but not counted, by reason. */
  left_out: Record<string, number>;
  companies: {
    id: string; name: string; domain: string | null; country_code: string | null;
    size: string; score: number | null; excluded_because: string | null; buyers: number;
  }[];
  people: {
    prospect_id: string; person_id: string; organization_id: string; full_name: string;
    title: string | null; company_name: string; blocker: BlockerGroup;
    fields: Record<string, string>;
  }[];
}

export interface SearchStatus {
  connected: boolean;
  provider: string | null;
  used: number;
  limit: number;
}

// --- ICP profiles ---------------------------------------------------------

export interface IcpProfile {
  id: string;
  key: string;
  name: string;
  definition: Record<string, unknown>;
  is_default: boolean;
  created_at: string;
  updated_at: string;
}

// --- Auth ------------------------------------------------------------------

export interface AuthStatus {
  login_enabled: boolean;
  authenticated: boolean;
  email_required: boolean;
}

// --- Outreach -------------------------------------------------------------

export type Channel = "call" | "email";
export type Way = Channel | "whatsapp";
export type OutreachView = "due" | "new" | "later" | "interested" | "done";
export type CallOutcome =
  | "no_answer" | "call_back" | "interested" | "not_interested" | "wrong_number";

export type ReplyOutcome = "replied" | "interested" | "not_interested" | "bounced";

export interface ContactEvent {
  id: string;
  channel: Way;
  outcome: CallOutcome | ReplyOutcome | "sent";
  person_name: string | null;
  address: string | null;
  note: string | null;
  follow_up_on: string | null;
  subject: string | null;
  body: string | null;
  created_at: string;
}

export interface OutreachTarget {
  organization_id: string;
  company: string;
  city: string | null;
  product: string | null;
  website: string | null;
  country: string | null;
  limited: boolean;
  /** UK, and no page shows a limited company. */
  check_first: boolean;
  score: number | null;
  found_in: string | null;
  contacts: { name: string; role: string | null; phone: string | null; email: string | null }[];
  phones: string[];
  emails: string[];
  mobiles: string[];
  unanswered: Record<"email" | "whatsapp", number>;
  events: ContactEvent[];
  off_limits: boolean;
}

export interface OutreachList {
  total: number;
  counts: Record<OutreachView, number>;
  cities: string[];
  lists: ContactList[];
  countries: CountryCount[];
  industries: IndustryCount[];
  items: OutreachTarget[];
}

export interface CountryCount { code: string; count: number }
export interface IndustryCount { key: string; name: string; count: number }

export interface ContactList { id: string; name: string; count: number }

export interface TodayItem { channel: Way; target: OutreachTarget }

export interface TodayList {
  due: TodayItem[];
  fresh: TodayItem[];
  begun: number;
  per_day: number;
  lists: ContactList[];
  countries: CountryCount[];
  industries: IndustryCount[];
}

export interface ResultRow {
  name: string;
  contacted: number;
  answered: number;
  interested: number;
  won: number;
}
export type OutreachResults = Record<"total" | "list" | "city" | "channel" | "template", ResultRow[]>;

export type DealStage = "interested" | "meeting" | "quote" | "won" | "lost";

export interface Deal {
  organization_id: string;
  company: string;
  country: string | null;
  person: string | null;
  stage: DealStage;
  amount: number | null;
  currency: string;
  note: string | null;
  since: string;
  saved: boolean;
  quote: Quote | null;
}

export interface Quote {
  number?: string;
  made_on: string;
  sender: string;
  receiver: string;
  /** Amounts come back as text, so that no digit is lost. */
  items: { what: string; amount: string | number }[];
  currency: string;
  time_needed: string;
  valid_until: string | null;
  note: string;
}

export interface AutoSearch {
  id: string;
  name: string;
  country_code: string;
  places: string[];
  queries: string[];
  per_day: number;
  shopify_only: boolean;
  enabled: boolean;
  icp_profile_key: string | null;
  brief_id: string | null;
  last_run_at: string | null;
  last_result: {
    searched?: number; reused?: number; websites_seen?: number; websites_added?: number;
    set_aside?: number; stopped?: string | null;
  } | null;
  left: number;
  next_run_at: string | null;
}

export interface WorldArea {
  key: string;
  name: string;
  searches: number;
  websites: number;
  companies: number;
}

export interface WorldSettings {
  enabled: boolean;
  per_day: number;
  industries_off: string[];
  countries_off: string[];
}

export interface WorldSearch extends WorldSettings {
  used: number;
  limit: number;
  stops_at: number;
  searched: number;
  first_pass_left: number;
  running: boolean;
  last_run_at: string | null;
  last_result: {
    searched?: number; websites_seen?: number; websites_added?: number; stopped?: string | null;
  } | null;
  next_run_at: string | null;
  groups: { name: string; industries: WorldArea[] }[];
  countries: WorldArea[];
}

export interface SiteFinding { kind: string; sentence: string; url: string }

export interface SiteCheck {
  read_at: string | null;
  live: boolean;
  findings: SiteFinding[];
}

export interface EmailTemplate {
  id: string;
  name: string;
  subject: string;
  body: string;
  signature: string;
  country_code: string | null;
  channel: Way;
  step: number;
}

export interface EmailDraft {
  subject: string;
  body: string;
  missing: string[];
  written_by: "template" | "ai";
}

export interface ImportPreview {
  counts: Record<"new" | "matched" | "repeat" | "problem", number>;
  names: number;
  phones: number;
  emails: number;
  rows: {
    line: number;
    company: string;
    people: string[];
    result: "new" | "matched" | "repeat" | "problem";
    why: string | null;
    match_id: string | null;
    match_name: string | null;
    notes: string[];
  }[];
}

export interface CompanySearch {
  queries: string[];
  websites: {
    domain: string;
    title: string;
    snippet: string;
    query: string;
    place_seen: boolean;
    industry_seen: boolean;
    known_as: string | null;
  }[];
  searches_used: number;
  searches_reused: number;
  stopped: string | null;
}
