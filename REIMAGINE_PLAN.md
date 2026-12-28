# PRA v2 — Reimagine Plan

**Branch:** `reimagine`. **Goal:** turn PRA from a fixed-target pipeline into a
**brief-driven** prospect engine: the operator sets parameters and the system
digs out companies and the worth-having data for them (emails, phones,
LinkedIn URLs, socials), each value labelled verified / found / guessed with
its source.

## Locked decisions

- **Budget: ₹0 recurring.** No subscription. The spend cap is built but defaults
  to 0 (free paths only). Optional one-time hardware for hosting only.
  Consequence: verified work emails and direct phones (all subscription
  services) are out; guessed emails stay, labelled.
- **LinkedIn: URL only, never scrape LinkedIn.** URLs are found from the
  person's own site, portfolio, team pages and search results.
- **Security testing is on PRA only** (own system), never third-party sites. No
  attacks, no block-evasion. Proxies, if added, are for load-spreading on sites
  that allow crawling.
- **Briefs are re-runnable** (each run tracked), **reuse ICP profiles** for
  company scoring, and **size is a ranking preference, not a gate** by default.
- **UI** redesigned on the existing React/Vite stack.
- **ICP** profiles live in the database, editable in the UI (bundled default is
  the fallback).
- **Login** is a single-operator password → signed session cookie; the API
  bearer token stays for CLI/server use.
- Deploy target: Oracle Cloud Free Tier + Tailscale (private, ₹0, always-on).

## Phases

| Phase | What | State |
|---|---|---|
| 0 | Stabilise: fix the `Infinity` intake crash and the expired e2e test; add the suppression (do-not-contact) **write** path; doc drift | **done** |
| 1 (backend) | `Brief` + `BriefRun` model, `/api/briefs` CRUD, CLI, validation (geography "all" semantics) | **done** |
| ICP | Profiles in DB, `/api/icp/profiles` CRUD, scorer reads DB with fallback, startup seed | **done** |
| Login | Single-operator password, signed session cookie, token still accepted | **done** |
| UI | Redesign: Overview (funnel, yield, activity, coverage), Briefs, ICP editor, login screen, regrouped nav | **done** |
| 2 | **Brief execution**: pluggable search backend (null default / Brave behind a key); `brief.run` job; budget ledger spent against the cap | **done** |
| 3 | LinkedIn-URL finder via search (never scraping LinkedIn), opt-in, found-not-verified labelling | **done** |
| 4 | Per-brief CSV export (only wanted fields, each labelled verified/found/guessed) + optional opt-in proxy pool | **done** |
| 5 | Security test suite (`backend/tests/security/`) against PRA's own safeguards (SSRF, CSV injection, URL validator, auth) | **done** |
| 6 | Deploy: Oracle Cloud Free Tier + Tailscale, private | **next** |

## Notes for the next session

- `Brief.POST /run` returns **501** until Phase 2; the UI button reports that.
- `OPERATOR_PASSWORD` unset ⇒ no login screen, proxy injects the token (current
  dev behaviour). Set it ⇒ login required and the proxy stops injecting the
  token (see `frontend/vite.config.ts`).
- Every new table is additive; `test_schema_drift` guards model/migration match.
- Full suite stays green; it shares one Postgres test DB, so **do not run two
  pytest processes against it at once** (D-054).
EOF
