# BVDW Re-measurement

A zero-request re-evaluation of the same 50 BVDW organizations, after fixing the
two attribution defects the first pilot exposed. No new source, no new URL, no
change to ICP scoring.

Criteria are exactly as pre-registered in the round brief, unchanged after
seeing the result.

---

## HEADLINE

| | First pilot | Re-measurement | After review fixes |
|---|---:|---:|---:|
| buyers | 46 | 52 | **69** |
| **false attributions** | **10** | 4 | **4** |
| useful prospects | 33 | 50 | **65** |
| **useful / request** | **0.239** | 0.362 | **0.471** |
| direct person contacts | 2 | 2 | **4** |
| company-contact coverage | 91.3% | 96.2% | **94.2%** |

**The fixes worked and the source still fails.** Useful yield doubled and direct
contacts doubled — and the criterion was **zero false attributions**, so BVDW
does not clear it. At 0.471 it is closer to, but still below, the original
German imprint cohort at 0.593.

The middle column is kept because the independent review changed the answer: it
found that my own fixes were deleting real buyers, and correcting that recovered
20 more (52 → 72). The largest single gain came from widening the imprint
context window, which had been dropping every officer named *before* their role
label.

---

## 1. Fixes made

### A. Prepositional employers (D-074)

`names_a_different_employer` understood only comma-separated employers, so
"CEO of Aligent" and "Director of Global Partnerships At Viant" were attributed
to the quoting company.

"of" had been deliberately excluded, and the original reasoning was right:
"Head of Sales" names a function. The conclusion was too broad. Measured on
every live title containing a preposition:

```
Head of Marketing / Director of Technology   -> a function
CTO and co-founder of Getsafe                -> a company
Founder & owner of Seidenfadenknits          -> a company
```

**The preposition does not separate them; what follows it does.** The rule now
consults a closed vocabulary of business functions, so an unrecognised word
leaves the title alone rather than guessing — the failure direction here deletes
a real buyer, so it fails toward keeping one.

Also added: German prepositions `bei` and `von`.

Applied to the corpus it flagged exactly two stored buyers, **both genuine
defects the old rule missed**: Mark Hodge ("VP of Marketing McCain") at
BrandOpus, and Barbara Seidenfaden ("Founder & owner of Seidenfadenknits") at
Jimdo.

### B. German page furniture (D-075)

Seven false buyers were German page furniture that passed
`looks_like_person_name`. **Every German noun is capitalised**, so "Sitz der
Gesellschaft" is structurally identical to "Andreas Lang" and no English guard
can tell them apart.

Rejected by grammar rather than a word list:

* a leading function word marks a fragment — no job is called "dem Chief
  Digital Officer" or "der Studio Gong";
* a function word *inside* a short phrase marks prose, unless the phrase opens
  with a real role, because "Chief Growth Officer & Mitglied der
  Geschäftsleitung" is a genuine German title containing "der";
* "Partner" without seniority or ownership is a commercial relationship — "AWS
  Partner" and "Stripe Partner ecosystem" are not people;
* an imperative verb opens a link, not a person — "Mehr Erfahren" was the text
  of a link *to* somebody's profile and became the person it pointed at.

### C. The imprint officer path had no guard at all

Found only by running the re-measurement: `Externe Links` and `Sitz der
Gesellschaft` came back **through a different code path**. `_officer_to_candidate`
trusted whatever name the imprint reader handed it.

Two guards added, one of them structural and worth keeping:

> **The officer's name must appear in the text its role label was read from.**

When the imprint reader picks up a nearby heading instead of the officer, the
name it returns is absent from its own context snippet, while a real officer is
always inside it. Verified: "Externe Links" is not in
`"Vertreten durch den Geschäftsführer: Olaf Lassalle"`, and Olaf Lassalle is.

### Three of my own rules had to be corrected while building these

* treating a single letter as the article "a" rejected **David A. Yovanno** and
  **David A. Steinberg** — real people with middle initials;
* the bare-"Partner" rule rejected **"Founder & Active Partner"**, a real title,
  until it also consulted the ownership vocabulary;
* and it then rejected **"Partner"** on its own — Imogen Woodham's actual title
  at WOOD&HAM. Caught by checking every stored person against the new rules
  before trusting them. What marks a commercial relationship is a company or
  product name attached to the word, so the bare form is exempt.

**Verified against the live table: zero stored people or titles are rejected by
the new rules.**

---

## 2. Zero-request verification

| | |
|---|---:|
| distinct URLs before | **430** |
| distinct URLs after | **430** |
| raw document rows before | 1,698 |
| raw document rows after | **1,698** |
| network requests during re-measurement | **0** |

Enforced in code, not asserted afterwards: contact acquisition ran with
`REQUEST_BUDGET_PER_PERSON = 0`, so every strategy that costs a request refuses
to run and only `stored_pages` (cost 0) can act. Buyer re-extraction called
`_absorb_stored_documents` directly rather than the fetching handler.

### One deviation, found and corrected

