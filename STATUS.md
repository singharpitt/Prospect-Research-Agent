# System Status — Prospect Research Agent

**Last updated:** 2026-08-31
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
docker compose up -d                                     # start everything
docker compose run --rm api python -m app.cli stats      # quick summary
docker compose run --rm api python -m app.cli contact-gaps   # why buyers are unreachable
docker compose run --rm api python -m app.cli backup --verify
```

**To see the data:** UI → *Prospects* (one row per person). Click any row for
the full chain: person → role → organization → contact → evidence →
confidence → source. Export via the CSV button or `/api/export/prospects.csv`.

---

## 2. The funnel — what the product actually produces

```
 23  organizations discovered
 36  domains verified
 17  organizations qualified
 32  buyers identified
──────────────────────────────
  5  ACCEPTED PROSPECTS
 27  missing contact
  0  insufficient evidence
```

**Read the ratio, not the headline.** Buyer discovery works — 32 real decision
makers found. **Contact acquisition is the bottleneck**, and section 3 now says
why for every one of the 27.

### The five that work, end to end

| Person | Organization | Contact | How it was obtained |
|---|---|---|---|
| Jason Fried | 37Signals | `jason@basecamp.com` | observed on a sibling domain |
| Jeremy Keith | Clearleft | `jeremy@adactio.com` | company page → personal site |
| Chris How | Clearleft | `chrishow101@gmail.com` | personal site |
| Louise Ash | Clearleft | `louise.ash@clearleft.com` | observed on site |
| Richard Rutter | Clearleft | booking link | `calendar.app.google/…` |

Not one was produced by guessing an address pattern.

---

## 3. Why the other 27 are unreachable — measured, not assumed

`contact-gaps` runs the diagnosis over every buyer without a usable contact.

| Gap | N | Share | Would more work help? |
|---|---|---|---|
| `no_public_contact` | 26 | 96% | **No.** Every free strategy ran and found nothing |
| `pattern_undetermined` | 1 | 4% | Yes — one more observed address at that domain |

**This is the finding, and it is uncomfortable.** These companies do not
publish personal contact details anywhere on their own sites — not on team,
about, author or contact pages. Crawling harder is not the answer.

**The claim was audited, not trusted.** 96% terminal is convenient enough to be
suspicious, so every stored page of every qualified organization was re-scanned
for anything address-shaped missing from the database. Nine candidates
surfaced; all nine were correctly excluded — a Mastodon handle, retina image
filenames (`construction-hero@2x.jpg`), documentation placeholders
(`jane.diaz@stripe.com`), and two role mailboxes. **No real personal address had
been dropped.** (D-034)

### The contact waterfall

Ordered by evidence strength, stopping as soon as it is confident enough.
Budget: 5 requests per person.

| Strategy | Requests | Max confidence |
|---|---|---|
| `stored_pages` — pages already fetched | 0 | 0.90 |
| `person_page` — the company's per-person page | ≤2 | 0.90 |
| `personal_site` — the site that page links to | ≤3 | 0.85 |
| `domain_pattern` — inference from ≥2 observed addresses | 0 | **0.50** |

The pattern strategy is capped low on purpose: an inferred address is an
inference, and is never labelled verified. **No SMTP probing is performed and
none is claimed.**

What actually works is the third row. A company's per-person page links the
person's own site, and people publish an address there because they want to be
reached: `clearleft.com/about/team/jeremy-keith` → `adactio.com` →
`jeremy@adactio.com`.

---

## 4. Source yield — the metric that decides where effort goes

| Source | Kind | Orgs | Qualified | Buyers | **Accepted** |
|---|---|---|---|---|---|
| `operator_list` | manual | 10 | 7 | 20 | **5** |
| `greenhouse` | ATS | 13 | 10 | 12 | **0** |

**The finding this table exists to show:** Greenhouse discovers companies and
finds buyers, then produces **zero** contacts and therefore zero prospects.
Famous ATS boards are large companies that do not publish employee contact
details. Every accepted prospect came from the smaller-company list.

The conclusion is about **sourcing**, not scoring: the discovery surface is
wrong for a product whose output is a reachable person.

---

## 5. Build

| | |
|---|---|
| Backend | 62 files · ~16,200 lines |
| Tests | 21 files · ~5,400 lines · **903 passing** |
| Frontend | 14 files · ~3,300 lines |
| Database | 23 tables |
| Evidence | 322 rows · 365 raw documents · 48 MB |
| Decisions documented | 34 (D-001…D-034) |
| Commits | 18 · **all unpushed** |

---

## 6. Gates

| Gate | State | Detail |
|---|---|---|
| Security | ✅ | 3 vulnerabilities found and fixed; 44 regression tests |
| Performance | ✅ | 200k prospects: list 132 ms, search 0.19 ms, 567 MiB idle |
| Backup — database | ✅ | restore **proven** into a scratch DB with row-count checks |
| Backup — evidence archive | ⚠️ | created and hashed, never restore-tested |
| Data-quality review | 🔶 | contact claim audited (§3); full review not run |
| Independent review | ⬜ | **not run — mandatory before V1** |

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

## 7. Recent defects worth naming

**The canonicaliser made whole sites unreachable.** (D-032) `canonical_url`
stripped trailing slashes, which deduplicates well. `scandit.com` answers
`/company` with a 308 back to `/company/`; we re-stripped the slash every hop,
the two never converged, and the fetch died on "exceeded 5 redirects" — looking
exactly like the site blocking us. The path belongs to the server, so the
canonicaliser stopped rewriting it. Re-running discovery recovered **37 pages
and 5 buyers** that had never been reachable at all.

**A `tel:` href crashed a function required to be total.** Concatenating
`tel:+18779762687` onto a base URL produced `https://thoughtbot.comtel:+1877…`,
whose authority does not parse, and `canonical_url` raised — killing the
person-page strategy for every Thoughtbot buyer with a bare `(failed)` in the
evidence. Both the parse and the caller are fixed, and the hostile-input corpus
now contains the shape.

**Off-site pages were stored under the organization.** `twitch.tv` pages
fetched while following a personal-site link were saved against Thoughtbot,
where buyer mining would have attributed Twitch staff to Thoughtbot. Stored
documents are now filtered to the organization's own registrable domains.

---

## 8. What is not done

| Gap | Why it matters |
|---|---|
| **SMB-focused discovery** | §4 shows the current surface produces buyers but no contacts. This is now the top lever, ahead of more crawling |
| **Headcount observed, not inferred** | The ICP's own criterion is still a proxy |
| Companies House officers | Free Tier-1 director data for UK companies |
| Evidence restore test | An untested backup is not a verified backup |
| Independent review | Mandatory before V1 can be declared. 903 passing tests are not a substitute |

**What changed in the ranking:** contact acquisition was the top gap. It has
been built, measured, and its remaining failures diagnosed to a terminal state
that more engineering cannot move (§3). The bottleneck has therefore shifted
upstream to **which companies we discover in the first place**.

---

## 9. Git

**18 commits, none pushed** to
`git@github.com:singharpitt/Prospect-Research-Agent.git`.

Held deliberately: the independent review has not run, and git history is not
evidence that an implementation is complete.

---

## Reading this file

Sections 1–5 are measured from the live database and container state each time
status is requested. Sections 6–9 are judgements kept alongside them.

If a number here disagrees with the running system, the system is right and
this file is stale — ask for a status refresh.
