"""Guardrails on the generated Hostage Tape fixtures, so a future reseed
or edit can't quietly produce data that (a) fails the contract, (b) drifts
outside the spec's volume/window targets (section 9, section 16), or
(c) loses its synthetic marking and starts looking like real collection.
"""

import json
from datetime import date, timedelta
from pathlib import Path

from api.contracts import CompetitorObservation, Evidence, Recommendation

ROOT = Path(__file__).resolve().parent.parent
TODAY = date(2026, 9, 21)


def load(name):
    return json.loads((ROOT / "fixtures" / name).read_text())


def test_mock_input_validates_and_is_hostage_tape():
    rec = Recommendation.model_validate(load("mock_input.json"))
    assert rec.brand == "Hostage Tape"


def test_mock_evidence_validates_and_is_in_range():
    evidence = [Evidence.model_validate(e) for e in load("mock_evidence.json")]
    assert 5 <= len(evidence) <= 20
    assert all(e.source in ("synthetic_placeholder", "historical_case_synthetic") for e in evidence)


def test_mock_competitors_validate_and_total_in_spec_range():
    posts = [CompetitorObservation.model_validate(p) for p in load("mock_competitors.json")]
    assert 24 <= len(posts) <= 36, "spec section 9: 24-36 posts across the peer set"
    for p in posts:
        assert 8 <= sum(1 for x in posts if x.competitor == p.competitor) <= 12


def test_every_synthetic_record_is_unmistakably_marked():
    posts = [CompetitorObservation.model_validate(p) for p in load("mock_competitors.json")]
    for p in posts:
        assert p.source_type == "synthetic_placeholder"
        assert p.collection_confidence == 0.0
        assert p.source_url == "SYNTHETIC -- not yet collected"


def test_two_of_three_peers_have_computable_velocity_window_data():
    """somnifix and dream_recovery should have >=3 on-theme posts in both
    the recent (0-29 days back) and prior (30-59 days back) windows, so
    M7's velocity formula (spec section 10) can compute a real number."""
    posts = [CompetitorObservation.model_validate(p) for p in load("mock_competitors.json")]
    theme = "nasal_breathing"

    def window_counts(competitor):
        on_theme = [p for p in posts if p.competitor == competitor and p.theme == theme]
        recent = [p for p in on_theme if (TODAY - date.fromisoformat(p.posted_at)).days <= 29]
        prior = [p for p in on_theme if 30 <= (TODAY - date.fromisoformat(p.posted_at)).days <= 59]
        return len(recent), len(prior)

    for competitor in ("somnifix", "dream_recovery"):
        recent, prior = window_counts(competitor)
        assert recent >= 3 and prior >= 3, f"{competitor}: recent={recent} prior={prior}"


def test_one_of_three_peers_deliberately_lacks_velocity_data():
    """solid8_sleep should NOT meet the 3-per-window minimum in at least
    one window -- the spec calls this a feature (honest 'unavailable'),
    not a gap, so it must stay that way rather than accidentally getting
    enough posts to compute a number."""
    posts = [CompetitorObservation.model_validate(p) for p in load("mock_competitors.json")]
    theme = "nasal_breathing"
    on_theme = [p for p in posts if p.competitor == "solid8_sleep" and p.theme == theme]
    prior = [p for p in on_theme if 30 <= (TODAY - date.fromisoformat(p.posted_at)).days <= 59]
    assert len(prior) < 3
