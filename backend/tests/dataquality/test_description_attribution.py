"""A company attribute may only come from a page the company published.

Second-hop pages -- a founder's personal site, a third-party write-up -- are
attached to the organization that led us to them, because that link is a real
and useful fact. They are not the company speaking about itself.

Selecting the *largest* attached document ignored that distinction and produced
two wrong descriptions on live data, each stored with provenance that read "the
company's own meta description" (D-050):

    Thoughtbot  <- Twitch's description   (twitch.tv, fetched second-hop)
    Clearleft   <- Adactio's description  (adactio.com, Jeremy Keith's own site)

Both are reproduced below as the primary regression cases.
"""

import pytest

from app.core.documents import company_hosts, distinct_documents, speaks_for_company
from app.core.evidence_store import store_synthetic_document
from app.core.org_enrichment import description_from_page
from app.models.organization import Domain, Organization


def _page(description: str) -> bytes:
    return (
        f'<html><head><meta name="description" content="{description}">'
        f"</head><body><p>hello</p></body></html>"
    ).encode()


@pytest.fixture
def org(db):
    organization = Organization(
        canonical_name="Thoughtbot",
        normalized_name="thoughtbot",
        name_block_key="thoughtbot",
        status="active",
        primary_domain="thoughtbot.com",
    )
    db.add(organization)
    db.flush()
    db.add(
        Domain(
            organization_id=organization.id,
            hostname="thoughtbot.com",
            registrable_domain="thoughtbot.com",
            status="verified",
            is_primary=True,
        )
    )
    db.flush()
    return organization


class TestTheLiveContaminationCases:
    def test_twitch_page_cannot_describe_thoughtbot(self, db, org):
        # The exact live failure: the foreign page is also the largest, which is
        # precisely why size-ordering picked it.
        store_synthetic_document(
            db,
            url="https://twitch.tv/",
            content=_page("Twitch is an interactive livestreaming service." + " x" * 4000),
            content_type="text/html",
            organization_id=org.id,
        )
        store_synthetic_document(
            db,
            url="https://thoughtbot.com/about",
            content=_page("We are a design and development consultancy."),
            content_type="text/html",
            organization_id=org.id,
        )
        db.flush()

        eligible = distinct_documents(db, org.id, limit=3, company_owned_only=True)

        assert [d.hostname for d in eligible] == ["thoughtbot.com"]
        assert not any("twitch" in (d.hostname or "") for d in eligible)

    def test_adactio_page_cannot_describe_clearleft(self, db):
        clearleft = Organization(
            canonical_name="Clearleft",
            normalized_name="clearleft",
            name_block_key="clearleft",
            status="active",
            primary_domain="clearleft.com",
        )
        db.add(clearleft)
        db.flush()
        db.add(
            Domain(
                organization_id=clearleft.id,
                hostname="clearleft.com",
                registrable_domain="clearleft.com",
                status="verified",
                is_primary=True,
            )
        )
        store_synthetic_document(
            db,
            url="https://adactio.com/",
            content=_page(
                "Adactio is the website of Jeremy Keith, a web developer living "
                "in Brighton." + " x" * 4000
            ),
            content_type="text/html",
            organization_id=clearleft.id,
        )
        store_synthetic_document(
            db,
            url="https://clearleft.com/about",
            content=_page("Clearleft is a design consultancy in Brighton."),
            content_type="text/html",
            organization_id=clearleft.id,
        )
        db.flush()

        eligible = distinct_documents(db, clearleft.id, limit=3, company_owned_only=True)
        hosts = {d.hostname for d in eligible}

        assert hosts == {"clearleft.com"}
        assert "adactio.com" not in hosts


