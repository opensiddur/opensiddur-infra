import json
import tempfile
import unittest
from pathlib import Path

from opensiddur_infra.settings_check import (
    MAX_PROBLEMS,
    describe,
    destinations,
    failure,
)

CATALOG = {
    "projects": [
        {"id": "synthetic-en", "title": "Synthetic Book", "language": "en"},
        {"id": "synthetic-de", "title": "Synthetisches Buch", "language": "de"},
    ],
    "feature_labels": {
        "features": {"opensiddur:paratext": {"include": {"label": "Prefaces"}}}
    },
}


def unresolved(urn="urn:x-opensiddur:test:front", carriers=("synthetic-en",), **extra):
    return {
        "severity": "error",
        "code": "unresolved-transclusion",
        "message": "processor wording",
        "fix": "processor fix",
        "urn": urn,
        "suggested_projects": list(carriers),
        "add_after": "synthetic",
        "leave_out": [],
        **extra,
    }


class DescribeTests(unittest.TestCase):
    def test_a_missing_source_is_named_by_its_catalog_title(self):
        described = describe(unresolved(), CATALOG)
        self.assertEqual(
            described["message"],
            "The book includes urn:x-opensiddur:test:front, which none of your text "
            "priorities provide. It is in “Synthetic Book” (en).",
        )
        self.assertEqual(
            described["fix"],
            "Add “Synthetic Book” (en) to Text priorities on the Sources tab.",
        )

    def test_several_carriers_are_offered_as_alternatives(self):
        described = describe(
            unresolved(carriers=("synthetic-de", "synthetic-en")), CATALOG
        )
        self.assertTrue(
            described["fix"].startswith(
                "Add one of “Synthetisches Buch” (de), “Synthetic Book” (en)"
            )
        )

    def test_a_project_missing_from_the_catalog_keeps_its_identifier(self):
        described = describe(unresolved(carriers=("unlisted",)), CATALOG)
        self.assertIn("Add unlisted to Text priorities", described["fix"])

    def test_leaving_it_out_uses_the_features_label(self):
        described = describe(
            unresolved(leave_out=["opensiddur:paratext/include"]), CATALOG
        )
        self.assertIn(
            "Or, to leave it out, set “Prefaces” in the paratext group to false on "
            "the Customs tab.",
            described["fix"],
        )

    def test_other_problems_keep_the_processors_words(self):
        problem = {
            "severity": "error",
            "code": "target-not-found",
            "message": "No project carries it.",
            "fix": None,
        }
        self.assertEqual(
            describe(problem, CATALOG),
            {"message": "No project carries it.", "fix": None},
        )


class FailureTests(unittest.TestCase):
    def report(self, problems):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "settings-check.json"
        path.write_text(json.dumps({"problems": problems}))
        return path

    def test_one_problem(self):
        exc = failure(self.report([unresolved()]), CATALOG)
        self.assertEqual(
            str(exc),
            "The book includes urn:x-opensiddur:test:front, which none of your text "
            "priorities provide. It is in “Synthetic Book” (en). Fix: Add “Synthetic "
            "Book” (en) to Text priorities on the Sources tab. The settings check found "
            "1 problem; it is listed in worker.log.",
        )
        self.assertEqual(len(exc.problems), 1)

    def test_several_problems_are_counted_and_warnings_left_to_the_log(self):
        problems = [
            unresolved(),
            unresolved(urn="urn:x-opensiddur:test:other"),
            {"severity": "warning", "code": "coarsened", "message": "w", "fix": None},
        ]
        exc = failure(self.report(problems), CATALOG)
        self.assertIn("…and 1 more.", str(exc))
        self.assertIn("found 2 problems; all are listed in worker.log.", str(exc))
        self.assertEqual(len(exc.problems), 2)

    def test_the_build_record_keeps_a_bounded_number(self):
        problems = [
            unresolved(urn=f"urn:x-opensiddur:test:{n}")
            for n in range(MAX_PROBLEMS + 5)
        ]
        exc = failure(self.report(problems), CATALOG)
        self.assertEqual(len(exc.problems), MAX_PROBLEMS)
        self.assertIn(f"found {MAX_PROBLEMS + 5} problems", str(exc))

    def test_an_unreadable_report_still_points_to_the_log(self):
        exc = failure(Path("/nonexistent/settings-check.json"), CATALOG)
        self.assertIn("worker.log", str(exc))
        self.assertEqual(exc.problems, [])


class DestinationTests(unittest.TestCase):
    def test_destinations_follow_the_formats(self):
        self.assertEqual(destinations("full", ["pdf"]), ["print"])
        self.assertEqual(destinations("full", ["html"]), ["electronic"])
        self.assertEqual(
            destinations("full", ["html", "pdf", "tex"]), ["electronic", "print"]
        )
        self.assertEqual(destinations("html", ["html"]), ["print"])
        self.assertEqual(destinations("pdf", ["pdf"]), ["print"])


if __name__ == "__main__":
    unittest.main()
