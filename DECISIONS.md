# Decision Record

Material decisions only. Trivial choices belong in code comments.

---

## D-001 — Python for the backend
**Date:** 2026-08-29 · **Status:** accepted (user-selected)

**Context.** The workload is dominated by HTTP acquisition, HTML extraction,
string normalization and fuzzy entity resolution.

**Options.** (a) Python + FastAPI. (b) TypeScript + Fastify — one language
across the stack, and the operator's stronger language.

**Decision.** Python.

**Reasoning.** The domain libraries are materially stronger and battle-tested:
`trafilatura` for boilerplate-free content extraction, `selectolax` for fast
HTML parsing, `rapidfuzz` for the fuzzy scoring at the heart of entity
resolution, `tldextract` for Public Suffix List handling, `dnspython` for the
email waterfall. In TypeScript, most of this would be hand-written — more code,
more defects, in exactly the components where correctness matters most.

**Consequences.** Two languages in the repo (Python backend, TypeScript
frontend). Accepted: the boundary is a REST API, which is a clean seam.

---

## D-002 — Everything runs in Docker
**Date:** 2026-08-29 · **Status:** accepted

**Context.** The dev host has only Python 3.14 with no `pip` and no `ensurepip`;
several needed wheels are not reliably available for 3.14.

**Decision.** All services run in containers on `python:3.12-slim`. Dev uses
bind mounts and `--reload`; containers run as the host UID in dev and as a
non-root `appuser` in the image default.

**Reasoning.** Removes the host Python problem entirely, gives production
parity, and makes the RAM ceiling in spec §7 *enforceable* via compose
`deploy.resources.limits` rather than aspirational.

**Consequences.** Docker is required to develop. Ports shifted to 5434 because
the host already runs two other Postgres containers.

---

## D-003 — PostgreSQL is the only datastore
**Date:** 2026-08-29 · **Status:** accepted

**Context.** The system needs relational data, a graph of organizations, JSON
evidence, full-text/fuzzy search, and a job queue.

**Decision.** One PostgreSQL 17 instance. No Neo4j, no Elasticsearch, no Redis,
no separate object store.

**Reasoning.** The "graph" is shallow and bounded — organization to its domains,
people, identifiers, and a small set of inter-org edges. Recursive CTEs cover
every traversal V1 needs. `pg_trgm` covers fuzzy name matching and operator
search. JSONB covers semi-structured evidence. Each additional datastore would
cost 500 MB–2 GB of the 24 GB ceiling and add an operational failure mode, for
capability V1 does not need (spec §41, §42).

**Consequences.** If evidence volume outgrows one instance, the documented path
is partitioning then object storage for blobs — not a new database.

---

## D-004 — Job queue inside PostgreSQL (`SELECT … FOR UPDATE SKIP LOCKED`)
**Date:** 2026-08-29 · **Status:** accepted

**Context.** EDR-002/EDR-009 need an event-driven pipeline with priority
ordering, delayed retries and crash recovery.

**Options.** (a) Redis + a worker library. (b) RabbitMQ. (c) Postgres queue.

**Decision.** Postgres queue.

**Reasoning.** `SKIP LOCKED` gives atomic multi-consumer claim with priority
ordering natively. Decisively, it lets a job be **enqueued in the same
transaction as the data change that caused it** — so evidence and the follow-up
work it triggers can never diverge. With a broker, that is a distributed
transaction problem solved with an outbox table, which is strictly more code
than just using the table as the queue. Also: zero extra RAM, zero extra
process, one thing to back up.

**Consequences.** Throughput ceiling is roughly thousands of jobs/second, far
above the ~2 jobs/second implied by 50k organizations/month. Revisit only if
measurement shows queue contention.

---

## D-005 — ATS boards are the primary discovery source; registries are not
**Date:** 2026-08-29 · **Status:** accepted

**Context.** ICP is global (US, UK, FR, AU, CH, CA…). The obvious free sources
are government company registries.

**Decision.** Primary discovery = ATS/career boards (Greenhouse, Lever, Ashby,
Workable, SmartRecruiters, Recruitee). Registries are demoted to identity and
buyer enrichment.

**Reasoning.** The platform's output must be **domain-resolvable** organizations.
Registries return legal name, registration number and a postal address — but
almost never a website, so a registry-first pipeline would need a costly
name→domain guessing step with a high false-positive rate, and false domain
attribution poisons entity resolution. ATS boards return the organization, its
domain (the board is on or links to it), a hiring signal (a buying trigger),
size hints and tech stack — free, structured, global, in one request.

Registries remain extremely valuable for what they *are* good at: strong
identifiers for entity resolution, and **free officer/director data**
(Companies House officers, SEC EDGAR, BODACC dirigeants) which is Tier-1 buyer
data at zero cost.

**Consequences.** Slice 1 targets an ATS adapter. Registry adapters land later
and attach to organizations discovered by ATS, rather than creating them.

---

## D-006 — VARCHAR + CHECK instead of native PostgreSQL ENUM
**Date:** 2026-08-29 · **Status:** accepted

**Decision.** All controlled vocabularies use `Enum(..., native_enum=False)`.

**Reasoning.** The vocabularies (source kinds, job types, statuses) will grow as
adapters are added. Altering a native enum requires a migration that cannot run
inside a transaction; a CHECK constraint is an ordinary transactional DDL.

**Consequences.** Slightly larger on-disk representation. Irrelevant at this
scale.

---

## D-007 — Merges are soft, logged, and reversible
**Date:** 2026-08-29 · **Status:** accepted

**Context.** Spec §23: a false merge is a serious defect, worse than an
unresolved duplicate.

**Decision.** A merge sets the loser to `status = merged` with `merged_into_id`
pointing at the survivor, and writes a `merge_decisions` row recording the
score and every rule that fired. Rejections and borderline cases are logged
too. No row is ever deleted by entity resolution.

**Reasoning.** Provenance must survive the merge, and a merge decided by a rule
set that later proves wrong must be undoable without re-crawling. Logging the
near-misses is what makes threshold tuning possible with evidence instead of
guesswork.

**Consequences.** Queries over live organizations must filter
`status <> 'merged'`. Enforced in the repository layer, not left to callers.
