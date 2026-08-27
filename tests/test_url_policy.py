from __future__ import annotations

import unittest

from emby_broker.url_policy import (
    UrlPolicyError,
    compare_url_warnings,
    validate_https_url,
)


class UrlPolicyTests(unittest.TestCase):
    def test_reserved_https_url_is_accepted(self) -> None:
        validated = validate_https_url(
            "https://new.example.invalid:443", require_invalid=True
        )
        self.assertEqual(validated.hostname, "new.example.invalid")
        self.assertEqual(validated.port, 443)

    def test_fail_closed_cases(self) -> None:
        rejected = (
            "http://new.example.invalid",
            "https://user:pass@new.example.invalid",
            "https://new.example.invalid/?token=dummy",
            "https://new.example.invalid/?access-token=dummy",
            "https://new.example.invalid/#fragment",
            "https://new.example.invalid/\nInjected: yes",
            "https://new.example.invalid/\r\nInjected: yes",
            "https://new.example.invalid/%0d%0aInjected",
            "https://-bad.invalid",
            "https://bad..invalid",
            "https://new.example.invalid:99999",
        )
        for value in rejected:
            with self.subTest(value=value):
                with self.assertRaises(UrlPolicyError):
                    validate_https_url(value)

    def test_real_endpoint_is_rejected_in_p1(self) -> None:
        with self.assertRaises(UrlPolicyError):
            validate_https_url("https://emby.example.com:443", require_invalid=True)

    def test_non_sensitive_query_key_is_allowed(self) -> None:
        validate_https_url("https://new.example.invalid/?mode=demo", require_invalid=True)

    def test_change_warnings_are_categories_only(self) -> None:
        warnings = compare_url_warnings(
            "https://old.example.invalid:443",
            "https://new.other.invalid:8443",
        )
        self.assertIn("HOSTNAME_CHANGED", warnings)
        self.assertIn("REGISTRABLE_DOMAIN_APPEARS_CHANGED", warnings)
        self.assertIn("EXPLICIT_PORT_CHANGED", warnings)
        self.assertNotIn("new.other.invalid", repr(warnings))

    def test_raw_ip_is_warning_in_generic_policy(self) -> None:
        warnings = compare_url_warnings(
            "https://old.example.invalid:443", "https://192.0.2.10:443"
        )
        self.assertIn("DESTINATION_IS_RAW_IP", warnings)


if __name__ == "__main__":
    unittest.main()
