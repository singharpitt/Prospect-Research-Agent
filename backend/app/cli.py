"""Operator command line.

    python -m app.cli seed          # install the default source catalogue
    python -m app.cli run <source>  # queue a discovery run
    python -m app.cli drain         # run queued jobs in the foreground
    python -m app.cli stats         # print a summary
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select

from app.db import session_scope
from app.jobq import claim, complete, enqueue, fail, queue_stats
from app.logging_setup import configure_logging, get_logger
from app.models.base import OrgStatus, SourceKind
from app.models.evidence import Source
from app.models.organization import Organization
from app.workers.registry import get_handler

log = get_logger(__name__)


# Seed board tokens, verified live against the Greenhouse API. Chosen for
# geographic spread across the ICP's target countries rather than for size.
GREENHOUSE_SEED_TOKENS = [
    # United States
    "stripe", "figma", "airbnb", "databricks", "gitlab", "dropbox",
    "reddit", "robinhood", "instacart", "asana",
    # United Kingdom
    "monzo",
    # France
    "doctolib",
    # Switzerland
    "scandit",
]

DEFAULT_SOURCES = [
    {
        "key": "greenhouse",
        "name": "Greenhouse job boards",
        "kind": SourceKind.ATS,
        "adapter": "ats.greenhouse",
        "base_url": "https://boards-api.greenhouse.io",
        # ATS boards are the company describing itself, so they are trusted
        # well above a scraped directory — but below a government registry,
        # which is why this is 0.8 rather than 0.95.
        "trust_score": 0.8,
        "trust_rationale": (
            "First-party: the company writes its own board. Reliable for name, "
            "locations and hiring activity. Not authoritative for legal identity."
        ),
        "config": {"board_tokens": GREENHOUSE_SEED_TOKENS},
    },
    {
        "key": "company_site",
        "name": "Company website",
        "kind": SourceKind.WEB_CRAWL,
        "adapter": "web.company_site",
        "base_url": None,
        # The company describing itself on its own site: authoritative for who
        # works there and what they do, but self-reported, so below a registry
        # and above a third-party directory.
        "trust_score": 0.85,
        "trust_rationale": (
            "First-party and current. Authoritative for leadership and contact "
            "details; self-reported, so not authoritative for legal identity."
        ),
        "config": {},
    },
]


def cmd_seed(args: argparse.Namespace) -> int:
    """Install or update the default source catalogue. Idempotent."""
    with session_scope() as session:
        created = 0
        updated = 0
        for spec in DEFAULT_SOURCES:
            existing = session.execute(
                select(Source).where(Source.key == spec["key"])
            ).scalar_one_or_none()

            if existing is None:
                session.add(Source(**spec))
                created += 1
                print(f"created source: {spec['key']}")
            else:
                # Refresh configuration but never reset measured statistics or
                # a trust score the platform has learned.
                existing.name = spec["name"]
                existing.base_url = spec["base_url"]
                if args.reset_config:
                    existing.config = spec["config"]
                    print(f"updated source config: {spec['key']}")
                updated += 1

        print(f"\n{created} created, {updated} already present")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    with session_scope() as session:
        source = session.execute(
            select(Source).where(Source.key == args.source)
        ).scalar_one_or_none()
        if source is None:
            available = [
                s.key for s in session.execute(select(Source)).scalars().all()
            ]
            print(f"unknown source '{args.source}'. available: {available}", file=sys.stderr)
            return 1

        job_id = enqueue(
            session, "source.discover", {"source_id": str(source.id)},
            priority=80.0, dedup_key=f"source.discover:{source.id}",
        )
        if job_id is None:
            print(f"a discovery run for '{args.source}' is already queued")
            return 0
        print(f"queued source.discover for '{args.source}' (job {job_id})")
    return 0


def cmd_drain(args: argparse.Namespace) -> int:
    """Run queued jobs in the foreground.

    Useful for a controlled first run where watching the pipeline matters more
    than throughput. The worker container does the same thing continuously.
    """
    processed = 0
    while processed < args.max_jobs:
        with session_scope() as session:
            jobs = claim(session, "cli", limit=1, lease_seconds=3600)
            if not jobs:
                break
            job_id = jobs[0].id
            job_type = jobs[0].job_type

        try:
            with session_scope() as session:
                job = session.get(type(jobs[0]), job_id)
                handler_fn = get_handler(job_type)
                if handler_fn is None:
                    raise RuntimeError(f"no handler for {job_type}")
                result = handler_fn(session, job)
            with session_scope() as session:
                complete(session, job_id, result if isinstance(result, dict) else None)
            print(f"  ok   {job_type}  {json.dumps(result, default=str)[:160]}")
        except Exception as exc:  # noqa: BLE001
            with session_scope() as session:
                fail(session, job_id, f"{type(exc).__name__}: {exc}")
            print(f"  FAIL {job_type}  {type(exc).__name__}: {str(exc)[:160]}", file=sys.stderr)

        processed += 1

    print(f"\nprocessed {processed} job(s)")
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    with session_scope() as session:
        print("Organizations by status")
        rows = session.execute(
            select(Organization.status, func.count(Organization.id))
            .group_by(Organization.status)
            .order_by(func.count(Organization.id).desc())
        ).all()
        if not rows:
            print("  (none yet)")
        for status, count in rows:
            print(f"  {str(status):<12} {count:>6}")

        print("\nQueue")
        stats = queue_stats(session)
        if not stats:
            print("  (empty)")
        for stat in stats:
            print(
                f"  {stat['job_type']:<28} pending={stat['pending']:<5} "
                f"running={stat['running']:<4} dead={stat['dead']}"
            )

        print("\nTop prospects by priority")
        top = session.execute(
            select(Organization)
            .where(Organization.status == OrgStatus.QUALIFIED)
            .order_by(Organization.priority_score.desc())
            .limit(10)
        ).scalars().all()
        if not top:
            print("  (none qualified yet)")
        for org in top:
            print(
                f"  {org.canonical_name[:34]:<34} "
                f"{(org.primary_domain or '-')[:28]:<28} "
                f"{org.country_code or '--':<3} icp={org.icp_score}"
            )
    return 0


def cmd_seed_domains(args: argparse.Namespace) -> int:
    """Point the pipeline at a list of domains an operator already has.

    The domains go through exactly the same stages as discovered ones — domain
    verification, ICP, buyer discovery, contact acquisition, acceptance — so a
    supplied lead earns its way to being a prospect on the same evidence.
    """
    domains: list[str] = []
    if args.file:
        domains += [
            line.strip()
            for line in open(args.file, encoding="utf-8")
            if line.strip() and not line.startswith("#")
        ]
    domains += args.domains or []
    domains = [d for d in dict.fromkeys(domains) if d]

    if not domains:
        print("no domains supplied", file=sys.stderr)
        return 1

    with session_scope() as session:
        source = session.execute(
            select(Source).where(Source.key == args.source_key)
        ).scalar_one_or_none()

        if source is None:
            source = Source(
                key=args.source_key,
                name=f"Operator domain list ({args.source_key})",
                kind=SourceKind.MANUAL,
                adapter="web.domain_list",
                # An operator asserting a domain is reliable about *which*
                # company they mean, and says nothing about the company itself.
                trust_score=0.75,
                trust_rationale="operator-supplied; the site remains the authority",
                config={"domains": domains},
            )
            session.add(source)
            print(f"created source '{args.source_key}' with {len(domains)} domain(s)")
        else:
            existing = list(source.config.get("domains") or [])
            merged = list(dict.fromkeys(existing + domains))
            source.config = {**(source.config or {}), "domains": merged}
            print(f"source '{args.source_key}' now holds {len(merged)} domain(s)")

        session.flush()
        job_id = enqueue(
            session, "source.discover", {"source_id": str(source.id)},
            priority=80.0, dedup_key=f"source.discover:{source.id}",
        )
        print("queued discovery" if job_id else "a discovery run is already queued")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    """Run the data-quality invariants against this database."""
    from app.ops.validate import render, validate

    with session_scope() as session:
        report = validate(session)
    print(render(report, as_json=args.json))
    # Non-zero on *any* violation. The module promises to "exit non-zero when
    # something is wrong", and exiting 0 below high contradicted that on real
    # findings: two live organizations claiming one primary domain is graded
    # medium and means the same company ships twice in every export.
    # --fail-on narrows it for a caller that genuinely wants to tolerate some.
    from app.ops.validate import SEVERITIES

    threshold = SEVERITIES.index(args.fail_on)
    if any(SEVERITIES.index(v.severity) <= threshold for v in report.violations):
        return 1
    return 0


def cmd_amplification(args: argparse.Namespace) -> int:
    """Report request amplification and fail when it exceeds the safe line."""
    from app.ops.amplification import MAX_SAFE_AMPLIFICATION, measure, worst_hosts

    with session_scope() as session:
        report = measure(session)
        worst = worst_hosts(session)

    if args.json:
        import json

        print(json.dumps(report.as_dict(), indent=2))
    else:
        d = report.as_dict()
        print(f"  distinct URLs        {d['distinct_urls']:>10,}")
        print(f"  recorded fetches     {d['recorded_fetches']:>10,}")
        print(f"  actual HTTP requests {d['http_requests']:>10,}")
        print(f"  requests avoided     {d['cache_hits']:>10,}  ({d['reuse_rate_pct']}% reuse)")
        print()
        print(f"  lifetime             {d['amplification_per_distinct_url']:>10.2f}x per distinct URL")
        print(f"                       {d['amplification_per_recorded_fetch']:>10.2f}x per recorded fetch")
        if d["window_is_unknown"]:
            print("  recent window          no snapshot yet - judging on lifetime")
        else:
            print(f"  recent window        {d['recent_amplification']:>10.2f}x "
                  f"({d['window_requests']:,} requests / {d['window_urls']:,} new URLs)")
        print(f"  safe limit           {MAX_SAFE_AMPLIFICATION:>10.2f}x")
        print()
        print("  worst hosts (requests / stored documents):")
        for host, reqs, docs, ratio in worst:
            shown = "inf" if ratio == float("inf") else f"{ratio:.1f}"
            print(f"    {host:<34}{reqs:>7,} / {docs:<5}  {shown:>8}x")
        print()
        measured = (d["amplification_per_distinct_url"] if d["window_is_unknown"]
                    else d["recent_amplification"])
        print("  \u2714 within the safe limit" if report.is_safe
              else f"  \u2718 AMPLIFICATION {measured}x EXCEEDS "
                   f"{MAX_SAFE_AMPLIFICATION}x - do not scale acquisition")

    return 0 if report.is_safe else 1


def cmd_intake(args: argparse.Namespace) -> int:
    """Report organizations entering the pipeline, per day and per source."""
    from app.ops.amplification import intake_rate

    with session_scope() as session:
        report = intake_rate(session, days=args.days)

    if args.json:
        import json

        print(json.dumps(report.as_dict(), indent=2))
        return 0

    print(f"  {report.total:,} organizations over {report.days_active} active "
          f"days  ({report.mean_per_day:.1f}/day)\n")
    print(f"  {'DAY':<14}{'NEW ORGANIZATIONS':>20}")
    print("  " + "-" * 34)
    for day, count in report.per_day:
        bar = "\u2588" * min(40, count // 5)
        print(f"  {day:<14}{count:>8}  {bar}")
    print()
    print(f"  {'SOURCE':<22}{'ORGS':>7}{'BUYERS':>8}{'ACCEPTED':>10}{'ACC/ORG':>9}")
    print("  " + "-" * 56)
    for source, orgs, buyers, accepted in report.per_source:
        rate = accepted / orgs if orgs else 0.0
        print(f"  {source:<22}{orgs:>7}{buyers:>8}{accepted:>10}{rate:>9.2f}")
    return 0


def cmd_coverage(args: argparse.Namespace) -> int:
    """Print field coverage over the buyer corpus."""
    from app.core.coverage import compute_coverage

    with session_scope() as session:
        report = compute_coverage(session).as_dict()

    total = report["total_buyers"]
    print(f"{total} buyers\n")
    print(f"  direct person contact {report['direct_person_contact_pct']}%"
          f"  |  company contact only {report['company_contact_only_pct']}%"
          f"  |  no contact {report['no_contact_pct']}%\n")
    print(f"  {'FIELD':<18}{'HAVE':>8}  {'COVERAGE':<24}{'OBS':>5}{'INF':>5}{'STALE':>6}")
    print("  " + "-" * 68)
    for entry in report["fields"]:
        bar = "\u2588" * int(22 * entry["coverage_pct"] / 100)
        print(f"  {entry['field']:<18}{entry['populated']:>4}/{total:<4}"
              f"{bar:<24}{entry['observed']:>5}{entry['inferred']:>5}{entry['stale']:>6}")
    print("\n  contactability:", report["contactability"])
    print("  prospect status:", report["prospect_status"])
    return 0


def cmd_backfill_surfaces(args: argparse.Namespace) -> int:
    """Mine every stored page for person surfaces. Spends no requests."""
    from app.core.surfaces import discover_from_stored, store_surfaces
    from app.models.base import BuyerTier
    from app.models.organization import Organization
    from app.models.person import Person, PersonSurface

    with session_scope() as session:
        buyers = session.execute(
            select(Person).where(Person.buyer_tier != BuyerTier.NON_BUYER)
        ).scalars().all()

        added = with_surface = 0
        rows: list[tuple[str, str, str, str, str]] = []
        for person in buyers:
            candidates = discover_from_stored(session, person)
            if not candidates:
                continue
            with_surface += 1
            added += store_surfaces(session, person, candidates, collector="stored_pages")
            organization = session.get(Organization, person.organization_id)
            for candidate in candidates:
                rows.append((
                    person.full_name,
                    organization.canonical_name if organization else "?",
                    candidate.kind,
                    candidate.domain,
                    candidate.matched_on,
                ))
        session.commit()

        total = session.execute(select(func.count(PersonSurface.id))).scalar_one()
        print(f"{len(buyers)} buyers examined, 0 network requests")
        print(f"{with_surface} have at least one surface; {added} new row(s); {total} stored\n")
        if args.detail and rows:
            print(f"{'PERSON':<24}{'ORG':<15}{'KIND':<22}{'DOMAIN':<28}WHY")
            print("-" * 122)
            for name, org, kind, domain, why in rows:
                print(f"{name[:23]:<24}{org[:14]:<15}{kind:<22}{domain[:27]:<28}{why[:44]}")
    return 0


def cmd_contact_gaps(args: argparse.Namespace) -> int:
    """Explain why each qualified buyer is unreachable."""
    from app.core.contact_diagnostics import diagnose_all, gap_distribution

    with session_scope() as session:
        diagnoses = diagnose_all(session, only_unreachable=not args.all)
        if not diagnoses:
            print("no buyers to diagnose")
            return 0

        print(f"{len(diagnoses)} buyer(s) examined\n")
        print(f"{'GAP':<32} {'N':>4}  {'SHARE':>6}  REMEDY")
        print("-" * 100)
        for row in gap_distribution(diagnoses):
            print(
                f"{row['gap']:<32} {row['count']:>4}  {row['share']:>6.0%}  {row['remedy']}"
            )

        if args.detail:
            print("\nPer buyer:\n")
            for d in sorted(diagnoses, key=lambda x: (x.gap.value, x.organization)):
                print(f"  [{d.gap.value}] {d.full_name} — {d.title} @ {d.organization}")
                print(f"      {d.detail}")
    return 0


def cmd_backup(args: argparse.Namespace) -> int:
    from app.ops.backup import (
        create_database_backup,
        create_evidence_backup,
        restore_and_verify,
    )

    with session_scope() as session:
        database = create_database_backup(session)
        print(f"database backup: {database.path} ({database.byte_size:,} bytes)")
        print(f"  sha256 {database.sha256}")

        if not args.database_only:
            evidence = create_evidence_backup(session)
            print(f"evidence backup: {evidence.path} ({evidence.byte_size:,} bytes)")

        if args.verify:
            print("\nverifying by restoring into a scratch database…")
            ok, message = restore_and_verify(session, database.record_id)
            print(("  VERIFIED: " if ok else "  FAILED:   ") + message)
            return 0 if ok else 1
        print("\nNot restore-verified. Run with --verify to prove it restores.")
    return 0


def cmd_restore_check(args: argparse.Namespace) -> int:
    """Prove that the most recent database backup actually restores."""
    from app.models.ops import BackupRecord
    from app.ops.backup import restore_and_verify

    with session_scope() as session:
        record = session.execute(
            select(BackupRecord)
            .where(
                BackupRecord.backup_type == "database",
                BackupRecord.status == "succeeded",
            )
            .order_by(BackupRecord.started_at.desc())
            .limit(1)
        ).scalar_one_or_none()

        if record is None:
            print("no successful database backup to verify", file=sys.stderr)
            return 1

        print(f"restoring {record.storage_path} into a scratch database…")
        ok, message = restore_and_verify(session, record.id)
        print(("VERIFIED: " if ok else "FAILED:   ") + message)
        return 0 if ok else 1


def cmd_suppress(args: argparse.Namespace) -> int:
    """Manage the do-not-contact list from the command line."""
    from app.core.suppression import (
        SuppressionError,
        add_suppression,
        list_suppressions,
        remove_suppression,
    )

    with session_scope() as session:
        if args.action == "list":
            rows = list_suppressions(session, args.type)
            if not rows:
                print("no suppressions")
                return 0
            for row in rows:
                reason = f"  ({row.reason})" if row.reason else ""
                print(f"{row.entry_type:<13} {row.value_normalized}{reason}")
            print(f"\n{len(rows)} suppression(s)")
            return 0

        if not args.type or not args.value:
            print("add/remove need --type and a value", file=sys.stderr)
            return 1

        try:
            if args.action == "add":
                entry = add_suppression(
                    session, args.type, args.value,
                    reason=args.reason, created_by="cli",
                )
                print(f"suppressed {entry.entry_type}: {entry.value_normalized}")
                return 0
            # remove
            removed = remove_suppression(session, args.type, args.value)
            print("removed" if removed else "no matching suppression")
            return 0 if removed else 1
        except SuppressionError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1


def cmd_brief(args: argparse.Namespace) -> int:
    """Inspect and create Briefs from the command line."""
    from app.core.brief import BriefValidationError, validate_brief_config
    from app.models.brief import Brief, BriefStatus

    with session_scope() as session:
        if args.action == "list":
            briefs = session.execute(
                select(Brief).order_by(Brief.created_at.desc())
            ).scalars().all()
            if not briefs:
                print("no briefs")
                return 0
            for b in briefs:
                geo = b.geography.get("country", "?")
                print(
                    f"{str(b.id)[:8]}  {b.status:<7} {b.name}  "
                    f"[{geo}] fields={','.join(b.wanted_fields)}"
                )
            print(f"\n{len(briefs)} brief(s)")
            return 0

        if args.action == "show":
            brief = session.get(Brief, uuid.UUID(args.id))
            if brief is None:
                print("no such brief", file=sys.stderr)
                return 1
            print(json.dumps({
                "id": str(brief.id), "name": brief.name, "status": str(brief.status),
                "geography": brief.geography, "target_roles": brief.target_roles,
                "company_filters": brief.company_filters,
                "wanted_fields": brief.wanted_fields,
                "field_strictness": brief.field_strictness,
                "company_limit": brief.company_limit,
                "budget_cap": float(brief.budget_cap),
                "icp_profile_key": brief.icp_profile_key,
                "size_is_hard_gate": brief.size_is_hard_gate,
            }, indent=2))
            return 0

        # add
        try:
            cfg = validate_brief_config(
                geography={
                    "country": args.country,
                    "regions": args.regions or ["all"],
                    "cities": args.cities or ["all"],
                },
                target_roles=args.roles or [],
                wanted_fields=args.fields,
                company_limit=args.limit,
                budget_cap=args.budget,
            )
        except BriefValidationError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1

        brief = Brief(name=args.name, status=BriefStatus.DRAFT)
        for key, value in cfg.items():
            setattr(brief, key, value)
        session.add(brief)
        session.flush()
        print(f"created brief {brief.id} ({brief.name})")
        return 0


def cmd_icp(args: argparse.Namespace) -> int:
    """Inspect stored ICP profiles."""
    from app.models.icp import IcpProfileRow

    with session_scope() as session:
        if args.action == "list":
            rows = session.execute(
                select(IcpProfileRow).order_by(IcpProfileRow.name)
            ).scalars().all()
            if not rows:
                print("no stored ICP profiles (the bundled default still applies)")
                return 0
            for r in rows:
                mark = " *default" if r.is_default else ""
                print(f"{r.key:<20} {r.name}{mark}")
            return 0

        # show
        row = session.execute(
            select(IcpProfileRow).where(IcpProfileRow.key == args.key)
        ).scalar_one_or_none()
        if row is None:
            print("no such profile", file=sys.stderr)
            return 1
        print(json.dumps(row.definition, indent=2))
        return 0


def cmd_tidy(args: argparse.Namespace) -> int:
    """Repair stored data. Without --yes, show the result and undo it."""
    from app.ops import tidy

    with session_scope() as session:
        merged = tidy.merge_duplicate_people(session)
        renamed, gone = tidy.repair_false_people(session)
        titles = tidy.shorten_titles(session)
        mailboxes = tidy.fix_shared_mailboxes(session)
        jobs = tidy.clear_dead_jobs(session)
        for label, rows in (
            ("people merged", merged), ("names repaired", renamed),
            ("false people deleted", gone), ("titles shortened", titles),
            ("shared addresses settled", mailboxes),
        ):
            print(f"{label}: {len(rows)}")
            for row in rows:
                print(f"  {row}")
        print(f"dead jobs cleared: {jobs}")
        if not args.yes:
            session.rollback()
            print("nothing was changed; run again with --yes")
    return 0


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    parser = argparse.ArgumentParser(prog="app.cli", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    seed = sub.add_parser("seed", help="install the default source catalogue")
    seed.add_argument(
        "--reset-config", action="store_true",
        help="overwrite existing source config with the bundled defaults",
    )
    seed.set_defaults(func=cmd_seed)

    run = sub.add_parser("run", help="queue a discovery run")
    run.add_argument("source", help="source key, e.g. greenhouse")
    run.set_defaults(func=cmd_run)

    drain = sub.add_parser("drain", help="run queued jobs in the foreground")
    drain.add_argument("--max-jobs", type=int, default=100)
    drain.set_defaults(func=cmd_drain)

    stats = sub.add_parser("stats", help="print a summary")
    stats.set_defaults(func=cmd_stats)

    seed_domains = sub.add_parser(
        "seed-domains", help="run the pipeline over a list of domains you already have"
    )
    seed_domains.add_argument("domains", nargs="*", help="domains, space separated")
    seed_domains.add_argument("--file", help="file with one domain per line")
    seed_domains.add_argument("--source-key", default="operator_list")
    seed_domains.set_defaults(func=cmd_seed_domains)

    gaps = sub.add_parser(
        "contact-gaps", help="explain why qualified buyers are unreachable"
    )
    gaps.add_argument("--all", action="store_true", help="include reachable buyers")
    gaps.add_argument("--detail", action="store_true", help="list every buyer")
    gaps.set_defaults(func=cmd_contact_gaps)

    val = sub.add_parser("validate", help="run data-quality invariants against the database")
    val.add_argument("--json", action="store_true", help="machine-readable output")
    val.add_argument(
        "--fail-on", default="low", choices=["critical", "high", "medium", "low"],
        help="exit non-zero at this severity or worse (default: any violation)",
    )
    val.set_defaults(func=cmd_validate)

    cov = sub.add_parser("coverage", help="field-level coverage over the buyer corpus")
    cov.set_defaults(func=cmd_coverage)

    intake = sub.add_parser(
        "intake", help="organizations entering the pipeline, per day and per source",
    )
    intake.add_argument("--days", type=int, default=14, help="lookback window")
    intake.add_argument("--json", action="store_true", help="machine-readable output")
    intake.set_defaults(func=cmd_intake)

    amp = sub.add_parser(
        "amplification",
        help="report request amplification; exits non-zero above the safe limit",
    )
    amp.add_argument("--json", action="store_true", help="machine-readable output")
    amp.set_defaults(func=cmd_amplification)

    surfaces = sub.add_parser(
        "backfill-surfaces",
        help="mine stored pages for public person surfaces (no network)",
    )
    surfaces.add_argument("--detail", action="store_true", help="list every surface found")
    surfaces.set_defaults(func=cmd_backfill_surfaces)

    backup = sub.add_parser("backup", help="back up the database and evidence store")
    backup.add_argument("--database-only", action="store_true")
    backup.add_argument(
        "--verify", action="store_true",
        help="restore into a scratch database to prove the backup works",
    )
    backup.set_defaults(func=cmd_backup)

    restore = sub.add_parser(
        "restore-check", help="prove the latest database backup restores"
    )
    restore.set_defaults(func=cmd_restore_check)

    suppress = sub.add_parser(
        "suppress", help="manage the do-not-contact list"
    )
    suppress.add_argument(
        "action", choices=["add", "remove", "list"], help="what to do"
    )
    suppress.add_argument(
        "value", nargs="?", help="address, domain, organization UUID or person name"
    )
    suppress.add_argument(
        "--type", choices=["email", "domain", "organization", "person"],
        help="entry type (required for add/remove; optional filter for list)",
    )
    suppress.add_argument("--reason", help="why this is suppressed")
    suppress.set_defaults(func=cmd_suppress)

    brief = sub.add_parser("brief", help="inspect and create Briefs")
    brief_sub = brief.add_subparsers(dest="action", required=True)
    brief_sub.add_parser("list", help="list all briefs")
    brief_show = brief_sub.add_parser("show", help="print one brief as JSON")
    brief_show.add_argument("id", help="brief UUID")
    brief_add = brief_sub.add_parser("add", help="create a brief")
    brief_add.add_argument("name", help="a label for the brief")
    brief_add.add_argument("--country", required=True, help="ISO alpha-2, e.g. IN")
    brief_add.add_argument("--regions", nargs="*", help="states/regions, or omit for all")
    brief_add.add_argument("--cities", nargs="*", help="cities, or omit for all")
    brief_add.add_argument("--roles", nargs="*", help="target titles/functions")
    brief_add.add_argument(
        "--fields", nargs="+", required=True,
        help="wanted fields: company_email phone linkedin_url socials "
             "person_email address booking_url",
    )
    brief_add.add_argument("--limit", type=int, default=50, help="company limit")
    brief_add.add_argument("--budget", type=float, default=0, help="spend cap (0 = free only)")
    brief.set_defaults(func=cmd_brief)

    tidy = sub.add_parser("tidy", help="repair duplicate people, false names and dead jobs")
    tidy.add_argument("--yes", action="store_true", help="write the changes")
    tidy.set_defaults(func=cmd_tidy)

    icp = sub.add_parser("icp", help="inspect stored ICP profiles")
    icp_sub = icp.add_subparsers(dest="action", required=True)
    icp_sub.add_parser("list", help="list stored ICP profiles")
    icp_show = icp_sub.add_parser("show", help="print one profile's definition")
    icp_show.add_argument("key", help="profile key, e.g. global_default")
    icp.set_defaults(func=cmd_icp)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
