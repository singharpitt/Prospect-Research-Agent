# System Status — Prospect Research Agent

**Last updated:** 2026-08-30
**Verdict: Production V1 is NOT complete.**

---

## What this is

A platform that produces **qualified human prospects**: a decision maker at a
qualified organization, with a way to reach them, and evidence behind every
part of that claim.

It discovers companies from free public sources, decides whether they fit a
configurable ICP, verifies their websites, finds the people inside them who can
authorise a purchase, acquires contact details, and records why it believes
each thing. A company on its own is an *input* — the output is a person.

Runs entirely on free/self-hosted components. No paid API, dataset, proxy or
subscription is a dependency.

---

## 1. Is it running?

| Service | Status | Where |
|---|---|---|
| Operator UI | Up · healthy | **http://localhost:5173** |
| API | Up · healthy | http://localhost:8000/docs |
| Worker | Up · healthy | — |
| PostgreSQL 17 | Up · healthy | localhost:5434 |

```bash
docker compose up -d                                   # start everything
docker compose run --rm api python -m app.cli stats    # quick summary
docker compose run --rm api python -m app.cli backup --verify
```

**To see the data:** UI → *Prospects* (one row per person). Click any row for
the full chain: person → role → organization → contact → evidence →
confidence → source. Export via the CSV button or
`/api/export/prospects.csv`.

---

## 2. The funnel — what the product actually produces

```
 23  organizations discovered
 26  domains verified
 19  organizations qualified
 38  buyers identified
  4  contacts found          (1 attached to a specific person)
──────────────────────────────
  1  ACCEPTED PROSPECT
 37  missing contact
  0  insufficient evidence
```

**Read the ratio, not the headline.** Buyer discovery works — 38 real
decision makers found. **Contact acquisition is the bottleneck**: 37 of them
have no way to reach them, so they are not prospects.

`missing_contact` is a measurable work queue, which is the point. Before the
prospect layer existed, those 38 people were invisible and the system reported
success on companies alone.

### The one that works, end to end

```
operator domain list
  → 37Signals                     organization discovered
  → 37signals.com                 domain verified over HTTP
  → ICP qualified                 size recorded as a band, not used as a gate
  → Jason Fried                   buyer discovered
  → Co-founder & CEO              Tier 1, 90% ICP fit
  → jason@basecamp.com            OBSERVED (not inferred), deliverable
  → 4 evidence rows               every claim traceable to a URL
  → ACCEPTED PROSPECT             57% confidence
  → UI · API · CSV export
```

---

## 3. Source yield — the metric that decides where budget goes

Attributed to the source that **discovered** each organization, computed live.

| Source | Kind | Orgs | Qualified | Buyers | Contacts | **Accepted** |
|---|---|---|---|---|---|---|
| `greenhouse` | ATS | 13 | 10 | 14 | **0** | **0** |
| `operator_list` | manual | 10 | 9 | 24 | 1 | **1** |
| `company_site` | enrichment | — | — | — | — | — |

**The finding this table exists to show:** Greenhouse discovers companies and
finds buyers, then produces **zero** contacts and therefore zero prospects.
Famous ATS boards are large companies that do not publish employee contact
details. The operator list — smaller companies — is the only source that has
produced a prospect.

`company_site` shows nothing because it is an enrichment source: it crawls
organizations others discovered rather than discovering any itself.

---

## 4. Build

| | |
|---|---|
| Backend | 59 files · ~14,400 lines |
| Tests | 19 files · ~4,800 lines · **784 passing** |
| Frontend | 14 files · ~3,300 lines |
| Database | 23 tables |
| Evidence | 299 rows · 202 raw documents · 180 MB |
| Decisions documented | 25 (D-001…D-025) |
| Commits | 14 · **13 unpushed** |

---

## 5. Gates

| Gate | State | Detail |
|---|---|---|
| Security | ✅ | 3 vulnerabilities found and fixed; 44 regression tests |
| Performance | ✅ | 200k prospects: list 132 ms, search 0.19 ms, 567 MiB idle |
| Backup — database | ✅ | restore **proven** into a scratch DB with row-count checks |
| Backup — evidence archive | ⚠️ | created and hashed, never restore-tested |
| Data-quality review | ⬜ | not run |
| Independent review | ⬜ | not run |

### Security findings, fixed

1. **Stored `javascript:` URL reaching the operator's browser.** LinkedIn URLs
   were accepted on a substring test. The severity came from an interaction
   with our own design: the UI proxy attaches the operator token to every
   request, so any script on that origin is authenticated without ever seeing
   the token.
2. **CSV formula injection.** A job title of `=WEBSERVICE(…)` executed in the
   operator's spreadsheet — outside anything server-side hardening could reach.
3. **Authentication failed open.** An empty `API_TOKEN` served everything,
   because `development` is the default environment.

---

## 6. What is not done

| Gap | Why it matters |
|---|---|
| **Contact acquisition** | 37 buyers unreachable — the primary blocker |
| **Headcount observed, not inferred** | The ICP's own criterion is still a proxy |
| SMB-focused discovery | ATS boards yield buyers but no contacts |
| Companies House officers | Free Tier-1 director data for UK companies |
| Evidence restore test | An untested backup is not a verified backup |
| Data-quality + independent review | Mandatory before V1 can be declared |

**Currently being worked on:** contact acquisition — the 37 `missing_contact`
records are the number holding the product back.

---

## 7. Git

**13 commits unpushed.** Nothing has been pushed to
`git@github.com:singharpitt/Prospect-Research-Agent.git`.

Held deliberately: the corrective audit is not finished, and git history is not
evidence that an implementation is complete.

---

## Reading this file

Sections 1–4 are measured from the live database and container state each time
status is requested. Sections 5–7 are judgements kept alongside them.

If a number here disagrees with the running system, the system is right and
this file is stale — ask for a status refresh.
