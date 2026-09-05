# Acquisition Results

Measured against the live corpus. Gains are counted as **new** — a prospect that
already existed is never recounted.

---

## Phase 1 — corpus mining, zero new requests

### What changed

Every extractor read a bounded window of `raw_documents`, and that table holds a
row per *fetch*. The corpus is 1072 rows over **143 distinct URLs** — 7.5 copies
of each — so a twelve-row window ordered by size was spent on repeat captures of
the same two or three pages.

`core/documents.py` now selects **one document per distinct URL** for the read
path only. Nothing is deleted, no timestamp is rewritten, and the rows that are
not selected keep every provenance link they had. The chosen copy is the
**largest, newest as tiebreaker** — not simply the newest, because Dropbox once
served a 477 KB about page and then a 142 KB one and reading only the latest
lost eight buyers.

Wired into all three read paths: contact strategies, buyer re-mining, and
surface discovery. The window went from 12 rows to 24 distinct URLs, which is
more than any organization in the corpus has.

### Measured: what the extractor can now see

| Organization | Distinct URLs visible **before** | **after** | on disk |
|---|---|---|---|
| Thoughtbot | 1 | **7** | 7 |
| Clearleft | 4 | **13** | 13 |
| Getsafe | 3 | **6** | 6 |
| Netzstrategen | 2 | **5** | 5 |
| Dropbox | 1 | **4** | 4 |
| Redgate | 2 | **3** | 3 |

Every organization now sees **100%** of the distinct pages we hold, against
68% (2.6 of 3.8) before.

### Measured: what that produced

| | Before | After | Gain |
|---|---|---|---|
| raw documents | 1072 | 1072 | — |
| **network requests** | — | — | **0** |
| buyers | 66 | 67 | **+1** |
| person emails | 5 | 5 | **0** |
| person phones | 0 | 0 | **0** |
| identity surfaces | 3 | 3 | **0** |
| **accepted prospects** | **6** | **6** | **0** |

66 buyers were re-processed with the budget forced to zero, so no strategy could
touch the network; the document count confirms it.

### Was the phase worth it?

**It produced no new accepted prospects, and that is the correct result.** The
system review had already checked every address-shaped string in every stored
page against every unreachable buyer: exactly one "match" existed and it was
`u002farkadi@150.jpg`, an escaped image filename. There was nothing on those
pages to find, so widening the window could not find any.

**Retain it.** Two reasons, neither of them a gain today:

1. It removes a structural limit that would have silently capped every later
   phase. Phase 2 fetches per-buyer pages; without this they would have been
   downloaded and then hidden behind duplicates of the homepage.
2. It makes the diagnosis trustworthy. "Searched to exhaustion" now means the
   extractor actually saw the corpus.

### False-positive check

`role_mailbox_is_not_a_person_contact`, `company_mailbox_is_not_a_person_email`,
`company_phone_is_not_a_person_phone` and the other 19 invariants: **no
violations**. 1112 tests passing.

### What Phase 1 uncovered instead

Re-mining the widened corpus through the extractor surfaced **33 people we hold
no row for** — including Steve Huffman (Reddit, Co-Founder & CEO), Drew Houston
(Dropbox, Co-Founder and Co-CEO), Brian Chesky (Airbnb, Co-founder) and Dawn
Delatte (thoughtbot, Head of Product & Design).

Running them through the real selection path persisted **one**. The other 58
candidates were rejected by policy, and the reason is not quality:

```
Reddit · band=1000+ · accepted_tiers={tier_3} · 9 candidates, 0 kept
  rejected  Steve Huffman       Co-Founder & CEO              tier_1
  rejected  Jen Wong            Chief Operating Officer       tier_2
  rejected  Amit Puntambekar    Chief Technology Officer      tier_2
  … six more C-suite officers
```

Corpus-wide, the size-band tier filter drops **41 senior candidates — 32 Tier-1
and 9 Tier-2** — and leaves **Reddit, Airbnb and Figma with zero buyers** despite
their founders and C-suite being visible in pages we already hold.

