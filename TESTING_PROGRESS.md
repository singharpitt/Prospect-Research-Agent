# Testing Progress

Testing is continuous, not a final phase (spec §31). Every row needs an
observed **actual** result — "should work" is not a result.

`✅ pass` · `❌ fail` · `⬜ not run`

---

## Software tests

| # | Scenario | Expected | Actual | Result |
|---|---|---|---|---|
| S-1 | Backend image builds, all deps import | clean import | verified in container | ✅ |
| S-2 | `alembic upgrade head` on an empty DB | full schema | 22 relations | ✅ |
| S-3 | `gen_random_uuid()` without pgcrypto | returns a UUID | returns one | ✅ |
| S-4 | Models and migrations agree | `alembic check` clean | no operations detected | ✅ |
| S-5 | Normalisation is idempotent and total | `f(f(x))==f(x)`, never raises | 304 tests | ✅ |
| S-6 | Queue claim is exclusive under concurrency | no job claimed twice | disjoint claims | ✅ |
| S-7 | Frontend typechecks | `tsc --noEmit` clean | clean | ✅ |

## System tests

| # | Scenario | Expected | Actual | Result |
|---|---|---|---|---|
| Y-1 | Worker killed mid-job | lease expires, job reclaimed | reaper reclaims | ✅ |
| Y-2 | Duplicate enqueue while outstanding | no-op via `dedup_key` | second returns None | ✅ |
| Y-3 | Handler replayed after success | no duplicate rows or evidence | idempotent | ✅ |
| Y-4 | Unknown job type (stale worker) | retried, not killed | retries with backoff | ✅ |
| Y-5 | Worker process crash-looping | container reports unhealthy | liveness file drives healthcheck | ✅ |
| Y-6 | DB restart under load | pool recovers | `pool_pre_ping` | ⬜ |

## Data-quality tests

| # | Scenario | Expected | Actual | Result |
|---|---|---|---|---|
| Q-1 | Two spellings of one company | merged, decision logged | merged with score | ✅ |
| Q-2 | Parent and subsidiary, similar names | **kept separate** | vetoed as corporate relatives | ✅ |
| Q-3 | Same registration number on two orgs | rejected | unique constraint blocks it | ✅ |
| Q-4 | Conflicting values from two sources | both retained, state conflicted | both marked conflicted | ✅ |
| Q-5 | Source re-run | no duplicate evidence | `observation_count` increments | ✅ |
| Q-6 | Non-buyer title ("Software Engineer") | no person row | filtered | ✅ |
| Q-7 | "Executive Assistant to the CEO" | not a buyer | disqualified | ✅ |
| Q-8 | "Former President and CFO of Nielsen" | not a buyer | disqualified on full title | ✅ |
| Q-9 | "Senior Product Owner" | not a business owner | non-buyer | ✅ |
| Q-10 | "VP Engineering, CIO and Co-founder" | Tier 1 | most senior segment wins | ✅ |
| Q-11 | Vendor domain linked from every posting | not the company's domain | name corroboration rejects it | ✅ |
| Q-12 | Company registration number in a footer | not a phone number | context guard rejects it | ✅ |
| Q-13 | Catch-all mail domain | `accept_all`, never `deliverable` | distinct status | ✅ |
| Q-14 | Trigram indexes present | all three exist | verified | ✅ |
| Q-15 | Timestamp defaults are `now()` | expression, not a literal | verified on 6 columns | ✅ |

## Security tests

| # | Scenario | Expected | Actual | Result |
|---|---|---|---|---|
| X-1 | Fetch `http://169.254.169.254/` | blocked | SSRF guard blocks | ✅ |
| X-2 | Public URL redirecting to `127.0.0.1` | blocked at the hop | blocked | ✅ |
| X-3 | Hostname resolving to a private address | blocked | blocked | ✅ |
| X-4 | IPv4-mapped IPv6 loopback | blocked | blocked | ✅ |
| X-5 | Non-web port (Redis, SSH) | rejected | rejected | ✅ |
| X-6 | Export endpoint without a token | 401 | 401 | ✅ |
| X-7 | Invalid bearer token | 401 | 401 | ✅ |
| X-8 | `.env` staged for commit | ignored | `git check-ignore` confirms | ✅ |
| X-9 | 100 MB response body | truncated at the cap | truncated | ✅ |
| X-10 | Full dependency and injection audit | no findings | | ⬜ |

