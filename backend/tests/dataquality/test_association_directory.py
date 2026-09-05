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