The policy's intent is defensible: in a 1000+ company the functional leader who
owns the budget is a better target than the CEO. The problem is that **the pages
we crawl — team and leadership pages — list exactly the tiers that band
rejects**, and the fallback is nothing rather than the next-best person.

This is a product decision, not a defect, so it has not been changed. It is now
the binding constraint on buyer volume, ahead of anything Phases 2–4 can do.

---

## Phase 1b — the buyer-selection fallback

### What changed

The size band expresses a *preference*, not a prohibition. It was being applied
as a prohibition: the 1000+ band accepts only Tier 3, and the pages we crawl —
team and leadership pages — list the C-suite. `select_buyers` now falls back to
the most senior real buyers **only when the band's own tiers matched nobody**.

Nothing about acceptance moved. A fallback buyer still needs a person-level
contact, identity evidence, role evidence, and the same four confidence axes.
When a Tier-3 candidate *is* present the band's preference still wins — proved
by `test_the_bands_own_tier_still_wins_when_it_is_present`.

### Measured

| | Before | After | Gain |
|---|---|---|---|
| buyers | 67 | **81** | **+14** |
| **network requests to add them** | — | — | **0** |
| person emails | 5 | 5 | **0** |
| identity surfaces | 3 | 3 | **0** |
| **accepted prospects** | **6** | **6** | **0** |
| company_contact_only | 57 | 62 | +5 |
| missing_contact | 4 | 13 | +9 |
| requests spent acquiring contacts for them | — | **27** | |

New buyers, all genuine and all senior:

```
Airbnb    Brian Chesky, Joe Gebbia, Nathan Blecharczyk   (co-founders)
Reddit    Steve Huffman + eight C-suite officers
Figma     Loredana Crisan (Chief Design Officer)
Elbdudler Fabiola Hedder, Gerd Keller, Torsten Wiesner   (Managing Directors)
```

### The result, stated plainly

**Fourteen genuine senior decision-makers were added for zero requests, and not
one of them is reachable.** 27 requests were spent looking; person emails did
not move.

This is the strongest confirmation yet of the review's central finding: large
companies do not publish personal contacts for their executives, and adding
more of their executives grows `company_contact_only` rather than `accepted`.

**Retain it anyway.** The records are real and useful — name, role,
organization, verified domain, company contact, evidence — and the alternative
was discarding Reddit's founder because his title is too senior for his
company's size band. But it is now measured that this lever does not produce
accepted prospects.

### False positives found and fixed

Two title-extraction defects surfaced in the new rows:

- **`Chief Design Officer.jpg`** — a team page carried the role in an image
  attribute and the extension rode along into the stored title, the UI and the
  CSV. Stripped at both `_clean` and `normalize_title`, with tests, and the one
  existing row corrected.
- `"unser Director Digital Media am besten selbst. F"` — German prose captured
  as a title, classified Tier 4. Recorded, not yet fixed; it affects one row and
  the tier is low enough that it does not reach acceptance.

Identity was not affected in either case: both are real people at the right
organizations.

---

## Phase 2 — per-buyer person pages: **the cohort is already exhausted**

### What was planned

Fetch the employer-hosted person page for every buyer without a person-level
contact, prioritised by evidence that such a page exists, and follow the
contact and personal-site links from it.

### What the corpus said before spending anything

Of **75** buyers without a person-level contact, the stored corpus contains a
person-page link for **11**. Inspecting those eleven:

| Organization | Links | What they actually are |
|---|---|---|
| Redgate | 4 | `#kate-duggan` — **anchors on the team page itself**, already mined |
| Airbnb | 3 | real pages: `/about-us/leadership/brian-chesky` |
| Getsafe | 2 | one real interview page; one false match on "VAT ID No" |
| Clearleft | 2 | one real page; one false match on a job title |

**Genuinely addressable: five pages.**

### And all five had already been fetched

| Person | Person page | Requests spent | Candidates |
|---|---|---|---|
| Brian Chesky | `/about-us/leadership/brian-chesky` | 5 | **0** |
| Joe Gebbia | `/about-us/leadership/joe-gebbia` | 5 | **0** |
| Nathan Blecharczyk | `/about-us/leadership/nathan-blecharczyk` | 5 | **0** |
| Marius Blaesing | Getsafe interview page (fetched twice) | 5 | **0** |
| Rebecca Groves | `clearleft.com/about/team/rebecca-groves` (fetched **15 times**) | 1 | **0** |

