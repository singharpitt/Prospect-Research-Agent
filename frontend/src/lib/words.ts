/** Plain words for the pipeline's own vocabulary. One place, so a job or a
 *  status is called the same thing on every screen. */

import type { BlockerGroup } from "./api";

export const BLOCKERS: Record<
  BlockerGroup,
  { title: string; css: string; mark: string; head: string; why: string }
> = {
  ready: {
    title: "Ready to contact", css: "g-ready", mark: "Go",
    head: "People you can contact now",
    why: "Each has a contact route of their own, with a page that proves it.",
  },
  more_work: {
    title: "More work can help", css: "g-work", mark: "Can be fixed",
    head: "More work can help here",
    why: "Something is still missing. Often it is one more address that shows how the company writes them, or a page nobody has read yet.",
  },
  nothing_published: {
    title: "Nothing published", css: "g-nothing", mark: "Free search finished",
    head: "Free searching is finished",
    why: "Every free method ran and found nothing. Choose another channel or let them go.",
  },
  no_email: {
    title: "Company takes no email", css: "g-nomail", mark: "Email impossible",
    head: "Email cannot work here",
    why: "These company domains accept no mail. A call, a form or a profile page is left.",
  },
};
export const GROUPS = Object.keys(BLOCKERS) as BlockerGroup[];

const map = (words: Record<string, string>) => (key: string | null | undefined) =>
  key ? words[key] ?? sentence(key) : "";

/** "organization.open_roles" to "Open roles", for anything not named below. */
export function sentence(key: string): string {
  const last = key.split(".").pop()!.replace(/_/g, " ").trim();
  return last.charAt(0).toUpperCase() + last.slice(1);
}

export const jobWord = map({
  "source.discover": "Read a source list", "domain.verify": "Check a website",
  "org.score_icp": "Score a company", "buyer.discover": "Find buyers",
  "contact.acquire": "Find contact details", "email.infer": "Work out an address",
  "person.find_linkedin": "Find a LinkedIn link", "prospect.evaluate": "Judge a person",
  "brief.run": "Start a brief", "brief.track": "Follow a brief",
  "brief.learn": "Learn names from saved pages", "auto.search": "Automatic search",
  "world.search": "Whole world search",
  "maintenance.reap": "Clean up stuck jobs", "maintenance.backup": "Back up the data",
  "maintenance.schedule_refresh": "Plan rechecks",
  "maintenance.source_intake": "Look for new companies",
});

export const triedWord = map({
  stored_pages: "company pages", person_page: "their own page",
  personal_site: "personal site", domain_pattern: "address pattern", imprint: "imprint",
});

export const tierWord = map({
  tier_1: "Founder, owner or chief", tier_2: "C-level executive",
  tier_3: "Head of a function", tier_4: "Director", non_buyer: "No buying power",
});

export const orgStatusWord = map({
  discovered: "Just found", enriching: "Being read", qualified: "Good match",
  active: "Good match, someone reachable", dormant: "Asleep", archived: "Archived",
  rejected: "Rejected", merged: "Merged",
});

export const briefStatusWord = map({
  draft: "Draft", active: "Active", paused: "Paused", done: "Done",
});

export const outcomeWord = map({
  no_answer: "No answer", call_back: "Call back", interested: "Interested",
  not_interested: "Not interested", wrong_number: "Wrong number", sent: "Email sent",
  replied: "Replied", bounced: "Address does not work",
});

export const attributeWord = map({
  "organization.listed_person": "Named on your list",
  "organization.name": "Name", "organization.phone": "Phone",
  "organization.email": "Company mailbox", "organization.address": "Address",
  "organization.country_code": "Country", "organization.open_roles": "Open jobs",
  "organization.buyer_discovery": "Search for buyers", "domain.candidate": "Possible website",
  "domain.verification": "Website check", "person.title": "Role",
  "person.employment": "Works here", "person.email": "Address",
  "person.contact_search": "Search for a contact", "prospect.acceptance": "Verdict",
  "person.booking_link": "Booking page",
});

export const acquisitionWord = map({
  observed: "Seen on a public page", structured: "Read from page data",
  provided: "Given by you", pattern_inferred: "Guessed from the company's pattern, never seen",
});

export const emailStatusWord = map({
  deliverable: "the mail server accepts it",
  accept_all: "the company accepts every address, so it cannot be confirmed",
  unknown: "not checked yet", role_account: "a shared mailbox",
  undeliverable: "the mail server refuses it", invalid_syntax: "not a valid address",
  no_domain: "the domain does not exist", no_mx: "the domain takes no mail",
  disposable: "a throwaway address",
});

export const fieldWord = map({
  person_email: "Personal email", company_email: "Company email", phone: "Phone",
  linkedin_url: "LinkedIn link", socials: "Social links", address: "Address",
  booking_url: "Booking link",
});

export const kindWord = map({
  ats: "Job board", registry: "Company register", procurement: "Public tenders",
  cert_transparency: "Certificate log", web_crawl: "Company websites",
  dataset: "Open data", dns: "DNS", manual: "Your list",
});

export const fieldNameWord = map({
  icp_score: "Company fit", professional_url: "Profile page", person_email: "Personal address",
  person_phone: "Direct phone", company_email: "Company mailbox", organization: "Company",
  domain: "Website", role_title: "Role", role_evidence: "Proof of role",
  freshness: "Judged recently", company_phone: "Company phone",
});

const regions = new Intl.DisplayNames(["en"], { type: "region" });
export function country(code: string | null | undefined): string {
  if (!code) return "";
  try {
    return regions.of(code.toUpperCase()) ?? code;
  } catch {
    return code;
  }
}

const CODES =
  "AE AF AL AM AO AR AT AU AZ BA BD BE BG BH BJ BN BO BR BT BW BY BZ CA CD CH CI CL CM CN CO CR CU CY CZ DE DK DO DZ EC EE EG ES ET FI FJ FR GA GB GE GH GR GT HK HN HR HU ID IE IL IN IQ IR IS IT JM JO JP KE KG KH KR KW KZ LA LB LK LT LU LV LY MA MC MD ME MG MK ML MM MN MT MU MV MX MY MZ NA NG NI NL NO NP NZ OM PA PE PG PH PK PL PR PS PT PY QA RO RS RU RW SA SE SG SI SK SN SV SY TH TN TR TT TW TZ UA UG US UY UZ VE VN YE ZA ZM ZW";
export const COUNTRIES = CODES.split(" ")
  .map((code) => ({ code, name: country(code) }))
  .sort((a, b) => a.name.localeCompare(b.name));

export const plural = (n: number, one: string, many = `${one}s`) =>
  `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
