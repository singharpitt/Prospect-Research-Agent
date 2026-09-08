"""The DBA member directory adapter -- mostly a test of what must NOT become
an organization.

Per the acquisition directive, every new source ships with negative attribution
tests. A directory page contains far more than its members: the association
itself, sponsors, award partners, the plugin vendor, social profiles, map links.
A page-wide link scan would turn each of those into a company, and a false
organization is worse than a missing one -- it consumes crawl budget, pollutes
entity resolution, and looks exactly like a real result.

Fixtures reproduce the DBA's real markup shape.
"""

import pytest

from app.sources.web.association_directory import DirectoryEntry, parse_directory


def _member(
    name="&Dave",
    website="https://www.anddave.co.uk",
    region="Greater London",
    email="hello@anddave.co.uk",
    phone="020 7490 5020",
):
    website_html = (
        f'<div class="directory-member-website-wrapper">'
        f'<a class="directory-member-website" href="{website}" target="_blank">'
        f"View website</a></div>"
        if website
        else ""
    )
    email_html = (
        f'<div class="directory-member-meta">'
        f'<a href="mailto:{email}" class="account-email">{email}</a></div>'
        if email
        else ""
    )
    phone_html = (
        f'<div class="directory-member-meta"><a href="tel:{phone}">{phone}</a></div>'
        if phone
        else ""
    )
    region_html = (
        f'<div class="directory-member-region">{region}</div>' if region else ""
    )
    return (
        f'<div class="directory-member"><div class="directory-member-content">'
        f'<div class="directory-member-header">'
        f'<h4 class="directory-member-name">{name}</h4>{region_html}</div>'
        f"{phone_html}{email_html}"
        f'<div class="directory-member-footer">{website_html}</div>'
        f"</div></div>"
    )


def _page(*members, extra=""):
    return (
        "<html><body>"
        '<header><a href="https://www.dba.org.uk/">DBA</a></header>'
        f"{extra}"
        f'<div class="directory-members">{"".join(members)}</div>'
        '<footer><a href="https://www.outseta.com/">Powered by Outseta</a>'
        '<a href="https://twitter.com/dba_uk">Follow us</a></footer>'
        "</body></html>"
    )


class TestReadingRealMembers:
    def test_one_member_yields_every_printed_field(self):
        entries = parse_directory(_page(_member()))
        assert len(entries) == 1
        entry = entries[0]
        assert entry.name == "&Dave"
        assert entry.registrable == "anddave.co.uk"
        assert entry.hostname == "www.anddave.co.uk"
        assert entry.region == "Greater London"
        assert entry.email == "hello@anddave.co.uk"
        assert entry.phone == "020 7490 5020"

    def test_several_members_are_all_read(self):
        page = _page(
            _member(),
            _member(name="2LK", website="https://2lk.com", email="hello@2lk.com"),
            _member(name="Pearlfisher", website="https://pearlfisher.com", email=None),
        )
        assert [e.name for e in parse_directory(page)] == ["&Dave", "2LK", "Pearlfisher"]

    def test_the_listed_host_survives_public_suffix_reduction(self):
        # "www.20.20.co.uk" reduces to "20.co.uk", which is a different party.
        # Verification must be offered the host the directory printed.
        page = _page(_member(name="20.20", website="https://www.20.20.co.uk"))
        entry = parse_directory(page)[0]
        assert entry.hostname == "www.20.20.co.uk"
        assert entry.registrable == "20.co.uk"