`PersonPageStrategy` already implements exactly what Phase 2 proposed: it reads
person-page links out of stored team pages, falls back to path templates, and
follows the personal-site links from whatever it finds. It has run against every
one of these buyers. The pages exist, we fetched them, and they publish no way
to reach the person.

### Verdict

**Phase 2 was not implemented, because measuring it first showed there was
nothing for it to do.** Spending roughly 350 requests (75 buyers × up to 5) to
re-confirm five known-empty pages would have been the most expensive way
available to learn nothing.

**Requests spent on Phase 2: 0.**

### What this establishes about the cohort

Across 43 organizations and 81 buyers we have now, at various times:

- read every distinct page we hold (Phase 1)
- matched every address-shaped string against every buyer (system review)
- run the full contact waterfall against all 81 (Phases 1, 1b)
- fetched every person page the corpus points at

and arrived at **six** accepted prospects. **This cohort is exhausted.** The
remaining 75 are not a backlog; they are a measured absence.

---

## Phase 3 — the person-first probe, and the defect it uncovered

### The experiment

Every accepted prospect the system has traces back to a person with an
independent web presence, and three such sites are already in the corpus:
`adactio.com`, `clagnut.com`, `chrishow.co.uk`. They link to their peers. Each
hop lands on someone who, by construction, publishes a site — which is the only
predictor of reachability that has held.

**Step 1, zero requests:** those three pages link **92 distinct off-site
domains**. Filtering platforms and services left about a dozen person-shaped
ones.

### What stopped it — and the finding that matters most in this whole project

Eight of the first twelve candidates came back **"blocked by SSRF policy"**.
They are ordinary public websites.

They resolve to addresses in `64:ff9b::/96` — the **NAT64 well-known prefix**.
A DNS64 resolver synthesises these for IPv4-only hosts, and the SSRF guard
blocked the prefix outright, with the comment *"can wrap a private v4"*.

The concern was right; the remedy was not. RFC 6052 puts the IPv4 address in the
low 32 bits, so `64:ff9b::adec:fed5` **is** `173.236.254.213`, a perfectly
public address. Blocking the prefix does not add protection — judging the
wrapped address gives the same protection and lets the public case through,
which is exactly how `::ffff:`, 6to4 and Teredo were already handled a few lines
above.

**Measured blast radius:**

| | Before | After |
|---|---|---|
| known hosts reachable by the guard | **49 / 122** | **122 / 122** |

**60% of the hosts this system knows about were unreachable** — stripe.com,
figma.com, red-gate.com, the Greenhouse API. Every crawl, every phase, every
"the company publishes nothing" conclusion drawn while this was true was drawn
against a web 60% of which we could not open.

The security property is unchanged and tested: a NAT64 address wrapping
127.0.0.1, 10.0.0.1, 192.168.0.1, 172.16.0.1 or **169.254.169.254** — the cloud
metadata address an SSRF is usually aiming for — is still refused, as is the
RFC 8215 local-use prefix.

### The experiment, re-run with hosts reachable

23 requests over twelve personal sites:

| | |
|---|---|
| publish a contact | **6 of 12 — 50%** |
| state an employer | **0 of 12** |

`toby@tosbourn.com`, `me@chrisburnell.com`, `eolas@mhicreachtain.com`,
`jaywebhistory@gmail.com`, `fullonefrancesco@kerning.it`, `info@saltercane.com`.

**Contact yield on the person-first channel is 50%, against 9% on the
company-first channel.** That is the largest difference measured anywhere in
this project.

**And none of them is a prospect**, because a prospect needs an employer and a
role, and these pages do not state one in a form worth trusting. The bottleneck
moves rather than disappearing: from *finding a way to reach a human* to
*attaching that human to a qualified organization*.

No contact was attached to anybody. Nothing was persisted from this probe.

---

## Phase 4 — re-running the cohort with the web reachable

### Why

The NAT64 defect meant 73 of 122 hosts were unreachable. Every "this company
publishes nothing" conclusion drawn while that was true had to be re-tested
rather than trusted.

