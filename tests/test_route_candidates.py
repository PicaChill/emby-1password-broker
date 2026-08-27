from __future__ import annotations

import unittest

from emby_broker.route_candidates import (
    RouteCandidateMap,
    RouteLabelError,
    validate_route_label,
)


class RouteCandidateTests(unittest.TestCase):
    def test_dynamic_labels_are_normalized_and_validated(self) -> None:
        self.assertEqual(validate_route_label("  4837   优化线路  "), "4837 优化线路")
        for invalid in (
            "",
            "service_id",
            "username",
            "password",
            "bad.label",
            "bad[label]",
            "bad=label",
            "bad,label",
            "bad\\label",
            "bad＼label",
            "line\nbreak",
            "x" * 41,
            "到期时间",
            "服务器",
            "notesPlain",
            "NOTESPLAIN",
        ):
            with self.subTest(invalid=invalid):
                with self.assertRaises(RouteLabelError):
                    validate_route_label(invalid)

    def test_route_map_owns_label_and_url_ref_and_rejects_duplicates(self) -> None:
        routes = RouteCandidateMap()
        route_ref = routes.add(url_ref="URL_REF_1", label="  CF优选 ")
        self.assertEqual(route_ref, "ROUTE_REF_1")
        candidate = routes.get(route_ref)
        self.assertEqual(candidate.label, "CF优选")
        self.assertEqual(candidate.url_ref, "URL_REF_1")
        with self.assertRaises(RouteLabelError):
            routes.add(url_ref="URL_REF_2", label="CF优选")
        self.assertNotIn("URL_REF_1", str(routes.public_candidates()))


if __name__ == "__main__":
    unittest.main()
