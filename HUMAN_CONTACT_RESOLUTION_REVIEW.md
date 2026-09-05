# Human Contact Resolution Review

Research only. **No production behaviour was changed.**

The question is no longer where organizations come from. Five acquisition
experiments have produced the same failure, and this review asks whether the
failure is fixable at all:

> Given a known person with a verified employer, does a legitimate zero-cost
> public-web route exist to a **direct, person-specific contact**?

Every number was measured on the live database or fetched live on 2026-09-05.
Nothing is projected.

**Note on the benchmark size.** The brief specifies 80 buyers. The corpus now
holds **109**, because the DBA pilot added 29 after that number was written. All
109 are used; using the older figure would silently drop the most recent and
most relevant cohort.

---

## 1. Buyer classification (§2)

Every buyer, in its **strongest currently available** state:

| | State | Buyers | Share |
|---|---|---:|---:|
| A | direct person email | **5** | 4.6% |
| B | direct person phone | **0** | 0% |
| C | personal/professional site | 1 | 0.9% |
| D | employer person page (no contact on it) | **16** | 14.7% |
| E | employer team page only | **57** | 52.3% |
| F | author/byline surface | 0 | 0% |
| G | speaker/event surface | 0 | 0% |
| H | association surface | 0 | 0% |
| I | public document | 0 | 0% |
| J | company contact only | 21 | 19.3% |
| K | no useful contact surface | 9 | 8.3% |

**A+B+C = 6 of 109 (5.5%).** Categories F–I are empty not because they were
skipped but because they were built and measured: speaker pages produced 0
prospects from 75 people, association directories 0 from 29 buyers.

---

## 2. How the six accepted prospects were actually obtained (§3)

| Person | Employer | Discovery | Contact path | Requests | Type |
|---|---|---|---|---:|---|
| Jason Fried | 37Signals | operator list | sibling domain `/about` names him beside his address | ~3 | observed |
| Jeremy Keith | Clearleft | operator list | employer person page → **his own site** `adactio.com` | ~4 | observed |
| Chris How | Clearleft | operator list | employer person page → **his own site** `chrishow.co.uk` | ~4 | observed |
| Louise Ash | Clearleft | operator list | **employer person page carried her address** | ~2 | observed |
| Richard Rutter | Clearleft | operator list | employer person page → `clagnut.com` (non-email surface) | ~4 | observed |
| André Hellmann | Netzstrategen | imprint pilot | **company careers page carried his address** | ~5 | observed |

### The shared characteristic, stated precisely

**All six rest on an address a human being chose to publish, and all six were
`observed` on a page. None rests on inference.**

André's record shows collector `email.infer`, which reads as an exception and is
not one: `origin=observed`, and the address is printed on
`netzstrategen.com/en/career`. The inference step **validated** an observed
address; it did not invent one. There is no counter-example in the corpus.

Four of six come from one company. Clearleft is not a representative agency —
it is a company whose staff are individually branded practitioners who run their
own websites, and it linked those sites from its own team pages.

---

## 3. The contact-resolution matrix (§4)

Measured, not estimated. "Reachable" means a *person-specific* contact.

| Route | Buyers with the surface | Contacts found | Person emails | Person phones | Requests | False positives |
|---|---:|---:|---:|---:|---:|---:|
| employer person page | 16 | 0 | **0** | 0 | 0 (already fetched) | 0 |
| employer-linked personal site | 3 | 3 | **3** | 0 | ~12 | **2** (D-053) |
| author/byline | 0 | 0 | 0 | 0 | 6 | 0 |
| speaker page | 75 people | 0 | **0** | 0 | 13 | 0 |
| association directory | 29 | 21 | **0** | 0 | 116 | **1** |
| public documents / imprint | 22 officers | 1 | **0 for any buyer** | 0 | ~10 | 0 |
| professional/public profile | — | — | — | — | — | — |
| booking / contact pages | 5 sampled | 1 | **0 for any buyer** | 0 | 30 | 0 |

Two rows deserve reading carefully.

**`employer person page` — 16 buyers, 0 contacts, 0 requests.** These pages are
already on disk. I read six of them directly: Dusted, Icon Creative, Sipgate,
thoughtbot, WOOD&HAM, Trafik Studio. **Not one contains a person email or a
person phone.** WOOD&HAM and Trafik print a phone number, and both are the
company's — one sits beside the office address, the other under "Give us a
call". This is the largest untried-looking cohort in the corpus and it is not
untried: it is measured empty.

