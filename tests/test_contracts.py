"""Every example in spec section 6 must validate against contracts.py.

This is the guard against the failure the spec calls out by name: an
earlier draft carried three different values for one engagement rate.
If these fail, the contract drifted from the document -- fix the code,
not the test, unless the team has re-agreed the contract together.
"""

import pytest
from pydantic import ValidationError

from api.contracts import CompetitorObservation, Evidence, Recommendation


def test_recommendation_example_validates():
    Recommendation.model_validate({
        "recommendation_id": "rec-001",
        "action": "Test satiety-focused messaging",
        "category": "functional nutrition",
        "brand": "<customer brand>",
        "hazra_score": 0.82,
        "signal": {"topic": "satiety", "trend_stage": "accelerating"},
    })


def test_plain_signal_evidence_validates_without_analog():
    ev = Evidence.model_validate({
        "evidence_id": "ev-042",
        "source": "crewasis_signal",
        "type": "consumer_discussion",
        "content": "Protein increasingly discussed as fullness, not performance",
        "observed_at": "2026-08-14",
        "relevance": 0.91,
    })
    assert ev.analog is None


def test_outcome_analog_evidence_validates_with_analog_block():
    ev = Evidence.model_validate({
        "evidence_id": "ev-107",
        "source": "historical_case",
        "type": "outcome_analog",
        "content": "Bar brand shifted claim from performance to fullness",
        "observed_at": "2025-03-01",
        "relevance": 0.86,
        "analog": {
            "category": "functional nutrition",
            "action": "messaging shift to satiety",
            "outcome": "qualitative_positive",
            "outcome_known": False,
            "comparability": 0.84,
        },
    })
    assert ev.analog is not None
    assert ev.analog.outcome_known is False


def test_competitor_observation_example_validates():
    obs = CompetitorObservation.model_validate({
        "competitor": "competitor_a",
        "platform": "instagram",
        "post_id": "12345",
        "theme": "satiety",
        "format": "short_video",
        "posted_at": "2026-08-30",
        "audience_size_observed_at_collection": 412000,
        "raw_engagement": {"likes": 32400, "comments": 1268, "shares": 940},
        "engagement_rate": 0.084,
        "collected_at": "2026-09-22",
        "source_type": "public_post",
        "source_url": "https://www.instagram.com/p/<shortcode>/",
        "collection_confidence": 0.95,
    })
    assert obs.raw_engagement.likes == 32400


def test_recommendation_rejects_out_of_range_hazra_score():
    with pytest.raises(ValidationError):
        Recommendation.model_validate({
            "recommendation_id": "rec-001",
            "action": "x",
            "category": "x",
            "brand": "x",
            "hazra_score": 1.5,
            "signal": {"topic": "x", "trend_stage": "accelerating"},
        })
