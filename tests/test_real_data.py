"""Validation tests for collected real-world data in data/.

Ensures all real competitor observations and evidence records adhere strictly
to frozen contracts in api/contracts.py without fabricated or imputed values.
"""

import json
from pathlib import Path

from api.collection import compute_engagement_rate
from api.contracts import CompetitorObservation, Evidence

ROOT = Path(__file__).resolve().parent.parent


def test_real_competitor_posts_validate():
    path = ROOT / "data" / "competitor_posts.json"
    assert path.exists()
    records = json.loads(path.read_text())
    assert len(records) >= 9

    for raw in records:
        obs = CompetitorObservation.model_validate(raw)
        assert obs.source_url.startswith("https://")
        assert obs.collection_confidence > 0.0
        assert obs.audience_size_observed_at_collection > 0
        expected_rate = compute_engagement_rate(
            likes=obs.raw_engagement.likes,
            comments=obs.raw_engagement.comments,
            shares=obs.raw_engagement.shares,
            audience_size_observed_at_collection=obs.audience_size_observed_at_collection,
        )
        assert abs(obs.engagement_rate - expected_rate) < 1e-9


def test_real_evidence_records_validate():
    path = ROOT / "data" / "evidence.json"
    assert path.exists()
    records = json.loads(path.read_text())
    assert len(records) >= 11

    for raw in records:
        ev = Evidence.model_validate(raw)
        assert ev.evidence_id.startswith("ev-real-")
        assert len(ev.content) > 10
        assert 0.0 <= ev.relevance <= 1.0