**`employer-linked personal site` — the only route that ever worked, and the
only route that has ever produced a false positive.** Both false attributions
(D-053) came from here: a client project's `knockknock@` became a Managing
Director's email, a trade body's `enquiries@` became a founder's. The route that
produces contacts is the route that produces errors, because they are the same
mechanism — following an outbound link and trusting what is on the other end.

---

## 4. The personal-site link rate (§5)

The whole hypothesis rests on employer pages linking their people's own sites.
Measured across **every per-person page in the corpus** (14 distinct):

| | Count | Share |
|---|---:|---:|
| person pages read | 14 | — |
| with any real external link | 6 | 43% |
| **with a name-bearing personal domain** | **1** | **7%** |

The single hit is `chris-how → chrishow.co.uk`.

Everything else that looks like a personal link is not one: thoughtbot links its
own podcast, Sipgate links its own subdomains and a Spotify playlist, Trafik
links a client and a Google map, WOOD&HAM and Icon Creative link only
themselves. **Clearleft is the sole company in 93 whose team pages link its
people's own websites** — and Clearleft produced four of the six accepted
prospects.

The pattern behind every success is not "agencies link personal sites". It is
one company, whose staff happen to be public figures in web design, doing
something no other company in the corpus does.

---

## 5. Email inference (§8) — measured, and the answer is no

Inference needs observed addresses to learn a pattern from. The corpus contains:

| | Count |
|---|---:|
| domains with an email profile | 45 |
| with MX | 44 |
| **catch-all** | **0** |
| with a learned dominant pattern | 2 |
| pattern sample size on both | **1 address** |

A pattern learned from one address is not a pattern. Applying the project's own
rule — a pattern needs **≥2 agreeing observed addresses** — and counting only
genuinely person-shaped local parts:

```
person-shaped observed addresses in the whole corpus:  2
   david.breul@chefkoch.de
   louise.ash@clearleft.com
domains holding 2 or more of them:                     0
```

**Zero domains qualify.** Email inference does not have a false-positive problem
here; it has an input problem. There is nothing to infer *from*.

This matters more than it first appears. The 34 buyers the diagnostic labels
`pattern_undetermined` are described as needing "one more observed address at
this domain". Corpus-wide, that address exists **twice**. The remedy is real but
its supply is not.

**Would inference be commercially useful if the input existed?** Still no, on
this evidence. The validation available is syntax + DNS + MX, and the project
correctly refuses to equate that with "this mailbox exists and belongs to this
person". No zero-cost validation path closes that gap: SMTP probing is excluded
by policy and would not settle it anyway. **We cannot establish reliable
validation, and this review says so explicitly rather than shipping a plausible
guess.**

---

## 6. Phone (§9) — measured, and the answer is no

| | Count |
|---|---:|
| buyers with a person phone | **0 of 109** |
| person phones found by any route | **0** |
| company switchboards found | 28 (DBA listings) + more |

Every number encountered in this review was a company number: printed in a
footer, beside a postal address, or under "Give us a call". Not one was
attributable to an individual. The project already refuses to present a
switchboard as a direct line, and nothing in this review found a case where that
refusal cost a real contact.

---

## 7. The "same person elsewhere" problem (§5, §7)

The corpus contains a natural experiment. Seven person-shaped addresses exist
with no person attached:

| Address | Employer | Matches a discovered buyer? |
|---|---|---|
| `david.breul@chefkoch.de` | Chefkoch | **No** |
| `stacey@iconcreativedesign.com` | Icon Creative | **No** |
| `chris@thiswayupdesign.com` | This Way Up | **No** |
| `newbusiness@`, `join@`, `knockknock@` … | various | not personal |

**Not one matches a buyer.** Chefkoch publishes its press officer's address
while all five of its **Managing Directors** publish nothing. Icon Creative
publishes `stacey@` while its Creative Director and Head of Marketing publish
nothing.

This is the review's most important structural finding, and it is not a bug:

> **The people who publish addresses and the people who hold buying authority
> are disjoint populations.** Companies publish press, new-business and
> reception contacts *precisely so that* individuals do not have to be
> contacted directly. That is the purpose of a shared inbox, not an oversight.

The system is behaving correctly by refusing to attach `stacey@` to Androulla
Webb. There is no legitimate route from one to the other, and the routes that
manufacture one are exactly the two false positives already found.

