# System Status — Prospect Research Agent

> Regenerated from the live system each time status is asked for.
> Numbers here are measured, not estimated.

**Last updated:** 2026-08-30 · **Verdict: Production V1 is NOT complete**

---

## 1. Is it running?

| Service | Status | Where |
|---|---|---|
| Operator UI | Up · healthy | **http://localhost:5173** |
| API | Up · healthy | http://localhost:8000/docs |
| Worker | Up · healthy | — |
| PostgreSQL 17 | Up · healthy | localhost:5434 |

```bash
docker compose up -d                                  # start everything
docker compose run --rm api python -m app.cli stats   # quick summary
```

---

## 2. The funnel — what the product actually produces

The product's output unit is a **prospect**: a decision maker at a qualified
organization, reachable, with evidence behind every part of that claim. An
organization on its own is an input.

```
 23  organizations discovered
 26  domains verified
 19  organizations qualified
 38  buyers identified
  4  contacts found          (only 1 attached to a person)
──────────────────────────────
  1  ACCEPTED PROSPECT
 37  missing contact
  0  insufficient evidence
```

**Read this ratio, not the headline.** Buyer discovery works — 38 real people
found. Contact acquisition is the bottleneck: 37 of them have no way to reach
them. `missing_contact` is a measurable work queue, which is the point; before
the prospect layer existed those 38 people were invisible.

### The one that works, end to end

```
operator domain list
  → 37Signals                     organization discovered
  → 37signals.com                 domain verified over HTTP
  → ICP qualified                 size recorded as a band, not gated
  → Jason Fried                   buyer discovered
  → Co-founder & CEO              Tier 1, 90% ICP fit
  → jason@basecamp.com            OBSERVED (not inferred), deliverable
  → 4 evidence rows               every claim traceable to a URL
  → ACCEPTED PROSPECT             57% confidence
  → UI · API · CSV export
```

---

## 3. Source yield — the metric that decides where budget goes

| Source | Kind | Orgs | Buyers | Contacts | Accepted |
|---|---|---|---|---|---|
| `operator_list` | manual | 10 | — | — | **2** |
| `greenhouse` | ATS | 13 | — | — | 0 |
| `company_site` | web crawl | — | 35 | 12 | — |

**Finding:** famous ATS boards produced zero prospects. Small companies from an
operator list produced them. Discovering companies and producing prospects are
different problems, and only this table can tell them apart.

---

## 4. Build

| | |
|---|---|
| Backend | 59 files · 14,377 lines |
| Tests | 19 files · 4,788 lines · **784 passing** |
| Frontend | 14 files · 3,258 lines |
| Database | 23 tables |
| Evidence | 299 rows · 202 raw documents · 180 MB |
| Decisions documented | 25 (D-001…D-025) |
| Commits | 13 · **12 unpushed** |
| Working tree | clean |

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
   were accepted on a substring test. Severity came from an interaction with
   our own design: the UI proxy attaches the operator token to every request,
   so any script on that origin is authenticated without seeing the token.
2. **CSV formula injection.** A job title of `=WEBSERVICE(…)` executed in the
   operator's spreadsheet, outside anything server-side could reach.
3. **Authentication failed open.** An empty `API_TOKEN` served everything,
   because `development` is the default environment.

---

## 6. What is not done

| Gap | Why it matters |
|---|---|
| **Contact acquisition** | 37 buyers unreachable — the primary blocker |
| **Headcount observed, not inferred** | The ICP's own criterion is still a proxy |
| SMB-focused discovery | ATS boards are the wrong surface for this ICP |
| Companies House officers | Free Tier-1 director data for UK companies |
| Evidence restore test | An untested backup is not a verified backup |
| Data-quality + independent review | Mandatory before V1 can be declared |

---

## 7. Git

**12 commits unpushed.** Nothing has been pushed to
`git@github.com:singharpitt/Prospect-Research-Agent.git`.

Held deliberately: the corrective audit is not finished, and git history is not
evidence of completeness.

---

## Reading this file

Sections 1–4 are measured from the live database and container state.
Sections 5–7 are judgements, updated alongside them. If a number here
disagrees with the system, the system is right — ask for a status refresh.