## Reliability tests

| # | Scenario | Expected | Actual | Result |
|---|---|---|---|---|
| R-1 | Backup integrity after corruption | detected | checksum mismatch reported | ✅ |
| R-2 | Backup restores into a scratch DB | row counts match live | verified | ✅ |
| R-3 | Truncated dump | rejected | row-count check catches it | ✅ |
| R-4 | Scratch DB cleaned up after failure | dropped | dropped | ✅ |
| R-5 | Pruning never removes recent backups | kept | kept | ✅ |

## Performance / resource tests

Measured 2026-08-30 against a synthetic dataset of **200,038 prospects /
40,023 organizations / 200,038 people** (277 MB), on the 24 GB dev machine.

| # | Scenario | Expected | Actual | Result |
|---|---|---|---|---|
| P-1 | Whole stack idle | well under the 24 GB ceiling | 567 MiB across four containers | ✅ |
| P-2 | Prospect list, 200k rows | < 300 ms | 132 ms | ✅ |
| P-3 | Filtered + sorted list (status, country, tier, confidence) | < 300 ms | 134 ms | ✅ |
| P-4 | Deep pagination (offset 150,000) | < 500 ms | 278 ms | ✅ |
| P-5 | Dashboard `/api/stats` | < 300 ms | 127 ms | ✅ |
| P-6 | Organization list, 40k rows | < 300 ms | 267 ms | ✅ |
| P-7 | Free-text search, selective term | index-backed, not a scan | BitmapOr over four trigram indexes, **0.19 ms** | ✅ |
| P-8 | Peak RAM under 200k rows | each container inside its limit | db 463 MiB / 2 GB; api 111 MiB / 1.5 GB; worker 91 MiB / 2 GB | ✅ |
| P-9 | Sustained crawl for 30 min | worker RSS stays inside its limit | | ⬜ |

**Note on P-7.** An initial measurement showed 836 ms and looked like a missing
index. It was a benchmark artefact: every synthetic row carried near-identical
text, so any search term matched a large fraction of the table and the planner
correctly preferred a sequential scan. `EXPLAIN ANALYZE` on a selective term
confirms the trigram indexes are used. The indexes were added regardless — the
original query had no index support at all, and real data is selective.

## Live-network tests

| # | Scenario | Result |
|---|---|---|
| L-1 | IP-pinned HTTPS passes TLS verification | ✅ |
| L-2 | Politeness delay actually applied | ✅ |
| L-3 | Greenhouse adapter against the live API | ✅ |
| L-4 | Full pipeline over 13 real companies | ✅ (11 domains resolved, 14 buyers) |

## Opus review gates

| Milestone | Reviewed | Defects | Fixed | Re-reviewed |
|---|---|---|---|---|
| M0 Foundation | ⬜ | — | — | ⬜ |
| M1 Discovery | ⬜ | — | — | ⬜ |
| M2 Buyers | ⬜ | — | — | ⬜ |
| M3 Operations | ⬜ | — | — | ⬜ |

## 2026-09-03 — prospect completeness

**1016 passing, 0 failing.** New coverage:

| Area | File | What it protects |
|---|---|---|
| Country inference | `tests/unit/test_country_inference.py` | E.164, ccTLD and address signals; the phone signal is measured wrong 3-in-9 and must never set the field alone |
| Organization enrichment | `tests/unit/test_org_enrichment.py` | City from stripped addresses; country-aware postcode length; a press headline is not a place; a description is never an industry |
| Person surfaces | `tests/dataquality/test_surfaces.py` | A surname is not a search term; person-page vs proximity; every surface states why; prose is not an address |
| Field coverage | `tests/integration/test_coverage.py` | Completeness, contactability and confidence stay separate; a role mailbox on a person row is still not a person email |
| Contact queue | `tests/integration/test_contact_queue.py` | The work queue, and that a company mailbox never appears as the person's |
| Acceptance | `tests/dataquality/test_prospect_acceptance.py` | `company_contact_only` vs `missing_contact`, and that neither is ever `accepted` |

**Regressions caught by the database rather than by tests:** the prospect
reachability CHECK constraint rejected an accepted prospect whose email foreign
key was null, which is the invariant working — a denormalised string copy is not
a contact.

## 2026-09-04 — reliability round

**1103 passing, 0 failing.** 22 live invariants, no violations.