class TestThingsThatMustNotBecomeOrganizations:
    """The negative attribution suite."""

    def test_the_association_itself_is_not_a_member(self):
        entries = parse_directory(_page(_member()))
        hosts = {e.registrable for e in entries}
        assert "dba.org.uk" not in hosts

    def test_a_sponsor_outside_a_member_block_is_not_a_member(self):
        sponsor = (
            '<div class="sponsors"><h3>Our sponsors</h3>'
            '<a href="https://www.bigsponsor.com/">Big Sponsor Ltd</a></div>'
        )
        entries = parse_directory(_page(_member(), extra=sponsor))
        assert {e.registrable for e in entries} == {"anddave.co.uk"}

    def test_an_award_partner_is_not_a_member(self):
        awards = (
            '<section class="awards"><h2>Design Effectiveness Awards</h2>'
            '<a href="https://www.awardpartner.co.uk/">Award Partner</a></section>'
        )
        entries = parse_directory(_page(_member(), extra=awards))
        assert all(e.registrable != "awardpartner.co.uk" for e in entries)

    def test_the_directory_plugin_vendor_is_not_a_member(self):
        entries = parse_directory(_page(_member()))
        assert all(e.registrable != "outseta.com" for e in entries)

    def test_social_links_are_not_members(self):
        entries = parse_directory(_page(_member()))
        hosts = {e.registrable for e in entries}
        assert hosts.isdisjoint({"twitter.com", "x.com", "linkedin.com", "facebook.com"})

    def test_an_association_link_inside_a_member_block_is_not_that_members_site(self):
        # The block is a real member, but the only website link points at the
        # association. That is not the member's website, and inventing one is
        # exactly the attribution error this guards.
        page = _page(_member(name="Some Agency", website="https://www.dba.org.uk/members/x"))
        entry = parse_directory(page)[0]
        assert entry.name == "Some Agency"
        assert entry.registrable is None
        assert entry.website is None

    def test_a_maps_link_is_not_a_website(self):
        block = (
            '<div class="directory-member"><div class="directory-member-header">'
            '<h4 class="directory-member-name">Mapped Agency</h4></div>'
            '<a href="https://www.google.com/maps/search/?api=1&query=The Pavillion, SE1 0SW">'
            "map</a></div>"
        )
        entries = parse_directory(_page(block))
        assert entries[0].registrable is None
        assert entries[0].address == "The Pavillion, SE1 0SW"

    def test_a_block_with_no_name_is_skipped_not_invented(self):
        block = (
            '<div class="directory-member"><div class="directory-member-footer">'
            '<a class="directory-member-website" href="https://www.nameless.co.uk">'
            "View website</a></div></div>"
        )
        assert parse_directory(_page(block)) == []


class TestFailingSafely:
    def test_empty_html_yields_nothing(self):
        assert parse_directory("") == []

    def test_a_page_with_no_member_markup_yields_nothing(self):
        assert parse_directory("<html><body><p>Nothing here</p></body></html>") == []

    def test_changed_markup_yields_nothing_rather_than_guessing(self):
        # If the association restyles its directory this must fail loudly as a
        # zero rather than degrade into scraping every link on the page.
        page = (
            "<html><body><div class='member-card'>"
            "<h4>An Agency</h4><a href='https://agency.co.uk'>site</a>"
            "</div></body></html>"
        )
        assert parse_directory(page) == []

    def test_a_member_without_a_website_is_read_but_unresolvable(self):
        entry = parse_directory(_page(_member(website=None)))[0]
        assert entry.name == "&Dave"
        assert entry.registrable is None

    def test_a_member_without_contact_details_still_parses(self):
        entry = parse_directory(_page(_member(email=None, phone=None)))[0]
        assert entry.email is None
        assert entry.phone is None
        assert entry.registrable == "anddave.co.uk"


class TestContactSeparation:
    def test_a_directory_email_is_a_company_mailbox(self):
        # The directory prints a switchboard address. Nothing here names a
        # person, and the adapter must record it as an organization attribute.
        entry = parse_directory(_page(_member(email="hello@anddave.co.uk")))[0]
        assert entry.email == "hello@anddave.co.uk"

    @pytest.mark.parametrize(
        "address",
        ["hello@agency.co.uk", "info@agency.co.uk", "studio@agency.co.uk"],
    )
    def test_role_mailboxes_are_the_normal_case(self, address):
        entry = parse_directory(_page(_member(email=address)))[0]
        assert entry.email == address