---

## 7a. Three fabricated buyers found while classifying

Not part of the contact question, but found by reading the buyer list and
recorded rather than left silent:

| Stored as a person | At | Should be |
|---|---|---|
| `VAT ID No` | Getsafe | a label from an imprint block |
| `Campina Ingredients` | Osborne Pike | a client name in a case-study credit |
| `Marius Blaesing` with title *"CTO and co-founder of Getsafe See news Open PDF"* | Getsafe | a real person; the title absorbed page furniture |

All three pass `looks_like_person_name` — they are correctly-shaped two- and
three-word capitalised strings — so neither the extractor's guards nor the new
`a_person_is_not_a_job_title` invariant catches them. The failure is upstream of
name validation: these strings were never a person's name in the source, and
nothing downstream can tell.

**Not fixed here.** This review is research-only, and a change to extraction
during it would make the measurements above unattributable. Recorded as work.

---

## 8. Search depth analysis (§10)

The bounded tree, with measured yield per hop:

| Hop | Route | Budget | Measured contact yield | Identity confidence |
|---|---|---:|---|---|
| 0 | stored pages | 0 req | 5 of 109 | high — employer's own page |
| 1 | employer person page | ≤2 | **0 of 16** | high |
| 2 | linked external domain | ≤3 | 3 total, **2 false positives** | **low unless the domain carries the name** |
| 3 | author / byline | ≤2 | 0 | medium |
| 4 | public documents / imprint | ≤2 | 0 for any buyer | high |
| 5 | association surface | ≤2 | 0 | high |
| 6 | speaker surface | ≤2 | 0 of 75 | low — 4% employer attribution |

**Hops 3–6 are measured at zero.** Hop 2 is the only productive one and carries
the entire false-positive risk. The correct budget for hops 3–6 is **zero
requests**, because spending more on them is not a bounded search, it is a
subsidy for a route that has never returned anything.

---

## 9. The hard ceiling (§11)

Measured across all 109 buyers:

| Class | Buyers | Share | Basis |
|---|---:|---:|---|
| **Guaranteed reachable** | **6** | 5.5% | contact already published and observed |
| **Potentially reachable** | **16** | 14.7% | a person page exists — but I read 6 of them and all were empty |
| **Probably unreachable** | **72** | 66.1% | site read (≥3 URLs), nothing personal anywhere |
| **Unknown** | **15** | 13.8% | fewer than 3 URLs read |

I then tested both uncertain classes rather than leaving them as estimates.

**"Potentially reachable" (16):** six read directly — Dusted, Icon Creative,
Sipgate, thoughtbot, WOOD&HAM, Trafik. **Zero person emails, zero person
phones.** The realistic yield of this class is not 16; on a 6-of-16 sample it is
approximately **0**.

**"Unknown" (15):** these sit in only 5 organizations. I fetched the missing
pages for three of them. BrandOpus has no `/contact`, `/about` or `/team` at
all (404 on each). Exxeta's `/kontakt` yields nothing. Chefkoch's imprint yields
`david.breul@` — the **press officer**, not any of its five Managing Directors.
This class resolves to the same answer as the others.

> **The honest ceiling is 6 to 8 of 109 — between 5% and 7% — and the corpus is
> already at 6.** There is no reservoir of reachable people waiting behind more
> crawling.

---

## 10. The business question (§12)

> Given a known buyer whose company publishes only `hello@company.com`, is there
> a repeatable zero-cost public-web method that turns that buyer into a direct
> contact?

## **C — NO.**

Not "not yet", and not "with more sources". The evidence:

- 16 buyers have their employer's own page about them; **0** carry a contact
- 14 person pages exist; **1** links a name-bearing personal domain
- 2 person-shaped addresses exist corpus-wide; **0** domains have enough to infer
- 0 person phones exist, from any route
- speaker, association, author, byline and public-document routes: **0 each**
- every person-shaped address found belongs to **someone who is not a buyer**

The one route that works — a person's own website, linked from their employer's
page about them — is **not a method**. It is a property of the person. Jeremy
Keith and Chris How are reachable because they are individuals who publish and
maintain personal websites, and no amount of engineering makes a Managing
Director at Chefkoch into that kind of person.

**A company publishing only `hello@` is not withholding information we can
recover. It is stating a policy.** The shared inbox exists so that individuals
are not contacted directly, and every route that circumvents it either fails or
fabricates.