| Area | File | What it protects |
|---|---|---|
| Domain fallback | `tests/integration/test_domain_fallback.py` | A 404 at the apex reaches the www probe; established is not the same as reachable |
| Transient failures | `tests/integration/test_http_fetcher.py` | success → 503 → 503 → success; every 5xx counts as a failure; a 200 still clears state |
| Live invariants | `tests/integration/test_validate.py` | Each of the 22 checks is proved by constructing the state it exists to catch |
| API contract | `tests/integration/test_api_contract.py` | Every UI endpoint's status, content type and schema; 404 is JSON not HTML; empty is distinguishable from broken |
| Frontend agreement | `tests/integration/test_api_contract.py` | Every path the frontend fetches is a route the API publishes, and lies under the proxied prefix |
| Export | `tests/integration/test_export.py` | Chunked streaming holds no session across the response |

**The scanner guard.** `test_the_scanner_actually_finds_something` exists
because the two tests above it would both pass if the pattern stopped matching.

## Live-data findings (2026-09-05/06)

Every row here was found in **live data or independent review, not by a test** —
which is the argument for both, stated as evidence.

| # | Finding | Found by | Result |
|---|---|---|---|
| L-1 | Thoughtbot's description was Twitch's; Clearleft's was Adactio's | live query | ✅ fixed, D-050 |
| L-2 | Email extraction welded adjacent text into fabricated addresses | live benchmark | ✅ fixed, D-051 |
| L-3 | A client project's `knockknock@` became a Managing Director's email | live pilot | ✅ fixed, D-053 |
| L-4 | The personal-site name match had **never fired** (case mismatch) | found while fixing L-3 | ✅ fixed |
| L-5 | Adapter flushed instead of committed; one bad member would lose the run | Opus review | ✅ fixed, D-055 |
| L-6 | Invariant reported real short/punctuated names as defects | Opus review | ✅ fixed, D-056 |
| L-7 | `Founder` in a list whose docstring forbids attested surnames | Opus review | ✅ fixed, D-057 |
| L-8 | 3 Airbnb buyers `company_only` with no company contact | live query | ✅ fixed, D-061 |
| L-9 | `VAT ID No` and `Campina Ingredients` stored as buyers | live query | ✅ fixed, D-063 |
| L-10 | 7 German page-furniture strings stored as buyers | BVDW pilot | ✅ fixed, D-075 |
| L-11 | 3 people attributed to the wrong employer ("CEO of Aligent") | BVDW pilot | ✅ fixed, D-074 |
| L-12 | Own-owner exemption let testimonials through on any non-comma separator | Opus review | ✅ fixed, D-068 |
| L-13 | Field-label rule dropped every person on a `Name: Title` card | Opus review | ✅ fixed, D-069 |
| L-14 | `numberOfEmployees` accepted a declared customer count | Opus review | ✅ fixed, D-070 |
| L-15 | JSON-LD regex quadratic — 47s on one page | Opus review | ✅ fixed, D-071 |
| L-16 | **The lease reaper crash-looped for an hour and freed nothing** | live worker log | ✅ fixed, D-073 |
| L-17 | The imprint officer path had no name validation at all | zero-request re-run | ✅ fixed, D-076 |
| L-18 | "Partner" alone rejected — a real buyer's title | live table check | ✅ fixed, D-077 |
| L-19 | `buyer.discover` fetches by design; re-queuing it broke the zero-request rule | live monitor | ✅ caught, 3 URLs removed |
| L-20 | **4 false attributions remain in the BVDW cohort** | re-measurement | ⬜ open — needs person-level corroboration |

L-10 and L-11 are why the BVDW pilot fails its kill criteria. Both are recorded
with a measured scope and a narrow fix; neither is fixed yet, because the pilot
had to be measured as it ran rather than repaired mid-flight.

## Live invariants

**27 checks, no violations.** Each new one was mutation-tested: reintroducing
the defect makes it fire, and removing the guard fails a test.

| Invariant | Fires on |
|---|---|
| `company_metadata_comes_from_a_company_page` | a description from someone else's site |
| `provenance_does_not_overclaim_ownership` | provenance asserting an unverifiable claim |
| `person_email_is_not_a_foreign_role_mailbox` | a stranger's mailbox attached to a person |
| `a_person_is_not_a_job_title` | a job title stored as a person |
| `contactability_recomputes_to_its_stored_value` | a derived label outliving its inputs |

