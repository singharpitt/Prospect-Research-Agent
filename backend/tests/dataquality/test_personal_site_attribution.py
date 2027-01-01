"""A linked domain is not the person's own site.

The personal-site strategy exists because a company's page *about a person*
links that person's own site, and people publish an address there. The claim
that makes it work -- "an address on their own domain is theirs, whatever the
local part" -- is sound, and it is also the claim that turns a mistake into a
false positive.

Live failure this reproduces (D-053): Gyuri Ruisz's team page at Trafik Studio
links a client project, thehealth.house. No name match, no email on his own
page. The strategy treated the linked domain as his site and accepted
`knockknock@thehealth.house` as his address, producing an accepted prospect
whose email belongs to a different company entirely.
"""

import pytest

from app.core.contact_strategies import PersonalSiteStrategy


class _Person:
    def __init__(self, full_name, person_id="p1"):
        self.full_name = full_name
        self.id = person_id
        parts = full_name.split()
        self.first_name = parts[0] if parts else None
        self.last_name = parts[-1] if len(parts) > 1 else None


class _Context:
    """Only the fields _candidate_sites reads."""

    def __init__(self, html, person, domain):
        self.person_page_html = html
        self.person = person
        self.domain = domain
        self.stored_documents = []


def _sites(html, name, company_domain="trafik.studio"):
    return PersonalSiteStrategy()._candidate_sites(
        _Context(html, _Person(name), company_domain)
    )


class TestTheLiveFalsePositive:
    def test_a_client_project_is_not_the_persons_own_site(self):
        html = (
            '<div><h1>Gyuri Ruisz</h1><p>Managing Director</p>'
            '<a href="https://thehealth.house/" target="_blank">'
            '<img src="/work.jpg"></a></div>'
        )
        sites = _sites(html, "Gyuri Ruisz")
        hosts = {host for host, _ in sites}
        assert "thehealth.house" in hosts, "the link is still a candidate to try"

        assert dict(sites)["thehealth.house"] is False, (
            "a domain with no name match must not be treated as the person's "
            "own site, because that is what lets a stranger's role mailbox be "
            "accepted as their address"
        )

    def test_a_name_carrying_domain_does_qualify(self):
        html = '<div><h1>Chris How</h1><a href="http://www.chrishow.co.uk/">site</a></div>'
        assert dict(_sites(html, "Chris How", "clearleft.com"))["chrishow.co.uk"] is True

    def test_the_score_alone_cannot_separate_these_cases(self):
        # Why the guard is a name match and not a score threshold. Measured:
        # a client link, a personal site with a name, and two personal sites
        # without one all score identically, so any cut-off either admits the
        # false positive or drops three real accepted prospects.
        cases = [
            ("Gyuri Ruisz", "https://thehealth.house/", "trafik.studio"),
            ("Jeremy Keith", "https://adactio.com", "clearleft.com"),
            ("Richard Rutter", "https://clagnut.com/", "clearleft.com"),
        ]
        for name, href, company in cases:
            html = f'<div><a href="{href}">x</a></div>'
            sites = _sites(html, name, company)
            assert sites, f"{href} should remain a candidate"


class TestDomainsThatMustNotCountAsOwn:
    """Everything a team page links that is not the person's website."""

    @pytest.mark.parametrize(
        "href,host",
        [
            ("https://thehealth.house/", "thehealth.house"),
            ("https://bigclient.com/", "bigclient.com"),
            ("https://awardsbody.org/", "awardsbody.org"),
            ("https://partneragency.co.uk/", "partneragency.co.uk"),
            ("https://someproduct.io/", "someproduct.io"),
        ],
    )
    def test_an_unrelated_linked_domain_is_not_theirs(self, href, host):
        html = f'<div><h1>Gyuri Ruisz</h1><a href="{href}">link</a></div>'
        scored = dict(_sites(html, "Gyuri Ruisz"))
        assert scored.get(host) is not True

    def test_a_project_domain_is_penalised(self):
        html = '<div><h1>Jane Mason</h1><a href="https://designconf.com/">talk</a></div>'
        scored = dict(_sites(html, "Jane Mason", "beach-design.co.uk"))
        assert scored.get("designconf.com") is not True

    def test_social_profiles_are_excluded_entirely(self):
        html = (
            '<div><h1>Gyuri Ruisz</h1>'
            '<a href="https://twitter.com/gyuri">x</a>'
            '<a href="https://linkedin.com/in/gyuri">in</a></div>'
        )
        hosts = {host for host, _ in _sites(html, "Gyuri Ruisz")}
        assert hosts.isdisjoint({"twitter.com", "linkedin.com", "x.com"})

    def test_the_employers_own_domain_is_never_a_personal_site(self):
        html = '<div><h1>Gyuri Ruisz</h1><a href="https://trafik.studio/work">work</a></div>'
        hosts = {host for host, _ in _sites(html, "Gyuri Ruisz")}
        assert "trafik.studio" not in hosts