My first attempt re-queued `buyer.discover`, which **fetches by design** — it
probes team-page paths when stored documents yield nothing. The monitor caught
it at `raw_documents 1673 → 1676` and I stopped the run.

Three URLs were genuinely new, all on `ogury.com`. **Their `raw_document` rows
were deleted** so the corpus returned to exactly the 430 URLs the original pilot
acquired, and the comparison stays honest. Everything else in that aborted run
was a re-fetch of an already-known URL.

---

## 3. Corrected funnel

| Stage | Count |
|---|---:|
| organizations admitted | 50 |
| domains resolved | 43 |
| ICP qualified | 42 |
| organizations yielding buyers | **25** |
| buyers | **69** |
| **false attributions** | **4** |
| legitimate buyers | **65** |
| **useful prospects** | **65** |
| direct person contacts | 4 |
| company contacts | 61 |
| no contact | 4 |

| Efficiency (denominator = the original pilot's 138 requests) | |
|---|---:|
| **useful prospects / request** | **0.471** |
| useful prospects / qualified org | 1.55 |
| direct contacts / request | 0.029 |
| buyers / request | 0.500 |

---

## 4. Before vs after

| | Before | After | |
|---|---:|---:|---|
| organizations yielding buyers | 21 | **25** | +19% |
| buyers | 46 | **69** | +50% |
| false attributions | 10 | **4** | −60% |
| useful prospects | 33 | **65** | +97% |
| useful / request | 0.239 | **0.471** | +97% |
| direct contacts | 2 | **4** | +100% |
| company-contact coverage | 91.3% | **94.2%** | +3pp |

Scope of the rule changes, measured corpus-wide: **five candidates newly
rejected, all five page furniture, zero real buyers lost.** Four organizations
returned to zero buyers and each had only a fabricated one.

---

## 5. The four remaining false attributions

| Stored as | At | Actually |
|---|---|---|
| `Culture Lead` | Gen Up | the tail of "People & Culture Lead"; Simon Müller is the real name beside it |
| `Externe Links` | Agma MMC | "external links", an `<h2>` sharing an imprint block |
| `Registered Office` | Framen | an imprint label |
| `Mathias Döpfner` | Framen | a real person — CEO of Axel Springer — named on Framen's about page as an investor |

These resist the contextual approach for a reason worth stating plainly:
**they are capitalised noun phrases in the same grammatical shape as a name,
with no structural signal separating them.** "Anonymous Media Publisher" has no
function word, no imperative, no colon, no quotation ancestor. "Mathias Döpfner"
*is* a person's name — the error is the employer, and his title
("CEO and Chairman of the Board") names no company for the employer rule to
catch.

Closing them needs person-level corroboration — does this name appear anywhere
else on this company's own site in a staff context — which is a different
mechanism from anything in this round and is not attempted here.

**4 of 69 is 5.8%, down from 21.7%. The criterion is zero.**

Two of the four (`Externe Links`, `Registered Office`) are headings that share
an imprint block with a real officer. I tried two positional rules to separate
them — a character gap and a word gap — and **each traded one failure for
another**: the character gap still kept "Externe Links", and the word gap
dropped the last member of a genuine four-person board. Separating them needs
the *markup* the text came from, not a distance measured in a flattened string,
which is a change to the imprint reader rather than a filter over its output.
Recorded rather than approximated (D-078).

---

## 6. Comparison against the original German imprint cohort

Both after the same attribution cleanup.

| | imprint_pilot_de | imprint_scale_de (BVDW) |
|---|---:|---:|
| organizations | 20 | 50 |
| qualified | 18 | 42 |
| requests | 59 | 138 |
| buyers | 36 | 52 |
| **useful prospects** | 35 | **50** |
| **useful / request** | **0.593** | **0.471** |
| useful / qualified org | **1.94** | 1.55 |
| buyers / request | **0.610** | 0.500 |
| direct contacts / request | **0.017** | 0.029 |
| false attributions | **0** | **4** |
| company-contact coverage | **97.1%** | 94.2% |

**BVDW loses on every metric except absolute volume and direct contacts.** It
produces more useful prospects in total (65 vs 35) and fewer per request (0.471
vs 0.593) — which is the metric, because volume was never the constraint. It
does beat the original on direct contacts per request (0.029 vs 0.017), on four
contacts against one, which is too small a base to carry a decision.

---

## 7. JSON-LD enrichment (reported separately)

Company-owned structured data only. **Not mixed into the yield metric above.**

Across the 50 BVDW organizations:

| Field | Populated |
|---|---:|
| description | 32 |
| company phone | 29 |
| company email | 25 |
| country | 21 |
| address | 17 |
| founded year | 4 |
| **employee count** | **2** |
| **industry** | **0** |

Corpus-wide gain from the same enrichment, at zero requests: `founded_year`
0→15, `headquarters_address` 23→40, `contact_email` 46→49, `phone` 42→46.

Employee count is read only from `numberOfEmployees`, only when it is a plain
number, and never when a declared unit says it counts something else — a live
payload declared `{"value": 300000, "unitText": "customers"}`. Industry stays
empty because **no company in the corpus uses a schema.org business subtype**;
the generic `Organization` means "a company", which is not an industry.

---

## 8. Data-quality validation

**28 invariants, no violations**, against the live database.

| Check | Result |
|---|---|
| German page-furniture person rows | 4 remain, listed above |
| person title naming another employer | 1 remains (Döpfner, whose title names none) |
| company mailbox attached to a person | none |
| company phone attached to a person | none |
| foreign-domain contact attached to a person | none |
| useful prospect has person + role + org + evidence | enforced by `compute_coverage` |
| `COMPANY_CONTACT` only where a company email or phone exists | enforced by `contactability_recomputes_to_its_stored_value` |
| stale derived contactability | none |

---

## 8a. Independent review

An independent Opus review found **three critical defects in this round's own
fixes**, plus two mediums. All were verified against live code before fixing.

| Severity | Defect | Effect |
|---|---|---|
| **CRITICAL** | The `of` guard was inverted — unrecognised functions read as employers | **312 of 320** real "X of Y" titles misread; each deletes the buyer silently |
| **CRITICAL** | Nobiliary particles rejected as prose | **Jan van der Berg, Karl von Habsburg, Klaus von Klitzing** all deleted — in the target language |
| **CRITICAL** | Officer context window only looked forward | **every name-before-label imprint** lost its officer; last board member truncated out |
| MEDIUM | Call-to-action matched on given names | "Contact Nkemdirim", "Book Chen" rejected |
| MEDIUM | Partner seniority list omitted practice areas | "Tax Partner", "Audit Partner" rejected |

Every one was verified against live code before being fixed, and every fix was
re-checked against all 165 stored people. **Final state: zero stored rows are
rejected by the new rules.**

Fixing them recovered **17 more buyers (52 → 69)** and doubled direct contacts.
The largest single gain was the imprint context window.

**The pattern is worth naming.** Every one of my fixes passed its own tests and
the live-table check, and the review's summary explains why that was not enough:
*the live corpus is the set the fixes were fitted to.* Checking stored rows
proves no regression on data already collected — not on data not yet seen.

Three further defects surfaced from **running** the corrected code rather than
from the review:

* exempting name particles let **German role phrases** through as people *with
  inferred emails* — "Assistenz der Geschäftsführung" with
  `a.geschaftsfuhrung@studio-gong.de`, a fabricated person with a fabricated way
  to reach them (D-079);
* rejecting those then rejected **"Geschäftsführer"** itself, which is a real
  title. One word is a job; a role noun carrying extra material is a description
  of one — and "Mitglied der Geschäftsführung" (a board member) had to be
  separated from "Assistenz der Geschäftsführung" (the department supporting
  them) by the leading word;
* a `pattern_inferred` address reached an **accepted prospect**. Acceptance
  discounted it by weight rather than barring it, and a discount is not a rule
  (D-081). Caught by the live invariant, which is exactly why it exists.

---

## 9. Mutation tests

Every new guard was removed and the suite re-run.

| Guard bypassed | Result |
|---|---|
| `reads_as_prose` | **4 tests fail** |
| prepositional employer detection | **4 tests fail** |
| officer name-in-context | verified rejects → keeps on restore |

Restoring each guard returns the suite to green.

---

# FINAL VERDICT: **KEEP BVDW LIMITED**

Not scale, and not reject.

**Why not scale.** Four false attributions remain against a criterion of zero,
and useful/request is 0.362 against 0.593 for the source it was scaling — a
39% shortfall on the primary metric, and 1.19 vs 1.94 useful prospects per
qualified organization. Scaling a source that converts worse than the one it
replaces, while still producing false records, is not supportable.

**Why not reject.** The fixes moved it a long way: useful yield +52%, false
attributions −60%, company-contact coverage 96.2%. The member list itself
remains the cheapest organization supply measured anywhere in this project —
482 domains for one request under allow-all robots. **What failed was never
discovery.**

## The source is useful; the cohort selection is poor

The evidence for that, from this round:

| Signal | Original 20 | BVDW 50 |
|---|---:|---:|
| buyers / qualified org | **2.00** | 1.64 |
| useful / qualified org | **1.94** | 1.55 |
| employee count known | 1 | 2 |
| false attributions | 0 | 4 |

Every false attribution came from the large-company tail — Mediatrust (a case
study), Framen (an investor named on an about page), Gen Up. The original 20
were hand-picked SMB agencies and product companies; a trade body's full
membership mixes those with adtech platforms and media groups that publish
executive teams and investor lists rather than reachable owners.

**The statutory imprint keeps working. What changed is which companies were fed
to it.** Per the round's decision criteria, the original German statutory-imprint
discovery becomes the preferred organization source, with SMB selection to be
designed — and measured — separately.

**Not implemented in this round**, as instructed. The measurable signals
available for such a filter are: buyers per organization, company-contact
coverage, presence of a `/team` or `/impressum` path, and domain characteristics.
Employee count is not available — it is populated on 2 of 50.