## Full suite, 2026-09-06

**1,384 passed, 0 failed, 9 deselected (network-marked), 5m05s.**

The D-054 deadlock is closed. The cause was a lock upgrade inside one
transaction: `_truncate_all` read `pg_tables` (AccessShareLock) and then
TRUNCATEd the same tables (AccessExclusiveLock), which deadlocks against any
session holding the reverse pair. Eleven integration tests failed that way in
the previous run while every file passed alone — and they read exactly like
logic regressions. The catalogue is now read in its own transaction and cached,
and a deadlocked TRUNCATE retries before failing.

A second failure mode, same root: an earlier run printed every test as a pass,
reached 100%, and still exited 1 with no summary line. The container was not
OOM-killed; the pytest process was, during teardown. **The missing summary is
the tell** — a real failure prints `N failed`, a killed run simply stops.
Reading the exit code alone reports a passing suite as broken; reading the dots
alone reports a killed suite as clean.

## Mutation tests, 2026-09-06

Every guard added this round was removed and the suite re-run, then restored.

| Guard bypassed | Tests that fail |
|---|---|
| `reads_as_prose` | 4 |
| prepositional employer detection (`_EMPLOYER_AFTER_OF_RE`) | 4 |
| officer name-must-appear-in-context | verified by direct assertion |
| `contactability` excluding postal address | 3 |
| `a_title_is_not_prose` invariant | 1 |

A guard whose removal breaks nothing is not a guard, and this is how each was
checked rather than assumed.

## Live-table check before trusting a rule

New this round, and it caught a real regression immediately: every stored person
and title is run through the new rules before the rules are trusted.

```
live rows now rejected: 1
   ('TITLE', 'Imogen Woodham', 'Partner')
```

"Partner" is her actual job. Final state after the fix: **zero stored rows
rejected**. This takes seconds and is worth making routine — the rules this
round touched names in four separate code paths.

## Full suite after the BVDW re-measurement, 2026-09-06

**1,462 passed, 0 failed, 9 deselected.** 28 live invariants clean.

### Defects found in this round's own fixes

Six, none by the tests written alongside them.

| Found by | Defect |
|---|---|
| Opus review | the `of` guard inverted — 312 of 320 real titles misread as employers |
| Opus review | nobiliary particles rejected — van der Berg, von Habsburg, von Klitzing |
| Opus review | imprint context looked only forward — name-before-label officers lost |
| Opus review | call-to-action matched given names — "Contact Nkemdirim", "Book Chen" |
| Opus review | partner practice areas rejected — "Tax Partner", "Audit Partner" |
| running the code | German role phrases as people **with inferred emails** |
| running the code | fixing that rejected "Geschäftsführer", a real title |
| live invariant | a `pattern_inferred` address reached an accepted prospect |

Every fix passed its own tests **and** a check against all 165 stored people
before the review found it broken. The lesson is stated in D-078: the live
corpus is the set the fixes were fitted to, so checking stored rows proves no
regression on data already collected — not on data not yet seen.

## SMB selection phase, 2026-09-06

| # | Finding | Found by | Result |
|---|---|---|---|
| L-21 | `Externe Links` sat in a `<header>`; `Registered Office` was a registry label | DOM inspection | ✅ fixed, D-082 |
| L-22 | Stripping the label class wholesale deleted Framen's real officer | re-running six live imprints | ✅ narrowed to registry-field labels |
| L-23 | Multi-word employer tails uncatchable — the head noun separates them | measurement | ✅ fixed, D-083 |
| L-24 | The priority score is partly a proxy for crawl depth | backtest | ⬜ recorded; the pilot tests it |
| L-25 | 5 false attributions remain on non-imprint pages | zero-request re-run | ⬜ open |

**Verified before trusting each rule:** every stored person and title re-checked
against the new rules — zero rejected. Every real officer preserved across six
live German imprints, including two multi-person boards.

| L-26 | Cost measured per distinct URL, not per fetch — every request figure inflated 4.08× | independent Opus review | ✅ corrected, D-086 |
| L-27 | Block rate read from a table holding only successful fetches | independent Opus review | ✅ corrected, D-087 |
| L-28 | "0 pending jobs" mistaken for scheduler health when it also signals starvation | independent Opus review | ✅ corrected, D-088 |
| L-29 | Root cause generalised from n=1 company | independent Opus review | ✅ corrected, D-089 |
| L-30 | 42.8× request amplification dismissed without evidence | independent Opus review | ⬜ open, D-090 |

