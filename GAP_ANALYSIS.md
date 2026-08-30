# Corrective Gap Analysis — company-centric drift

**Date:** 2026-08-30 · **Trigger:** corrective directive
**Verdict: Production V1 is NOT complete.** The system discovers organizations
well and produces almost no usable prospects.

---

## The measurement that settles it

Run against 13 real companies:

| Stage | Count |
|---|---|
| Organizations discovered | 13 |
| Domains verified | 16 |
| Buyers identified | 14 |
| **Buyers with any contact data** | **0** |
| **Accepted prospects** | **0** |

The three stored email addresses are all company role mailboxes with no person
attached. The platform's final output unit does not exist in the database.

---

## Root cause

The pipeline was built as `source → organization → done`, with buyer discovery
bolted on afterwards as *enrichment*. Everything downstream inherited that
shape: the data model has no prospect, the API has no prospect endpoint, the
"Prospects" UI page lists organizations, source metrics count organizations,
and the export assembles a prospect ad hoc at serialisation time from a join
that usually produces nothing.

A second, compounding error: spec §25's **buyer-collection policy** — how many
buyers to collect per size band — was implemented as an **ICP rejection gate**
at 200 employees. That is a category mistake. It rejected 12 of 13 real
companies before buyer discovery could run, then buyer discovery ran anyway on
manual re-queue and marked rejected organizations `active` — leaving the
database internally inconsistent (Dropbox: `status = active`, `icp_reasons =
failed`).

---

## Gaps

Severity: **S1** blocks the product definition · **S2** materially degrades
yield · **S3** correctness or hygiene.

### G-1 · No prospect entity — S1
**Current.** `Organization`, `Person` and `Email` exist separately. A prospect
is assembled at CSV-export time.
**Expected.** A first-class `Prospect` with its own identity, acceptance state,
confidence, evidence and freshness.
**Fix.** New `prospects` table; a `prospect.evaluate` job that assembles and
scores one; acceptance rules as code.
**Test.** Accepted / rejected / insufficient-evidence / missing-contact /
low-confidence cases.

### G-2 · No acceptance model — S1
**Current.** Nothing decides whether a person + organization + contact is good
enough to ship.
**Expected.** Explicit, explainable criteria across organization, person, role,
contact and evidence, each contributing a reason.
**Fix.** `app/core/prospect.py` with an `AcceptanceResult` carrying per-criterion
reasons, mirroring how ICP scoring already explains itself.
**Test.** Each criterion independently blocks acceptance; every result carries
its reasons.

### G-3 · Size policy implemented as a rejection gate — S1
**Current.** `max_employee_count = 200` rejects outright; a proxy on open roles
rejects when headcount is unknown. 12 of 13 companies eliminated.
**Expected.** Size selects a *buyer strategy*, not a pass/fail. 201–1000 and
1000+ are in scope with narrower, ICP-relevant buyer targets.
**Fix.** Remove the hard ceiling from the default profile; keep size as a
scoring dimension and as the input to buyer policy. Retain the ability to set
an explicit ceiling for operators who genuinely want one.
**Test.** A 5,000-employee company qualifies and yields strategic buyers only.

### G-4 · Contact acquisition is one technique, not a waterfall — S1
**Current.** Observed `mailto:` addresses, then pattern inference, then DNS/MX.
**Expected.** Layered acquisition: structured markup, per-person pages, contact
pages, team-page context, org patterns, then inference — each contributing
evidence, with the strongest available technique winning.
**Fix.** Extend the extraction layer; add a per-person contact-page fetch for
high-value buyers; record acquisition method on every address.
**Test.** Observed beats inferred; each layer produces its own evidence row.

### G-5 · Email states do not carry acquisition provenance — S2
**Current.** `origin` is `observed` or `pattern_inferred`; status conflates
acquisition with validation.
**Expected.** Acquisition method and validation state as separate axes:
OBSERVED / INFERRED × VALIDATED / UNVERIFIED / REJECTED.
**Fix.** Add `acquisition_method` and keep `status` for deliverability only.
**Test.** An inferred address can never present as observed.

### G-6 · Buyer discovery does not rank by relevance — S2
**Current.** Ranked by seniority alone.
**Expected.** Role relevance × ICP fit × department relevance × seniority ×
evidence strength × contact availability. A relevant CEO beats five irrelevant
heads.
**Fix.** Relevance scoring in `select_buyers`, with ICP-driven target functions.
**Test.** A relevant Tier-3 outranks an irrelevant Tier-2.

