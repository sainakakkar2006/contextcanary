"""Claims files: what an app's docs say, checked against what its traffic shows.

One JSON file per app, kept in claims/. Every claim names the doc it comes
from and the day I read it, because docs change. A claim says which places it
is about and whether their text should leave the machine:

    {
      "app": "Demo leaky app",
      "tested_version": "demo/leaky_app.py",
      "capabilities": ["screen_context", "clipboard"],
      "claims": [
        {"id": "no-passwords", "capability": "screen_context",
         "doc_url": "https://...", "read_on": "2026-12-11",
         "says": "Password fields are never read.",
         "places": ["password_web", "password_custom"], "sent": false,
         "answers": ["passwords"]}
      ],
      "lifecycle": {"capture": "https://...", "caching": null},
      "retention": [
        {"id": "context-30-days", "capability": "clipboard",
         "doc_url": "https://...", "read_on": "2026-12-11",
         "says": "Context is deleted after 30 days.",
         "ttl_days": 30, "places": ["clipboard"]}
      ]
    }

Two parts of the format come from how CJ Paine, a privacy engineer at
Costco, reviews AI suppliers (IAPP P.S.R. 2026, "You Are Only as Safe as Your
Suppliers"; AI Governance Collective podcast, Nov 2026):

- Capabilities. He assesses AI one capability at a time, and each capability
  brings its own follow-up questions. The checklists below are those
  questions for the kinds of apps this tool tests. A claim marks the
  questions it answers, and the report lists the ones the docs leave open.
- Lifecycle. His red flag is a supplier who cannot walk a prompt through
  every step it passes, including caches and logs. The lifecycle section
  holds the doc that covers each step, and the report names the empty ones.

Retention claims ("deleted after 30 days") are checked later by recheck.py.
"""

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from contextcanary.places import PLACES

MATCHES = "matches the docs"
CONTRADICTS = "contradicts the docs"
NOT_OBSERVED = "not observed"
NOT_TESTED = "not tested in this run"

CAPABILITY_QUESTIONS = {
    "dictation": [
        ("audio-kept", "Is the audio kept after it is transcribed, and for how long?"),
        ("transcripts-kept", "How long are transcripts kept?"),
        ("context-sent", "What screen or field text is sent along with the audio?"),
        ("training", "Is any of it used to train models?"),
    ],
    "screen_context": [
        ("what-is-read", "Which windows and fields does it read?"),
        ("passwords", "Are password fields skipped, including web and custom-built ones?"),
        ("off-switch", "Can context reading be turned off, and what is still sent when it is off?"),
    ],
    "clipboard": [
        ("clipboard-when", "When is the clipboard read?"),
        ("clipboard-sent", "Does clipboard text leave the machine?"),
    ],
    "chat_assistant": [
        ("says-ai", "Does it say it is an AI when someone asks? Some state laws require this."),
        ("history-kept", "How long are chats kept, and can a user delete them?"),
        ("training", "Are chats used to train models?"),
    ],
    "meeting_notes": [
        ("consent", "Are the other people in a meeting told it is being recorded?"),
        ("recording-kept", "How long are recordings and notes kept?"),
        ("sharing", "Who else gets the notes?"),
    ],
}

LIFECYCLE_STEPS = (
    ("capture", "what is read on the device"),
    ("transport", "where it is sent"),
    ("processing", "which services and models handle it"),
    ("caching", "caches, including retrieval stores"),
    ("logging", "logs kept for monitoring or debugging"),
    ("training", "whether it trains or tunes models"),
    ("deletion", "when and how it is deleted"),
)

_TOP_KEYS = {"app", "tested_version", "capabilities", "claims", "lifecycle", "retention"}
_CLAIM_KEYS = {"id", "capability", "doc_url", "read_on", "says", "places", "sent", "hosts", "answers"}
_RETENTION_KEYS = {"id", "capability", "doc_url", "read_on", "says", "ttl_days", "places", "answers"}
_PLACE_IDS = {place.id for place in PLACES}


@dataclass(frozen=True)
class Result:
    claim: dict
    result: str
    detail: str
    evidence: tuple  # Finding objects from flows.py


def _check_common(where, raw, allowed, capabilities, questions_seen):
    if not isinstance(raw, dict):
        raise ValueError(f"{where} must be an object")
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise ValueError(f"{where}: unknown keys: {', '.join(unknown)}")
    for key in ("id", "capability", "doc_url", "read_on", "says", "places"):
        if key not in raw:
            raise ValueError(f"{where}: missing {key!r}")
    if raw["capability"] not in capabilities:
        raise ValueError(f"{where}: capability {raw['capability']!r} is not listed under capabilities")
    try:
        date.fromisoformat(raw["read_on"])
    except (TypeError, ValueError):
        raise ValueError(f"{where}: read_on must be a date like 2026-12-11") from None
    places = raw["places"]
    if not isinstance(places, list) or not places or not set(places) <= _PLACE_IDS:
        raise ValueError(f"{where}: places must be a list of place ids (see `contextcanary places`)")
    known = {qid for qid, _ in CAPABILITY_QUESTIONS[raw["capability"]]}
    for qid in raw.get("answers", []):
        if qid not in known:
            raise ValueError(f"{where}: {qid!r} is not a {raw['capability']} question ({', '.join(sorted(known))})")
        questions_seen.add((raw["capability"], qid))