**Acquisition rate audit verification.** 1,499 tests passing (exit 0); 28 live
invariants clean; database byte-identical before and after the audit (143 orgs /
1,698 documents / 176 people / 10 accepted) — the audit was read-only by
construction.

**The recurring lesson, now at the level of measurement rather than extraction:**
the earlier rounds established that a fix passing its own tests and a live-table
check can still be wrong. This round shows the same is true of an *analysis*. Every
individual number in the audit's first draft was a real query result; the composite
was still misleading, because the denominators had been chosen from tables that
record only successes. **A measurement that counts only what worked is not a
measurement of cost.**

| L-31 | The amplification guard could not detect amplification — it divided rows in a deduplicating table | independent Opus review | ✅ fixed, D-094 |
| L-32 | A switchboard reached a person's phone column via structured data | live invariant suite | ✅ fixed, D-095 |
| L-33 | Cache missed the redirect case it was written to fix | independent Opus review | ✅ fixed |
| L-34 | Truncated documents served to callers that requested more bytes | independent Opus review | ✅ fixed |
| L-35 | Cursor advanced past candidates that failed to ingest, losing them | independent Opus review | ✅ fixed |
| L-36 | Cursor drifts if directory membership changes (positional, not content-based) | independent Opus review | ⬜ open |
| L-37 | A >2h `source.discover` can be double-enqueued — dedup covers `pending` only | independent Opus review | ⬜ open |

**Execution phase verification.** 1,540 tests passing, exit 0 (was 1,499). 28
live invariants: 0 critical, 0 high, 1 medium (a genuine dual-role Diageo title,
correctly flagged rather than falsely claimed). Zero new host bans across three
ramps and 2,820 requests.

**Negative tests confirmed meaningful.** Each new protection was verified to fail
when removed: disabling the cache fails `test_second_fetch_of_same_url_makes_no_request`
and `test_cache_hit_is_counted`; removing the switchboard clear fails
`test_the_company_number_is_rejected_for_a_person`.

**The lesson, one layer up from D-081.** That decision said "a scoring discount is
not a rule." This round says **a metric that cannot fail is not a guard.** The
amplification check passed every test I wrote for its arithmetic while being
structurally incapable of measuring the thing it was named after — and the test
that would have caught it, which I had already written, was never run before I
moved on. Writing the right expectation down is not the same as checking it.

| L-36 | Cursor drift on directory membership change | reproduction test, then end-to-end adapter test | ✅ fixed, D-096 |
| L-37 | A >2h `source.discover` could be double-enqueued | reproduction test | ✅ fixed, D-097 |
| L-38 | `enqueue` returns the existing row on conflict, so the sweep counted dedups as new work | the L-37 reproduction test | ✅ fixed, D-097 |

**Checkpoint verification.** 1,550 tests passing (was 1,540); 28 invariants with
0 critical and 0 high; no schema drift; backup restore-verified at 392
organizations and 361 people; API latency 10–130 ms.

**Both hardening fixes were proven by removal.** Reverting the content cursor
fails `test_no_member_is_skipped_when_the_directory_changes`; reverting the
outstanding-job check fails both `test_a_running_discover_blocks_a_second_sweep`
and `test_a_pending_discover_still_blocks_a_second_sweep`.

**L-38 was not in the review's report.** It surfaced only because the L-37
reproduction test asserted on the *count* of enqueued jobs rather than on the
absence of a duplicate — the sweep had been reporting work it never created.
Writing the test to measure the outcome rather than the symptom is what found it.

| L-39 | A directory can look server-rendered to an AI fetch tool and be JS-only to plain HTTP (GWA) | source verification with the crawler's own user agent | ✅ recorded, D-100 |

**Source expansion verification.** 1,557 tests passing (was 1,550). The
selector-driven parser ships with 7 tests, 4 of them negative attribution:
footer sponsors, the platform vendor, the association's own header link, and a
member block with no name must all fail to become organizations.

**Two tests guard the refactor itself:** one parses the DBA fixture with no
selectors and asserts the existing result, and one asserts the new selector set
does *not* match DBA markup — so the configuration is demonstrably what selects,
rather than the old hardcoded path still doing the work.
