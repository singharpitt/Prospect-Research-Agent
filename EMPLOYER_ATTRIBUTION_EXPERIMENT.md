# Employer Attribution Experiment — speaker pages

**Date:** 2026-09-05 · **Status:** complete, measured
**Isolation:** `app/experiments/employer_attribution.py` is imported by nothing
in the production funnel, reachable by no job type, and persists nothing. No
acceptance threshold, migration, crawler or contact rule was touched.

---

## The question

Given a person-centric public page, can we establish **who someone works for**
well enough to create a prospect? Conference speaker pages were chosen because
the bio convention "Name, Role at Company" is exactly the shape needed.

---

## The evidence policy

### Strong — sufficient alone
Role and employer joined by **"at"**, inside a sentence that **names the
person**. One grammatical relationship, stated by the page.

### Medium — sufficient with corroboration
Person and company named separately, the company independently resolvable to a
domain, role compatible. *Not exercised: no page in the benchmark produced one.*

### Weak — never sufficient
A company mentioned elsewhere on the page · a name and a company in unrelated
sections · event context · a sponsor · a former employer. **Weak is a refusal,
not a fallback** — `Attribution.usable` is False and callers cannot use it.

**Vetoes.** A sentence marked *previously / formerly / used to / ex- / before
joining* attributes nothing, even when its grammar is otherwise perfect.

---

## Benchmark — four live speaker pages, 4 requests

| Page | Person candidates | Employer attributed |
|---|---|---|
| beyondtellerrand.com | 18 | **0** |
| smashingconf.com | 22 | **3** |
| 2024.stateofthebrowser.com | 12 | **0** |
| ffconf.org | 23 | **0** |
| **total** | **75** | **3 (4%)** |

| Metric | Result |
|---|---:|
| person candidates | 75 |
| buyer-role candidates | 2 |
| employers extracted | 3 |
| employers resolved to a domain | 0 |
| organizations matched | 0 |
| ICP-qualified | 0 |
| contact surfaces | 0 |
| person contacts | **0** |
| **accepted prospects** | **0** |
| false employer matches | **0** |
| ambiguous matches | 0 |
| requests | **13** (4 listing + 9 second hop) |

The three attributions were correct: *Sophie Koonin — Monzo Bank*, *Chris Kolb —
Wahnsinn Design*, *Emma Craig — Miro*.

### Second hop

For each attributed person, the employer domain was guessed and probed:

| Person | Employer | Domain | Names the person? | Personal contact |
|---|---|---|---|---|
| Sophie Koonin | Monzo Bank | monzo.com | **no** | none |
| Chris Kolb | Wahnsinn Design | wahnsinn.com | 403, then cooldown | none |
| Emma Craig | Miro | miro.com | **no** | none |

**Nine requests, zero contacts.** Two of three employers' own sites do not name
the person at all, so even the corroboration step — the gate this design was
built around — fails.

---

## What the number 4% actually says

Three of four pages state **no** employer for **any** speaker. Modern
conference sites list a name, a photo and a talk title; the employer appears in
prose only when the speaker's own bio happens to include it, and most do not.
SmashingConf was the exception, and even there only 3 of 22.

This is the same finding as the personal-site probe, one hop further out: pages
*about* a person are written for readers who already know who they are.

---

## Defects found and fixed during the build

Three, all of which would have produced false attributions:

1. **`"Monzo Bank in the"`** — the employer capture ran on into the sentence.
2. **`"Acme Corp and an"`** — two employers welded into one string when a bio
   listed an advisory role after a job.
3. **A compound role was missed** — "co-founder and chief design officer at X"
   did not match, losing a correct attribution.

18 tests, mostly negative fixtures: former employer, conference-as-employer,
sponsor-as-employer, a claim about a different person, a job title as a person,
an advisor at several organizations, a company merely mentioned.

---

## Company-first control

Same metric, from the live pipeline:

| | Company-first | Speaker pages |
|---|---|---|
| accepted prospects | **6** | **0** |
| requests | ~146 | 13 |
| **accepted / request** | **0.041** | **0.000** |
| employer-attributed people / request | 80 / 146 = **0.55** | 3 / 13 = **0.23** |
| false employer associations | 0 | 0 |

Company-first wins on every measure, including the one this experiment was
supposed to be good at: employer attribution per request. A company page
attributes **every** person it lists, because that is what the page is for.

---

## RESULT

**FAIL.**

## EMPLOYER ATTRIBUTION RATE

**3 / 75 = 4%** of person candidates. **1 of 4 pages** produced any attribution.

## TRUE ACCEPTED PROSPECT RATE

**0 / 75.**

## ACCEPTED PROSPECTS / REQUEST

**0.000**, against a company-first control of **0.041**.

## COMPANY-FIRST CONTROL

6 accepted prospects over ~146 requests, and 0.55 employer-attributed people per
request against speaker pages' 0.23.

## FALSE ATTRIBUTIONS

**Zero** — three attributions, all correct. The evidence policy held. Three
would-be false attributions were caught during development and are pinned by
tests.

## MAIN FAILURE MODES

1. **Most speaker pages state no employer at all** — 3 of 4 pages, 0 of 53
   people on them. This is the finding; everything else is downstream of it.
2. **The employer's own site does not name the speaker.** Monzo and Miro do not
   list Sophie Koonin or Emma Craig, so corroboration fails and no organization
   can be created on evidence we would accept.
3. **Employer strings need aggressive trimming**, and every trimming bug is a
   false attribution waiting to happen.
4. Large employers (Monzo, Miro) fail the same way the existing cohort's large
   companies do — the constraint follows the company size, not the source.

## RECOMMENDATION

**C — Reject speaker pages** as a discovery source.

Not because attribution is unsafe: the policy worked, produced three correct
attributions and zero false ones. Because the supply is not there. Four percent
of people carry an employer, and the two whose employers were large enough to
verify are not named on their own employers' sites, so they cannot become
prospects on evidence this system accepts. Thirteen requests, zero prospects,
against a control that returns one accepted prospect per twenty-four requests.

**Keep the attribution module.** It is 200 lines, tested against ten real
failure modes, and it is the correct implementation of a policy this project
will need the moment a source *does* state employers — a register, a directory,
an association roll. What failed is the source class, not the capability.

**Do not adopt B (secondary enrichment).** A speaker page that names an employer
for 4% of people, whose employer sites then do not name them, adds a request
cost and an attribution risk for no measured return.

---

## Where this leaves acquisition

Three hypotheses have now been falsified with measurements rather than argument:

| Hypothesis | Result |
|---|---|
| Agencies publish their people | Refuted — thoughtbot: 76 pages, 0 contacts |
| Legal compulsion produces reachable people | Refuted — 10 imprints, 22 officers, 0 personal contacts |
| Personal sites are a discovery source | Refuted — 12 sites, 1 employer, and it was a false positive |
| **Speaker pages are a discovery source** | **Refuted — 75 people, 3 employers, 0 prospects** |

The one thing that keeps working is unchanged and now four times corroborated:

> **A company's own page naming its own staff.** It supplies person, role,
> organization and domain together, for one request, and it is the only place
> all four have ever come from.

Per §13 of the brief, the correct move on FAIL is to return to employer-first
acquisition and find **new organization sources that expose stronger people
surfaces** — small, people-led companies whose team pages name individuals and
link their own sites, which is the shape that produced five of the six accepted
prospects. The open question is no longer *which person source*; it is **which
organization source yields companies of that shape**.