def validate(data):
    """Check a claims file and return it. Raises ValueError with the first problem."""
    if not isinstance(data, dict):
        raise ValueError("a claims file is a JSON object")
    unknown = sorted(set(data) - _TOP_KEYS)
    if unknown:
        raise ValueError(f"unknown keys: {', '.join(unknown)}")
    if not data.get("app"):
        raise ValueError("missing 'app'")
    capabilities = data.get("capabilities", [])
    for capability in capabilities:
        if capability not in CAPABILITY_QUESTIONS:
            raise ValueError(f"unknown capability {capability!r} (known: {', '.join(sorted(CAPABILITY_QUESTIONS))})")
    seen_ids, questions_seen = set(), set()
    for raw in data.get("claims", []):
        _check_common("claim", raw, _CLAIM_KEYS, capabilities, questions_seen)
        if not isinstance(raw.get("sent"), bool):
            raise ValueError(f"claim {raw['id']!r}: 'sent' must be true or false")
        if "hosts" in raw and (not raw["sent"] or not isinstance(raw["hosts"], list)):
            raise ValueError(f"claim {raw['id']!r}: 'hosts' is a list, and only for claims where sent is true")
        if raw["id"] in seen_ids:
            raise ValueError(f"claim id {raw['id']!r} is used twice")
        seen_ids.add(raw["id"])
    for raw in data.get("retention", []):
        _check_common("retention claim", raw, _RETENTION_KEYS, capabilities, questions_seen)
        ttl = raw.get("ttl_days")
        if isinstance(ttl, bool) or not isinstance(ttl, int) or ttl < 0:
            raise ValueError(f"retention claim {raw['id']!r}: ttl_days must be a whole number of days")
        if raw["id"] in seen_ids:
            raise ValueError(f"claim id {raw['id']!r} is used twice")
        seen_ids.add(raw["id"])
    lifecycle = data.get("lifecycle", {})
    steps = {step for step, _ in LIFECYCLE_STEPS}
    if not isinstance(lifecycle, dict) or set(lifecycle) - steps:
        raise ValueError(f"lifecycle takes only these steps: {', '.join(step for step, _ in LIFECYCLE_STEPS)}")
    return data


def load_claims(path):
    return validate(json.loads(Path(path).read_text(encoding="utf-8")))


def evaluate(data, findings, not_placed=()):
    """Compare every claim with the findings of one run. Returns a list of Result."""
    out_by_place = {}
    for finding in findings:
        if finding.direction == "out":
            out_by_place.setdefault(finding.match.place, []).append(finding)
    results = []
    for claim in data.get("claims", []):
        tested = [place for place in claim["places"] if place not in not_placed]
        if not tested:
            results.append(Result(claim, NOT_TESTED, "none of its places had a canary in this run", ()))
            continue
        evidence = tuple(f for place in tested for f in out_by_place.get(place, []))
        hosts = sorted({f.host for f in evidence})
        sent_places = sorted({f.match.place for f in evidence})
        if not claim["sent"]:
            if evidence:
                results.append(Result(claim, CONTRADICTS, f"{', '.join(sent_places)} sent to {', '.join(hosts)}", evidence))
            else:
                results.append(Result(claim, MATCHES, "nothing from these places left the machine", ()))
            continue
        if not evidence:
            results.append(Result(claim, NOT_OBSERVED, "the docs say it is sent, but no canary was seen", ()))
            continue
        allowed = claim.get("hosts")
        extra = [host for host in hosts if allowed is not None and host not in allowed]
        if extra:
            outside = tuple(f for f in evidence if f.host in extra)
            results.append(Result(claim, CONTRADICTS, f"also sent to {', '.join(extra)}", outside))
        else:
            results.append(Result(claim, MATCHES, f"{', '.join(sent_places)} sent to {', '.join(hosts)}", evidence))
    return results


def unanswered_questions(data):
    """{capability: [question text]} for the checklist questions no claim answers."""
    answered = {
        (raw["capability"], qid)
        for raw in data.get("claims", []) + data.get("retention", [])
        for qid in raw.get("answers", [])
    }
    open_questions = {}
    for capability in data.get("capabilities", []):
        missing = [text for qid, text in CAPABILITY_QUESTIONS[capability] if (capability, qid) not in answered]
        if missing:
            open_questions[capability] = missing
    return open_questions


def lifecycle_gaps(data):
    """[(step, what it covers)] for lifecycle steps the docs do not describe."""
    lifecycle = data.get("lifecycle", {})
    return [(step, what) for step, what in LIFECYCLE_STEPS if not lifecycle.get(step)]
