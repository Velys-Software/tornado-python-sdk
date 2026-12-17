"""The client's retry lists follow the API's retry policy, code by code.

tests/fixtures/error_retry_policy.json is a copy of the API's file of the same
name; refresh it when the API publishes a new code.
"""

import json
from pathlib import Path

from tornado_sdk.client import _NEVER_RETRIED_CODES, _RETRIED_4XX_CODES, _RETRIED_5XX_CODES

POLICY = json.loads((Path(__file__).parent / "fixtures" / "error_retry_policy.json").read_text())


def test_never_retried_codes_follow_the_policy():
    expected = {
        p["error"]
        for p in POLICY
        if p["retry"] == "no" and any(s == 429 or s >= 500 for s in p["status"])
    }
    assert set(_NEVER_RETRIED_CODES) == expected


def test_retried_5xx_codes_follow_the_policy():
    expected = {
        p["error"]
        for p in POLICY
        if p["retry"] != "no" and any(s >= 500 for s in p["status"])
    }
    assert set(_RETRIED_5XX_CODES) == expected


def test_retried_4xx_codes_follow_the_policy():
    expected = {
        p["error"]
        for p in POLICY
        if p["retry"] != "no" and all(400 <= s < 500 and s != 429 for s in p["status"])
    }
    assert set(_RETRIED_4XX_CODES) == expected


def test_no_text_restates_the_retry_rules():
    """The rules live in ``_should_retry`` and ``_retry_delay``; a sentence that
    restates them ("429 and 5xx", "1s, 2s, 4s") goes stale when the policy moves."""
    root = Path(__file__).parent.parent
    stale = ("429 and 5xx", "429, 5xx", "(429)", "(5xx)", "1s, 2s, 4s")
    for path in [root / "README.md", *sorted((root / "tornado_sdk").glob("*.py"))]:
        text = path.read_text()
        for phrase in stale:
            assert phrase not in text, f"{path.name} restates the retry rules: {phrase!r}"


def test_the_readme_points_to_the_retry_policy_without_restating_it():
    """A new paraphrase of the rules would go stale like the old one: the README
    line is this one exactly."""
    readme = (Path(__file__).parent.parent / "README.md").read_text()
    line = next(l for l in readme.splitlines() if l.startswith("- **Auto-Retry**"))
    assert line == (
        "- **Auto-Retry** — Retries follow the API's "
        "[error retry policy](https://docs.tornadoapi.io/api-reference/errors)"
    )
