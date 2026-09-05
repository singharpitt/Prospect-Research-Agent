"""Email extraction must not manufacture addresses by joining adjacent text.

Every fixture here is a real form observed on the DBA benchmark pages. The
extractor used to read straight across element boundaries because selectolax
joins descendant text with nothing between it, so a name in the cell above an
address became part of the local part and a name below became part of the
domain. The malformed strings failed validation later, so nothing invalid
shipped -- but a source whose value is per-person emails cannot rest on that,
and the correct address was sometimes lost with the wrong one.

The rule under test: an element boundary is a token boundary.
"""

from app.extraction.emails import extract_emails


class TestObservedWelding:
    """Exact strings the live benchmark produced, as negative assertions."""

    def test_name_above_an_address_does_not_join_the_local_part(self):
        html = (
            "<body><div>Managing Director</div>"
            "<div>roisin@dynamo.ie</div>"
            "<div>Siobhan Lavery</div></body>"
        )
        found = extract_emails(html)
        assert "roisin@dynamo.ie" in found
        assert "directorroisin@dynamo.ie" not in found
        assert "roisin@dynamo.iesiobhan" not in found

    def test_no_address_carries_a_neighbouring_word(self):
        html = (
            "<body><div>Chair/Founder</div><div>jamie@dynamo.ie</div>"
            "<div>Rory O'Rourke</div><div>rory@dynamo.ie</div>"
            "<div>Get in touch</div></body>"
        )
        found = extract_emails(html)
        assert found == {"jamie@dynamo.ie", "rory@dynamo.ie"}

    def test_digits_before_an_address_do_not_join_it(self):
        # Observed: "4533hello@bloom-london.comstay" -- a phone number's tail
        # welded to the front and the next word welded to the TLD.
        html = (
            "<body><span>+44 20 7946 4533</span>"
            "<span>hello@bloom-london.com</span>"
            "<span>Stay in touch</span></body>"
        )
        found = extract_emails(html)
        assert found == {"hello@bloom-london.com"}

    def test_a_welded_domain_is_not_emitted_even_though_it_would_fail_later(self):
        # "info@truth-design.co.uk" preceded by a postcode-like run.
        html = "<body><p>9780</p><p>info@truth-design.co.uk</p></body>"
        found = extract_emails(html)
        assert found == {"info@truth-design.co.uk"}
        assert not any(address.startswith("9780") for address in found)


class TestBoundariesThatMustSeparate:
    """Every adjacency the directory pages actually contain."""

    def test_table_cells(self):
        html = (
            "<table><tr><td>Heather Raftery</td>"
            "<td>heather@beach-design.co.uk</td></tr>"
            "<tr><td>Jane Mason</td><td>jane@beach-design.co.uk</td></tr></table>"
        )
        assert extract_emails(html) == {
            "heather@beach-design.co.uk",
            "jane@beach-design.co.uk",
        }

    def test_list_items(self):
        html = "<ul><li>Emma Fisher</li><li>emma.fisher@wardour.co.uk</li></ul>"
        assert extract_emails(html) == {"emma.fisher@wardour.co.uk"}

    def test_an_anchor_beside_bare_text(self):
        html = (
            '<div>Richard Taylor<a href="/bio">Founder &amp; CEO</a>'
            "<span>richard.taylor@brandon-consultants.com</span></div>"
        )
        assert "richard.taylor@brandon-consultants.com" in extract_emails(html)

    def test_punctuation_and_icons(self):
        html = (
            "<p>Email:</p><i class='icon'></i><p>anna.stanford@brandon-consultants.com</p>"
            "<p>.</p>"
        )
        assert "anna.stanford@brandon-consultants.com" in extract_emails(html)

    def test_line_breaks(self):
        html = "<div>Peter Campbell<br>Creative Founder<br>hello@chaosdesign.com</div>"
        assert extract_emails(html) == {"hello@chaosdesign.com"}

    def test_a_phone_number_immediately_before_an_address(self):
        html = "<span>02079464533</span><span>hi@greatergood-brands.com</span>"
        assert extract_emails(html) == {"hi@greatergood-brands.com"}

    def test_nested_inline_markup_inside_one_address(self):
        # The opposite risk: a separator must not split an address that is
        # genuinely one string broken by styling markup.
        html = "<p>info@<b>xfacta</b>.com</p>"
        found = extract_emails(html)
        assert "info@xfacta.com" not in found  # honest: we do not reassemble
        assert not any("@" in a and a.endswith(".com") and "xfacta" in a for a in found)


class TestPreservedBehaviour:
    """The fix must not cost anything that already worked."""

    def test_mailto_still_wins(self):
        html = '<a href="mailto:jane@beach-design.co.uk?subject=Hi">Email Jane</a>'
        assert extract_emails(html) == {"jane@beach-design.co.uk"}

    def test_a_visible_address_in_running_prose(self):
        html = "<p>Write to us at hello@dynamo.ie and we will reply.</p>"
        assert extract_emails(html) == {"hello@dynamo.ie"}

    def test_obfuscated_forms_still_decode(self):
        html = "<p>hello [at] chaosdesign [dot] com</p>"
        assert "hello@chaosdesign.com" in extract_emails(html)

    def test_entity_decoding_does_not_create_a_join(self):
        html = "<div>Director&nbsp;</div><div>siobhan@dynamo.ie</div>"
        found = extract_emails(html)
        assert found == {"siobhan@dynamo.ie"}

    def test_unparseable_markup_falls_back_without_welding(self):
        # No body element: the fallback path strips tags, and must replace them
        # with a separator rather than deleting them.
        html = "<div>Founder</div><div>rory@dynamo.ie</div"
        found = extract_emails(html)
        assert "rory@dynamo.ie" in found
        assert "founderrory@dynamo.ie" not in found

    def test_restrict_to_domain_still_applies(self):
        html = "<p>a@dynamo.ie</p><p>b@elsewhere.com</p>"
        assert extract_emails(html, restrict_to_domain="dynamo.ie") == {"a@dynamo.ie"}
