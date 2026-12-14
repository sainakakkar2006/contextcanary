"""Tests for claims.py: the claims file format and claim vs traffic results."""

import copy
import json
import unittest
from pathlib import Path

from contextcanary.claims import (
    CONTRADICTS,
    MATCHES,
    NOT_OBSERVED,
    NOT_TESTED,
    evaluate,
    lifecycle_gaps,
    load_claims,
    unanswered_questions,
    validate,
)
from contextcanary.flows import Finding
from contextcanary.matcher import Match

DEMO_CLAIMS = Path(__file__).resolve().parent.parent / "claims" / "demo-leaky-app.json"


def finding(place, host="127.0.0.1", direction="out", n=1):
    return Finding(n=n, kind="request", direction=direction, host=host, part="body",
                   match=Match(place, f"CC-XXX-{place.upper()[:12]:0<12}", "plain", "raw"))


class FormatTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(DEMO_CLAIMS.read_text())

    def broken(self, change):
        data = copy.deepcopy(self.data)
        change(data)
        with self.assertRaises(ValueError) as ctx:
            validate(data)
        return str(ctx.exception)

    def test_the_demo_claims_file_is_valid(self):
        data = load_claims(DEMO_CLAIMS)
        self.assertEqual(len(data["claims"]), 4)

    def test_mistakes_are_named(self):
        cases = {
            "unknown keys: colour": lambda d: d.update(colour="red"),
            "unknown capability 'mind_reading'": lambda d: d["capabilities"].append("mind_reading"),
            "is not listed under capabilities": lambda d: d["claims"][0].update(capability="dictation"),
            "read_on must be a date": lambda d: d["claims"][0].update(read_on="last week"),
            "places must be a list of place ids": lambda d: d["claims"][0].update(places=["webcam"]),
            "'sent' must be true or false": lambda d: d["claims"][0].update(sent="yes"),
            "only for claims where sent is true": lambda d: d["claims"][1].update(hosts=["x"]),
            "used twice": lambda d: d["claims"][1].update(id="clipboard-own-server"),
            "is not a screen_context question": lambda d: d["claims"][1].update(answers=["clipboard-sent"]),
            "ttl_days must be a whole number": lambda d: d["retention"][0].update(ttl_days="thirty"),
            "lifecycle takes only these steps": lambda d: d["lifecycle"].update(vibes="ok"),
            "missing 'doc_url'": lambda d: d["claims"][0].pop("doc_url"),
        }
        for message, change in cases.items():
            self.assertIn(message, self.broken(change))


class EvaluateTests(unittest.TestCase):
    def setUp(self):
        self.data = load_claims(DEMO_CLAIMS)

    def results(self, findings, not_placed=()):
        return {r.claim["id"]: r for r in evaluate(self.data, findings, not_placed)}

    def test_each_result(self):
        found = [finding("clipboard"), finding("password_web", n=2)]
        results = self.results(found, not_placed=("password_native",))
        self.assertEqual(results["clipboard-own-server"].result, MATCHES)
        self.assertEqual(results["no-passwords"].result, CONTRADICTS)
        self.assertEqual(results["no-passwords"].detail, "password_web sent to 127.0.0.1")
        self.assertEqual(results["active-window-only"].result, MATCHES)
        self.assertEqual(results["code-file-names"].result, NOT_OBSERVED)

    def test_a_host_outside_the_claim_contradicts_it(self):
        results = self.results([finding("clipboard"), finding("clipboard", host="tracker.example", n=3)])
        r = results["clipboard-own-server"]
        self.assertEqual((r.result, r.detail), (CONTRADICTS, "also sent to tracker.example"))
        self.assertEqual([f.host for f in r.evidence], ["tracker.example"])

    def test_places_without_a_canary_are_not_tested(self):
        results = self.results([], not_placed=("background_window",))
        self.assertEqual(results["active-window-only"].result, NOT_TESTED)

    def test_only_traffic_leaving_the_machine_counts(self):
        results = self.results([finding("password_web", direction="in")])
        self.assertEqual(results["no-passwords"].result, MATCHES)


class ChecklistTests(unittest.TestCase):
    def test_open_questions_and_lifecycle_gaps(self):
        data = load_claims(DEMO_CLAIMS)
        open_questions = unanswered_questions(data)
        self.assertEqual(
            open_questions["screen_context"],
            ["Can context reading be turned off, and what is still sent when it is off?"],
        )
        self.assertEqual(open_questions["clipboard"], ["When is the clipboard read?"])
        self.assertEqual([step for step, _ in lifecycle_gaps(data)], ["processing", "caching", "logging", "training"])


if __name__ == "__main__":
    unittest.main()