class TestBoundedCohortSelection:
    """Phase 4: the 50 must be chosen deterministically and without bias."""

    def test_selection_is_stable_across_runs(self):
        from app.sources.web.association_directory import AssociationDirectoryAdapter

        rank = AssociationDirectoryAdapter._selection_rank
        assert rank("anddave.co.uk") == rank("anddave.co.uk")

    def test_selection_does_not_follow_directory_order(self):
        # Directories are alphabetical. Taking the first N would select every
        # agency whose name starts with a symbol or digit -- a cohort sharing a
        # naming convention rather than a random sample.
        from app.sources.web.association_directory import AssociationDirectoryAdapter

        rank = AssociationDirectoryAdapter._selection_rank
        domains = ["aaa.co.uk", "bbb.co.uk", "ccc.co.uk", "ddd.co.uk"]
        assert sorted(domains, key=rank) != domains

    def test_selection_depends_only_on_the_domain(self):
        # Not on region, contact details, or anything that could correlate with
        # whether the agency publishes a team page.
        from app.sources.web.association_directory import AssociationDirectoryAdapter

        rank = AssociationDirectoryAdapter._selection_rank
        assert rank("agency.co.uk") == rank("agency.co.uk")
        assert rank("agency.co.uk") != rank("other.co.uk")


class TestIncrementalIntake:
    """Continuous intake, not a manually rerun pilot (D-092).

    The audit measured `source.discover` running 3 times in 7.25 days while
    `dba_directory` held 557 unprocessed records behind `limit: 50`. These
    tests cover the cursor that turns the limit into a per-run ramp budget.
    """

    @staticmethod
    def _adapter(config):
        from types import SimpleNamespace

        from app.sources.web.association_directory import AssociationDirectoryAdapter

        source = SimpleNamespace(config=dict(config), id=None, key="dba_directory")
        adapter = AssociationDirectoryAdapter.__new__(AssociationDirectoryAdapter)
        adapter.source = source
        adapter.config = dict(config)
        return adapter

    def test_cursor_defaults_to_the_start(self):
        assert self._adapter({}).cursor == 0

    def test_cursor_is_read_from_config(self):
        assert self._adapter({"cursor": 250}).cursor == 250

    def test_a_corrupt_cursor_does_not_crash_intake(self):
        assert self._adapter({"cursor": "nonsense"}).cursor == 0
        assert self._adapter({"cursor": -5}).cursor == 0

    def test_advancing_persists_to_the_source_row(self):
        adapter = self._adapter({"limit": 50})
        adapter.advance_cursor(50, total=607)

        assert adapter.source.config["cursor"] == 50
        assert adapter.source.config["backlog_total"] == 607
        # Existing configuration must survive the write.
        assert adapter.source.config["limit"] == 50

    def test_advancing_replaces_the_dict_so_jsonb_notices(self):
        """SQLAlchemy does not track in-place mutation of a JSONB value.

        Updating the dict in place would look like a no-op to the unit of work
        and the cursor would silently never move -- intake would restart from
        zero on every run while appearing to advance.
        """
        adapter = self._adapter({"limit": 50})
        before = adapter.source.config
        adapter.advance_cursor(100)
        assert adapter.source.config is not before

    def test_the_ramp_is_a_window_not_a_prefix(self):
        """A raised limit must reach the backlog, not re-walk the first N."""
        adapter = self._adapter({"limit": 50, "cursor": 50})
        assert adapter.cursor == 50
        assert adapter.limit == 50