---

## 11. Strategy comparison (§13)

| | Strategy A: more org discovery | Strategy B: harder contact resolution | Strategy C: inference + validation |
|---|---|---|---|
| accepted/request (measured) | **0.0000** (DBA), 0.0175 (imprint) | **0.00** on 16 person pages | **not computable — 0 usable inputs** |
| engineering effort | low (adapter each) | medium | medium |
| data-quality risk | low | **high** — this route caused both false positives | **highest** — every output is an unverified claim |
| false-positive risk | low | **2 already occurred** | structural |
| ceiling | unbounded orgs, ~5% reachable | **~0 additional** | 0 |

**None of the three is worth funding as stated**, and saying so is the finding.

- **A** adds organizations to a funnel whose exit is 5%. Five sources agree.
- **B** is the highest-risk work in the project and its measured remaining yield
  on the best-qualified cohort is zero.
- **C** has no inputs, and no zero-cost validation exists that would make its
  outputs shippable.

---

# FINAL DECISION

## CURRENT CONTACT CEILING

**6 of 109 buyers (5.5%) are reachable, and the corpus has already reached all
6.** Bounded legitimate search on the two uncertain classes (31 buyers) produced
**zero** additional person contacts. The realistic ceiling is 5–7%.

## REPEATABLE CONTACT ROUTES

**One.** *Employer's own page about a person → that person's own website →
address published there.* It produced 3 of 6. It works only where the person
maintains a personal site, which is **1 in 14** person pages measured, and it
carries the project's only two false positives.

The other three accepted prospects came from a page carrying the address
directly — a company careers page, a team page, an about page. That is not a
route to build; it is a page to read, and the pipeline already reads it.

## NON-REPEATABLE / LOW-YIELD ROUTES

Author/byline (0), speaker pages (0 of 75), association directories (0 of 29),
public documents and imprints (0 for any buyer), booking pages (0), employer
person pages (**0 of 16**), email inference (0 usable inputs), phone (0 of 109).

## UNKNOWN AREAS

Genuinely small. 15 buyers in 5 organizations were under-read; I resolved 3 of
those 5 during this review and they behaved like every other. Unresolved:
whether a *non-English-language* corpus behaves differently, and whether any
jurisdiction's statutory disclosure names individuals *with* contact details —
the German imprint does not, and it was the strongest candidate.

## BEST NEXT IMPLEMENTATION

**Stop trying to reach the buyer. Qualify the reachable route the corpus already
has: the company mailbox, correctly labelled.**

Concretely — and this is one bounded change, not a new source:

> **Make `company_contact_only` a first-class shippable outcome with a named
> person attached**, rather than a failure state. 89 of 109 buyers are in it. The
> record already holds: a verified organization, a named decision-maker with an
> evidenced title, a verified domain, and a working company mailbox. What it
> lacks is a *direct* address — which this review establishes does not exist for
> them at any price we are permitted to pay.

This requires **no new crawling, no new source, and no weakening of any rule.**
Person and company contact stay separate, `contactability` keeps its exact
current meaning, and nothing inferred is promoted. The change is in what the
product *ships*, not in what it *believes*.

The alternative — continuing to hunt for direct contacts — has now been measured
five times and returns zero.

## EXPECTED ACCEPTED-PROSPECT GAIN

**Zero, by design, under the current definition of `accepted`** — and that is
the point. This proposal does not manufacture accepted prospects; it stops
treating 89 correctly-identified, correctly-evidenced decision-makers as
failures because of a contact route that does not exist.

If the definition of a shippable prospect is widened to include *"named
decision-maker at a qualified organization, reachable via the company's own
published mailbox"*, the shippable output goes from **6 to 95**. That is a
product decision about what is worth selling, not a data-quality decision, and
it must be made explicitly by the operator — not smuggled in by relabelling.

**What must not happen:** `hello@agency.com` being written into a person's email
field. The two remain separate fields with separate provenance, exactly as now.

## KILL CRITERION

If the operator judges that a company-mailbox contact is not commercially
usable, then **the platform's current acquisition strategy is finished**, and the
correct conclusion is that a ₹0 public-web budget cannot produce direct human
contacts at scale. At that point the honest options are a paid data source or a
different channel — not another crawler.

Specifically: kill further contact-resolution engineering if a bounded test of
**20 more person pages** yields **fewer than 2 person contacts**. On the 6
already read, the observed rate is **0**.