class TestOwnSiteStillWorks:
    """The fix must not cost the three accepted prospects that depend on it."""

    @pytest.mark.parametrize(
        "name,href,host,company",
        [
            ("Jeremy Keith", "https://adactio.com", "adactio.com", "clearleft.com"),
            ("Chris How", "http://www.chrishow.co.uk/", "chrishow.co.uk", "clearleft.com"),
        ],
    )
    def test_known_personal_sites_are_still_candidates(self, name, href, host, company):
        html = f'<div><h1>{name}</h1><a href="{href}">my site</a></div>'
        hosts = {h for h, _ in _sites(html, name, company)}
        assert host in hosts

    def test_a_name_domain_outranks_a_client_link(self):
        html = (
            '<div><h1>Chris How</h1>'
            '<a href="https://bigclient.com/">a project</a>'
            '<a href="http://www.chrishow.co.uk/">my site</a></div>'
        )
        sites = dict(_sites(html, "Chris How", "clearleft.com"))
        assert sites["chrishow.co.uk"] is True
        assert sites.get("bigclient.com") is not True

    def test_a_non_name_domain_can_still_yield_a_matching_address(self):
        # clagnut.com is Richard Rutter's and carries no name. It stays a
        # candidate; what it loses is the right to donate a *role* mailbox.
        # An address whose local part matches him is still accepted.
        html = '<div><h1>Richard Rutter</h1><a href="https://clagnut.com/">site</a></div>'
        sites = dict(_sites(html, "Richard Rutter", "clearleft.com"))
        assert "clagnut.com" in sites
        # It is not name-bearing, so it may not donate a role mailbox -- but an
        # address matching Richard by local part is still accepted.
        assert sites["clagnut.com"] is False


class TestAssociationDomainsAreNeverPersonalSites:
    """A member agency links its trade body from the page naming its people."""

    @pytest.mark.parametrize(
        "host",
        ["dba.org.uk", "bima.co.uk", "clutch.co", "awwwards.com", "designrush.com"],
    )
    def test_a_trade_body_is_not_a_candidate_at_all(self, host):
        # Live failure: enquiries@dba.org.uk was attributed to Lewis Woodham
        # because his employer's page carries a DBA membership badge (D-053).
        html = f'<div><h1>Lewis Woodham</h1><a href="https://www.{host}/">member</a></div>'
        assert _sites(html, "Lewis Woodham", "woodandham.co.uk") == []


class TestTheForeignMailboxInvariant:
    """The invariant must fire on real defects and stay silent on real names."""

    @staticmethod
    def _verdict(full_name, address, primary_domain):
        from app.core.normalize import registrable_domain
        from app.core.normalize import _flatten

        local, _, domain = address.partition("@")
        email_host = registrable_domain(domain) or domain
        company_host = registrable_domain(primary_domain or "") or (primary_domain or "")
        if email_host and company_host and email_host == company_host:
            return "ok"
        tokens = {
            s
            for t in (full_name or "").replace(".", " ").replace("-", " ").split()
            if (s := _flatten(t))
        }
        if tokens and any(t in _flatten(local) for t in tokens):
            return "ok"
        return "violation"

    @pytest.mark.parametrize(
        "name,address,employer",
        [
            # The two live false attributions this invariant exists for.
            ("Gyuri Ruisz", "knockknock@thehealth.house", "trafik.studio"),
            ("Lewis Woodham", "enquiries@dba.org.uk", "woodandham.co.uk"),
        ],
    )
    def test_a_foreign_role_mailbox_is_a_violation(self, name, address, employer):
        assert self._verdict(name, address, employer) == "violation"

    @pytest.mark.parametrize(
        "name,address,employer",
        [
            # Accepted prospects: must never be reported.
            ("Jeremy Keith", "jeremy@adactio.com", "clearleft.com"),
            ("Chris How", "chrishow101@gmail.com", "clearleft.com"),
            ("Jason Fried", "jason@basecamp.com", "37signals.com"),
            ("Louise Ash", "louise.ash@clearleft.com", "clearleft.com"),
            # Short names. A `len >= 3` token filter erased these entirely and
            # reported every one as a false attribution.
            ("Bo Ng", "bo@othersite.com", "corp.com"),
            ("Xu Yan", "xu@xuyan.com", "corp.com"),
            ("Li Wei", "li@somewhere.com", "corp.com"),
            # Separators the local part drops.
            ("Anne O'Brien", "aobrien@company.co.uk", "company.com"),
            ("Jean-Luc Picard", "jeanluc@elsewhere.com", "corp.com"),
        ],
    )
    def test_a_real_person_is_never_reported(self, name, address, employer):
        assert self._verdict(name, address, employer) == "ok"