class TestCursorSurvivesMembershipChange:
    """A positional cursor silently skips members when the directory changes.

    The order is sha256(domain) — stable per domain, but the cursor is an INDEX
    into the filtered list. Remove one member whose hash sorts early and every
    later member shifts down one position: a cursor of N now points one past
    where it did, and exactly one member is never ingested (L-36).
    """

    @staticmethod
    def _ranked(domains):
        from app.sources.web.association_directory import AssociationDirectoryAdapter

        return sorted(domains, key=AssociationDirectoryAdapter._selection_rank)

    def test_removing_an_early_member_skips_a_later_one(self):
        """The concrete failure, before any fix."""
        domains = [f"agency{i}.co.uk" for i in range(12)]
        first_run = self._ranked(domains)
        processed = first_run[:5]

        # The directory drops a member that sorted inside the processed prefix.
        remaining = [d for d in domains if d != processed[1]]
        second_run = self._ranked(remaining)

        # A positional resume at 5 skips the member now sitting at index 4.
        positional = second_run[5:]
        skipped = [d for d in second_run[:5] if d not in processed]

        assert skipped, "this fixture must actually produce a skip"
        assert skipped[0] not in positional, (
            "a positional cursor never yields the shifted member"
        )

    def test_a_content_cursor_resumes_after_the_last_processed_domain(self):
        from app.sources.web.association_directory import AssociationDirectoryAdapter

        rank = AssociationDirectoryAdapter._selection_rank
        domains = [f"agency{i}.co.uk" for i in range(12)]
        first_run = self._ranked(domains)
        last_processed = first_run[4]

        remaining = [d for d in domains if d != first_run[1]]
        second_run = self._ranked(remaining)

        resumed = [d for d in second_run if rank(d) > rank(last_processed)]
        skipped = [
            d for d in second_run
            if d not in first_run[:5] and d not in resumed
        ]

        assert skipped == [], "a content cursor must not skip a shifted member"


class TestResumeThroughTheRealAdapter:
    """End-to-end: drive discover() twice across a membership change (D-096).

    The ranking tests above cover the ordering helper. This drives the adapter
    itself, because the defect lives in how discover() resumes, not in how it
    sorts.
    """

    @staticmethod
    def _adapter(session, domains, config):
        from types import SimpleNamespace
        from unittest.mock import patch

        from app.acquisition.http import FetchResult
        from app.sources.web.association_directory import AssociationDirectoryAdapter

        html = _page(*[
            _member(name=d.split(".")[0], website=f"https://{d}", email=f"hello@{d}")
            for d in domains
        ])
        source = SimpleNamespace(
            config=dict(config), id=None, key="dba_directory", adapter="association_directory",
        )
        adapter = AssociationDirectoryAdapter.__new__(AssociationDirectoryAdapter)
        adapter.session = session
        adapter.source = source
        adapter.config = dict(config)
        from app.sources.base import DiscoveryResult

        adapter.result = DiscoveryResult()

        result = FetchResult(
            url="https://www.dba.org.uk/dba-directory/",
            final_url="https://www.dba.org.uk/dba-directory/",
            status_code=200, content=html.encode(), headers={},
            content_type="text/html", elapsed_ms=1.0, hostname="www.dba.org.uk",
        )
        return adapter, patch(
            "app.sources.web.association_directory.fetch", return_value=result
        )

    def test_no_member_is_skipped_when_the_directory_changes(self, db):
        domains = [f"agency{i}.co.uk" for i in range(12)]
        config = {
            "directory_url": "https://www.dba.org.uk/dba-directory/",
            "association_name": "DBA", "country_code": "GB", "limit": 5,
        }

        adapter, patcher = self._adapter(db, domains, config)
        with patcher:
            first = [c.external_id for c in adapter.discover()]
        db.commit()
        assert len(first) == 5

        carried = dict(adapter.source.config)
        assert carried.get("cursor_mark"), "a content mark must be persisted"

        # The directory drops one already-processed member and gains none.
        remaining = [d for d in domains if d != first[1]]

        # Drain to exhaustion: the question is whether any member is skipped
        # forever, not whether one bounded run reaches everybody.
        seen = set(first)
        for _ in range(6):
            adapter2, patcher2 = self._adapter(db, remaining, {**config, **carried})
            with patcher2:
                batch = [c.external_id for c in adapter2.discover()]
            db.commit()
            carried = dict(adapter2.source.config)
            if not batch:
                break
            seen.update(batch)

        missing = [d for d in remaining if d not in seen]
        assert missing == [], f"membership change skipped {missing}"

    def test_an_exhausted_directory_yields_nothing(self, db):
        domains = [f"agency{i}.co.uk" for i in range(4)]
        config = {
            "directory_url": "https://www.dba.org.uk/dba-directory/",
            "association_name": "DBA", "country_code": "GB",
        }

        adapter, patcher = self._adapter(db, domains, config)
        with patcher:
            first = [c.external_id for c in adapter.discover()]
        db.commit()
        assert len(first) == 4

        adapter2, patcher2 = self._adapter(db, domains, dict(adapter.source.config))
        with patcher2:
            second = list(adapter2.discover())
        assert second == [], "an exhausted directory must not re-yield members"


