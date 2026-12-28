# Prospect Research Agent

A B2B prospect knowledge base that builds and maintains itself. It discovers
organizations, decides whether they fit a configurable ICP, resolves and
verifies their domains, finds the people inside them who can actually authorise
a purchase, and keeps the evidence for every one of those conclusions.

**It is not** a CRM, an outreach tool, a sequencer, or an employee directory.
Downstream systems consume its output through the API or a CSV export; the
platform runs independently of them.

---

## What makes it different

**Every value is defensible.** Nothing is stored without a row explaining where
it came from, which code extracted it, how confident that extraction was, and
when it was observed. Open any record in the UI and the right-hand panel shows
the reasoning, not a score.

**Source trust and evidence confidence are separate numbers.** "How reliable is
this source in general?" and "how sure are we about this particular
observation?" are different questions, and collapsing them makes both
untunable.

**It refuses to guess.** An ambiguous country is left empty rather than
inferred. A domain that resolves but whose page never mentions the company does
not become that company's domain. A catch-all mail domain is reported as
`accept_all`, never as `deliverable`.

**A false merge is treated as a serious defect.** Entity resolution has three
outcomes — merge, reject, and *park for human review* — and merges are soft and
reversible.

**₹0 recurring cost.** No paid API, dataset, proxy or subscription is a
dependency.

---

## Quick start

Requires Docker and Docker Compose. Nothing else — the host needs no Python,
Node or PostgreSQL.

```bash
git clone git@github.com:singharpitt/Prospect-Research-Agent.git
cd Prospect-Research-Agent

cp .env.example .env
# Generate real secrets — the template ships placeholders on purpose.
sed -i "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -hex 16)|" .env
sed -i "s|^API_TOKEN=.*|API_TOKEN=$(openssl rand -hex 32)|" .env
printf '\nDOCKER_UID=%s\nDOCKER_GID=%s\n' "$(id -u)" "$(id -g)" >> .env

docker compose up -d
docker compose run --rm api alembic upgrade head
docker compose run --rm api python -m app.cli seed
```

| Service | URL |
|---|---|
| Operator UI | http://localhost:5173 |
| API docs | http://localhost:8000/docs |
| Health | http://localhost:8000/health/ready |
| PostgreSQL | `localhost:5434` |

Then start discovery, either from the **Sources** page in the UI or:

```bash
docker compose run --rm api python -m app.cli run greenhouse
docker compose run --rm api python -m app.cli stats
```

The worker picks the job up and drives the rest of the pipeline itself.

---

## How it works

```
  source adapter          the company's own site
        │                          │
        ▼                          ▼
  source.discover ──► domain.verify ──► org.score_icp ──► buyer.discover ──► email.infer
        │                  │                 │                  │                │
        └──────────────────┴─────────────────┴──────────────────┴────────────────┘
                                       │
                              evidence + provenance
                                       │
                            PostgreSQL ─── API ─── UI / CSV
```

Each stage enqueues the next. Every handler is idempotent, so a crashed worker
replays safely.

**Discovery is signal-driven, not a crawl.** ATS job boards are the primary
source: free, global, and they yield the organization, its domain and a hiring
signal in one request. Government registries carry legal identity but almost
never a website, so they serve identity and director data rather than
discovery — see `DECISIONS.md` D-005.

**Buyers, not employees.** A person is stored only if their title implies
buying authority, and how many are collected depends on company size: in a
ten-person company the founder is the whole decision unit.

---

## Operating it

```bash
# Discovery
python -m app.cli seed                  # install the source catalogue
python -m app.cli run <source-key>       # queue a discovery run
python -m app.cli drain                  # run queued jobs in the foreground
python -m app.cli stats                  # summary

# Backup — see "Backups" below
python -m app.cli backup --verify
python -m app.cli restore-check
```

Prefix each with `docker compose run --rm api`.

### Configuring the ICP

`app/core/icp.py` holds the default profile: allowed countries and their
weights, exclusion patterns, and the weightings that rank whatever passes.
Company size is **not** a gate by default — it selects a buyer strategy, not
whether an organization is in scope (D-019 superseded the earlier 200-employee
ceiling, D-011). Set `max_employee_count` in a profile only to exclude large
organizations outright. Override the profile with a JSON file at
`/app/icp/profiles.json` without touching code.

Every score records its own reasoning, visible in the UI under *Why this score*.

### Crawl safety

The operator's own connection is the only egress, so the defaults are timid:
global concurrency 8, **one request per host at a time**, ≥1.5 s between
requests to the same host, robots.txt respected and cached, 5 MB response cap.

A 403 or 429 permanently doubles that host's interval and starts an exponential
cooldown; five consecutive refusals ban the host. The **Crawl health** page
shows this, and a banned host can be cleared once the cause is understood.

Every outbound request passes an SSRF guard that resolves the name, requires
every returned address to be publicly routable, and connects to that pinned
address — so a redirect into a private network cannot follow a check that
already passed.

---

## Backups

A backup that has never been restored is not a verified backup, so restoring is
a routine operation rather than an emergency procedure.

```bash
docker compose run --rm api python -m app.cli backup --verify
```

That dumps the database, archives the evidence store, hashes both, then
**restores the dump into a scratch database** and compares row counts against
the live one before recording `restore_verified_at`. A restore that "succeeds"
with half its rows missing fails this check.

A daily backup is enqueued automatically by the worker. `restore_verified_at`
is surfaced in the UI so it is visible when verification goes stale.

To restore for real:

```bash
docker compose run --rm api pg_restore \
  --host db --username pra --dbname pra --clean --if-exists --no-owner \
  /data/backups/db-<timestamp>.dump

tar -xf data/backups/evidence-<timestamp>.tar -C data/evidence/
```

---

## Testing

```bash
docker compose run --rm api pytest              # the full suite
docker compose run --rm api pytest -m network   # tests that hit the real internet
docker compose run --rm api pytest tests/dataquality   # the ones that matter most
```

Integration tests run against real PostgreSQL, never SQLite: the queue depends
on `FOR UPDATE SKIP LOCKED`, the schema on JSONB and partial unique indexes, and
entity resolution on `pg_trgm`. A SQLite stand-in would pass while testing none
of it.

Network tests are excluded by default and exist to catch the one thing mocks
cannot: an upstream API changing shape.

---

## Repository layout

```
backend/
  app/
    acquisition/   SSRF guard, IP-pinned fetcher, per-host politeness
    core/          normalisation, evidence, entity resolution, ICP, buyers, email
    extraction/    people, contact details, emails — all from stored documents
    sources/       source adapters (ATS boards today)
    workers/       the worker process and its job handlers
    api/           FastAPI routers
    ops/           backup, restore, verification
  tests/           unit · integration · dataquality
frontend/          React + Vite operator UI
```

## Project documents

| File | What it is for |
|---|---|
| `PROJECT_STATE.md` | Current state and next action — **read this first** |
| `PROPOSED_FLOW.md` | Scope, architecture, job flow, scaling path |
| `DECISIONS.md` | Material decisions with the reasoning behind them |
| `DEVELOPMENT_PROGRESS.md` | Per-feature status |
| `TESTING_PROGRESS.md` | Test coverage by category |

## Licence

MIT. See `LICENSE`.