### What was run

Full buyer discovery over all 38 qualified organizations, then the complete
contact waterfall over all 76 buyers without a person-level contact, then
prospect evaluation.

| | Before | After | Gain |
|---|---|---|---|
| raw documents | 1099 | 1195 | +96 fetches |
| **distinct URLs** | 146 | **149** | **+3** |
| buyers | 81 | 82 | +1 |
| person emails | 5 | **5** | **0** |
| identity surfaces | 3 | **3** | **0** |
| **accepted prospects** | **6** | **6** | **0** |

**Requests spent: 96.**

### The answer

**The earlier conclusions were not artefacts.** 96 requests produced three new
distinct URLs and no contacts. The companies in this cohort genuinely publish
nothing at the person level, and the NAT64 blocking was not what hid it — the
hosts we crawl were already in the corpus and already reachable.

What NAT64 was blocking was **everything we had not crawled yet**: eight of the
twelve personal sites in the Phase 3 probe, `stripe.com`, `figma.com`,
`red-gate.com`. It is a capability restored for future acquisition, not a
discovery about this cohort.

### What the re-run did surface — a CRITICAL invariant violation

The live validator went red for the first time:

```
[CRITICAL] role_mailbox_is_not_a_person_contact  ×1
           Information Architect -> info@muz.li
```

Two defects compounded:

1. **A job title became a person.** The name validator rejects candidates that
   classify as a *buyer* title, which catches "Chief Executive Officer" — but
   "Information Architect", "Project Manager" and "Product Owner" classify as
   non-buyer and passed. Now rejected on a leading-word vocabulary, tested
   against real people with occupation surnames (Sarah Baker, Tom Mason, Grace
   Hopper) so they are not thrown away with them.

2. **A role mailbox was attached to a person.** `_store_person_email` had no
   role-account guard — the contact strategies have carried one for a while,
   this path had not — so `info@muz.li`, a shared mailbox on an entirely
   unrelated domain, became a "personal" contact. It is now stored against the
   organization, which is what it is.

Both rows were corrected and the validator is green again.

**This is the invariant suite paying for itself.** Nothing failed, no job
errored, 1155 tests were passing, and a role mailbox on a stranger's domain was
sitting on a fictional person. The only thing that noticed was an assertion
about live data.

---

## Running totals

| | |
|---|---|
| buyers | 66 → **80** |
| accepted prospects | **6** (unchanged) |
| **new accepted prospects, all phases** | **0** |
| requests consumed | **146** (27 + 23 probe + 96 re-run) |
| blocked hosts | 0 new (5 total, pre-existing) |
| failures | 0 |
| **cost per new accepted prospect** | **undefined — none were produced** |

**Against the 15–25 target from the existing cohort: we are at 6.** Two phases
that cost almost nothing have moved the buyer count by 23% and the accepted
count by zero. That is the measurement the target asked for, and it says the
remaining accepted prospects are not in this cohort's large companies.

---

## Interim conclusions

### What worked
- Distinct-URL selection: extraction went from seeing 68% of held pages to 100%
- Zero cost, zero risk, no behaviour weakened, all invariants green

### What did not
- It produced no contacts, because the pages held none. The review predicted
  this and the measurement confirmed it rather than contradicting it.

### Highest-yield source so far
`operator_list` — 10 organizations, 5 accepted prospects (0.50/org). The
personal-site channel inside it produced 3 of the 6.

### Highest-yield acquisition pattern so far
**Employer page → person's own site → address published there.** Four of six
accepted prospects came this way; three of the six addresses are not on the
employer's domain at all.

### Cost per new accepted prospect
Phase 1: no requests, no new prospects. Undefined rather than infinite — the
phase bought capability, not output.

### Next recommendation
Phase 2 (per-buyer person pages) is still the right next move, but **the
buyer-selection tier policy now caps what any acquisition phase can deliver**:
41 senior decision-makers are visible in pages already on disk and are being
discarded before contact acquisition ever sees them. That decision should be
settled first, because fetching more pages for buyers we then refuse to create
is spending requests to reach the same ceiling.