class TestConfigurableSelectors:
    """A second association reuses this adapter by declaring its markup, not by
    forking the parser (D-099).

    Per the standing rule, a new source ships with negative attribution tests:
    the association's own site, its sponsors and its platform vendor must not
    become member organizations.
    """

    @staticmethod
    def _page(*members):
        return (
            "<html><body>"
            '<header><a href="https://members.example-assoc.org/">Assoc</a></header>'
            f'<ul class="mlist">{"".join(members)}</ul>'
            '<footer><a href="https://www.sponsor-corp.com/">Our sponsor</a>'
            '<a href="https://www.wix.com/">Built with Wix</a></footer>'
            "</body></html>"
        )

    @staticmethod
    def _member(name, site, region="Bavaria"):
        return (
            f'<li class="m"><span class="m-name">{name}</span>'
            f'<span class="m-region">{region}</span>'
            f'<a class="m-site" href="{site}">Website</a></li>'
        )

    SELECTORS = {
        "member": ".m", "name": ".m-name",
        "website": "a.m-site", "region": ".m-region",
    }

    def test_a_different_markup_parses_with_declared_selectors(self):
        html = self._page(
            self._member("Studio Nord", "https://studio-nord.de"),
            self._member("Werk Acht", "https://werk-acht.de", region="Hesse"),
        )
        entries = parse_directory(html, self.SELECTORS)

        assert [e.name for e in entries] == ["Studio Nord", "Werk Acht"]
        assert [e.registrable for e in entries] == ["studio-nord.de", "werk-acht.de"]
        assert entries[1].region == "Hesse"

    def test_the_default_selectors_still_read_the_dba(self):
        """Adding configurability must not change the existing source."""
        entries = parse_directory(_page(_member()))
        assert len(entries) == 1
        assert entries[0].registrable == "anddave.co.uk"

    def test_declared_selectors_do_not_match_the_dba_markup(self):
        """The selectors really are what select -- not incidental."""
        assert parse_directory(_page(_member()), self.SELECTORS) == []

    def test_the_footer_sponsor_never_becomes_a_member(self):
        entries = parse_directory(
            self._page(self._member("Studio Nord", "https://studio-nord.de")),
            self.SELECTORS,
        )
        domains = {e.registrable for e in entries}
        assert "sponsor-corp.com" not in domains
        assert "wix.com" not in domains

    def test_the_association_header_never_becomes_a_member(self):
        entries = parse_directory(
            self._page(self._member("Studio Nord", "https://studio-nord.de")),
            self.SELECTORS,
        )
        assert {e.registrable for e in entries} == {"studio-nord.de"}

    def test_a_block_without_a_name_is_skipped_not_invented(self):
        html = self._page('<li class="m"><a class="m-site" href="https://x.de">W</a></li>')
        assert parse_directory(html, self.SELECTORS) == []

    def test_partial_selectors_fall_back_per_key(self):
        """A directory that differs only in the block selector says only that."""
        html = (
            '<html><body><div class="wrap">'
            '<div class="member-card">'
            '<span class="directory-member-name">Studio Nord</span>'
            '<a class="directory-member-website" href="https://studio-nord.de">W</a>'
            "</div></div></body></html>"
        )
        entries = parse_directory(html, {"member": ".member-card"})
        assert [e.registrable for e in entries] == ["studio-nord.de"]