class TestEligibility:
    def test_a_foreign_page_is_never_eligible(self, db, org):
        document = store_synthetic_document(
            db,
            url="https://twitch.tv/",
            content=_page("Someone else's words."),
            content_type="text/html",
            organization_id=org.id,
        )
        db.flush()
        assert speaks_for_company(document, company_hosts(db, org.id)) is False

    def test_the_companys_own_page_is_eligible(self, db, org):
        document = store_synthetic_document(
            db,
            url="https://thoughtbot.com/about",
            content=_page("Our own words."),
            content_type="text/html",
            organization_id=org.id,
        )
        db.flush()
        assert speaks_for_company(document, company_hosts(db, org.id)) is True

    def test_a_subdomain_of_the_company_is_eligible(self, db, org):
        document = store_synthetic_document(
            db,
            url="https://www.thoughtbot.com/about",
            content=_page("Our own words."),
            content_type="text/html",
            organization_id=org.id,
        )
        db.flush()
        assert speaks_for_company(document, company_hosts(db, org.id)) is True

    def test_a_second_registered_domain_is_eligible(self, db, org):
        # A company legitimately holds several domains; a Domain row is what
        # makes one the company's, not string similarity to its name.
        db.add(
            Domain(
                organization_id=org.id,
                hostname="thoughtbot.co.uk",
                registrable_domain="thoughtbot.co.uk",
                status="candidate",
                is_primary=False,
            )
        )
        document = store_synthetic_document(
            db,
            url="https://thoughtbot.co.uk/about",
            content=_page("Our UK site."),
            content_type="text/html",
            organization_id=org.id,
        )
        db.flush()
        assert speaks_for_company(document, company_hosts(db, org.id)) is True

    def test_an_organization_with_no_domain_accepts_nothing(self, db):
        unknown = Organization(
            canonical_name="Unknown",
            normalized_name="unknown",
            name_block_key="unknown",
            status="active",
        )
        db.add(unknown)
        db.flush()
        document = store_synthetic_document(
            db,
            url="https://somewhere.example/",
            content=_page("Anything at all."),
            content_type="text/html",
            organization_id=unknown.id,
        )
        db.flush()
        # Refusing is the point: with no known domain nothing can be shown to
        # belong to the company, and a guess is what caused the defect.
        assert speaks_for_company(document, company_hosts(db, unknown.id)) is False
        assert distinct_documents(db, unknown.id, limit=3, company_owned_only=True) == []


class TestExistingBehaviourIsPreserved:
    def test_a_legitimate_description_still_works(self, db, org):
        store_synthetic_document(
            db,
            url="https://thoughtbot.com/about",
            content=_page("We are a design and development consultancy."),
            content_type="text/html",
            organization_id=org.id,
        )
        db.flush()
        documents = distinct_documents(db, org.id, limit=3, company_owned_only=True)
        assert documents
        html = _page("We are a design and development consultancy.").decode()
        value = description_from_page(html, source_url=documents[0].url)
        assert value is not None
        assert value.value == "We are a design and development consultancy."

    def test_contact_discovery_still_sees_second_hop_pages(self, db, org):
        # The guard must not remove foreign pages from the contact waterfall:
        # following the second hop is exactly what it exists to do, and three of
        # the six accepted prospects were reached that way.
        store_synthetic_document(
            db,
            url="https://chrishow.co.uk/",
            content=_page("A personal site."),
            content_type="text/html",
            organization_id=org.id,
        )
        db.flush()
        unrestricted = distinct_documents(db, org.id, limit=10)
        assert any("chrishow" in (d.hostname or "") for d in unrestricted)

    def test_nothing_is_deleted(self, db, org):
        from sqlalchemy import func, select
        from app.models.evidence import RawDocument

        store_synthetic_document(
            db,
            url="https://twitch.tv/",
            content=_page("Foreign."),
            content_type="text/html",
            organization_id=org.id,
        )
        db.flush()
        distinct_documents(db, org.id, limit=3, company_owned_only=True)
        remaining = db.execute(
            select(func.count()).select_from(RawDocument).where(
                RawDocument.organization_id == org.id
            )
        ).scalar_one()
        assert remaining == 1


class TestProvenanceNamesItsSource:
    def test_the_detail_records_the_page_it_came_from(self):
        html = _page("We are a design consultancy.").decode()
        value = description_from_page(html, source_url="https://thoughtbot.com/about")
        assert value is not None
        assert "https://thoughtbot.com/about" in value.detail

    def test_no_unverifiable_ownership_claim_is_made(self):
        # The old text asserted "the company's own meta description" regardless
        # of whose page it was, which is what made the stored record a false
        # statement rather than merely a wrong value.
        html = _page("We are a design consultancy.").decode()
        value = description_from_page(html, source_url="https://twitch.tv/")
        assert value is not None
        assert "company's own" not in value.detail