### G-7 · Person-level evidence is thin — S2
**Current.** `person.title` evidence exists. Employment relationship and
contact attribution are not separately evidenced.
**Expected.** Distinct evidence for person identity, employment, role and
contact — enough to answer "why do we believe this person works here?"
**Fix.** Record `person.employment` and `person.contact` evidence explicitly.
**Test.** Every accepted prospect can produce all four chains.

### G-8 · UI is organization-centric — S1
**Current.** The Prospects page calls `/api/organizations`. There is no
prospect detail screen.
**Expected.** A prospect table (person-per-row) with the directive's columns
and filters, plus a detail screen showing person → role → organization →
contact → evidence → confidence → source history.
**Fix.** New `/api/prospects` endpoints; rewrite the page; add prospect detail.

### G-9 · Source metrics measure the wrong thing — S2
**Current.** `records_seen`, `organizations_created/qualified`, `buyers_found`.
**Expected.** The full funnel through to accepted prospects, and
source → accepted-prospect yield as the ranking metric.
**Fix.** Add `contacts_found`, `contacts_usable`, `prospects_accepted`; surface
yield on the Sources page.

### G-10 · State machine inconsistency — S3
**Current.** `buyer.discover` promotes to `ACTIVE` without checking the ICP
outcome, so rejected organizations became active.
**Fix.** Promotion requires a current passing ICP evaluation.
**Test.** A rejected organization cannot become active.

### G-11 · Headcount is inferred, never observed — S2
**Current.** Derived from open-role counts.
**Expected.** Extracted from the company's own pages where stated.
**Fix.** Headcount extraction in the contact/about pass.

---

## What is retained

The audit found no reason to discard the acquisition or evidence foundations.
Retained unchanged: the SSRF-guarded IP-pinned fetcher, per-host politeness and
host health, the Postgres job queue, the evidence store and trust-weighted
resolution, normalisation, entity resolution with vetoes and reversible merges,
domain inference and verification, the Greenhouse adapter, backup and verified
restore, and the schema-drift guard. 697 tests continue to apply.

The correction is additive at the top of the stack — a prospect layer the
pipeline was missing — plus the removal of a gate that should never have been
one.

---

## Status after the corrective pass

| Gap | State |
|---|---|
| G-1 prospect entity | ✅ `prospects` table, `prospect.evaluate` stage |
| G-2 acceptance model | ✅ explicit criteria, four outcomes, per-criterion reasons |
| G-3 size as a gate | ✅ removed; every band in scope, ceiling now opt-in |
| G-4 contact waterfall | ✅ structured → per-card → contact page → pattern → DNS |
| G-5 acquisition provenance | ✅ `acquisition_method` separate from `status` |
| G-6 buyer relevance | ✅ tier × function, penalty scaled to what the role owns |
| G-7 person evidence | ✅ `person.employment` distinct from `person.title` |
| G-8 prospect API and UI | ✅ `/api/prospects`, prospect table and detail screen |
| G-9 funnel metrics | ✅ `contacts_found`, `contacts_usable`, `prospects_accepted` |
| G-10 state machine | ✅ ACTIVE requires an accepted prospect |
| G-11 headcount observed | ⬜ still inferred — the largest remaining gap |

### The demonstration

```
operator domain list
  → 37Signals                    organization discovered
  → 37signals.com                domain verified over HTTP
  → ICP 23.25                    qualified, size band recorded not gated
  → Jason Fried                  buyer discovered, Tier 1
  → Co-founder & CEO             role classified, fit 90%
  → jason@basecamp.com           contact OBSERVED (not inferred), deliverable
  → 3 person + 1 org evidence    every claim traceable
  → ACCEPTED PROSPECT            confidence 57%
  → UI · API · CSV export
```

Funnel across 23 organizations: **1 accepted, 37 missing_contact**. That ratio
is the honest state of the product, and `missing_contact` is now a measurable
work queue rather than a silence.

---

## Order of work

1. G-3 remove the rejection gate — unblocks every other measurement
2. G-1 / G-2 prospect entity and acceptance model
3. G-4 / G-5 contact acquisition waterfall
4. G-6 / G-7 buyer relevance and person evidence
5. G-10 state machine, G-11 headcount
6. G-8 prospect API and UI
7. G-9 funnel metrics
8. Live end-to-end run proving accepted prospects exist
9. Independent (Opus) review → fix → retest
