"""Security: CSV formula-injection guard and the LinkedIn URL validator."""

from __future__ import annotations

import pytest

from app.api.system import _csv_safe
from app.extraction.people import safe_profile_url

pytestmark = pytest.mark.security


class TestCsvInjection:
    @pytest.mark.parametrize("payload", ["=1+1", "+1", "-1", "@SUM(A1)", "=cmd|'/c calc'!A1"])
    def test_formula_cells_are_neutralised(self, payload):
        safe = _csv_safe(payload)
        assert safe.startswith("'")  # read as literal text by the spreadsheet

    @pytest.mark.parametrize("value", ["jane@acme.com", "Acme Corp", "+91 as text? no", ""])
    def test_ordinary_values_are_untouched(self, value):
        # Only the known formula lead characters are prefixed.
        if value and value[0] in "=+-@":
            pytest.skip("that is a formula lead char by definition")
        assert _csv_safe(value) == value


class TestLinkedInUrlValidator:
    def test_only_http_linkedin_profiles_pass(self):
        assert safe_profile_url("https://www.linkedin.com/in/jane-doe") is not None

    @pytest.mark.parametrize(
        "href",
        [
            "javascript:fetch('x')//linkedin.com/in/jane",  # script sink shaped like a profile
            "data:text/html;base64,xxx",
            "https://www.linkedin.com/company/acme",         # company page, not a person
            "https://notlinkedin.com/in/jane",               # look-alike host
            "https://evil.example/in/jane?x=linkedin.com",   # substring trick
            None,
        ],
    )
    def test_dangerous_or_wrong_urls_are_rejected(self, href):
        assert safe_profile_url(href) is None
