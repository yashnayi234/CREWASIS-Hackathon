"""M10: round-trip a signal and a post through SQLite and check the
provenance projection answers 'where did this number come from'."""

from api.collection import record_observation
from api.contracts import DecisionOutput, Evidence
from api.evidence_store import (
    connect,
    get_analysis_run,
    insert_analysis_run,
    insert_competitor_post,
    insert_signal,
    provenance_for_post,
    provenance_for_signal,
)

# Worked example from spec section 6.4, verbatim.
DECISION_OUTPUT_EXAMPLE = {
    "recommendation_id": "rec-001",
    "drivers": [],
    "durability": {"class": "medium_to_long", "score": 0.75},
    "simulation": {
        "expected": 0.107,
        "range_80": [0.008, 0.206],
        "downside": -0.020,
        "inputs": {
            "evidence_strength": 78, "audience_relevance": 0.72,
            "competitive_support": 0.81, "driver_durability": 0.75,
            "uncertainty": 0.30, "analog_count": 12,
        },
        "assumptions": ["max_plausible_lift = 0.20 for a messaging test"],
    },
    "opportunity": {"stage": "accelerating", "urgency": "high", "window": "near_term"},
    "competitor_evidence": {
        "peers_total": 3,
        "peers_positive": 2,
        "theme_velocity": [
            {"competitor": "competitor_a", "theme": "satiety",
             "velocity": 0.31, "basis": "3 recent posts vs 3 prior"},
            {"competitor": "competitor_b", "theme": "satiety",
             "velocity": 0.18, "basis": "3 recent posts vs 3 prior"},
            {"competitor": "competitor_c", "theme": "satiety",
             "velocity": None, "basis": "insufficient observations"},
        ],
        "patterns": [],
    },
    "confidence": {
        "evidence_strength": 78,
        "outcome_certainty": 61,
        "competitive_support": 78,
        "opportunity_confidence": 82,
        "verdict": "moderate_high",
    },
    "information_priority": {"question": "...", "level": "high"},
    "provenance": [],
}


def test_signal_provenance_round_trip(tmp_path):
    conn = connect(tmp_path / "evidence.db")
    ev = Evidence.model_validate({
        "evidence_id": "ev-042",
        "source": "crewasis_signal",
        "type": "consumer_discussion",
        "content": "Protein increasingly discussed as fullness, not performance",
        "observed_at": "2026-08-14",
        "relevance": 0.91,
    })
    insert_signal(conn, ev)
    prov = provenance_for_signal(conn, "ev-042")
    assert prov.source_id == "ev-042"
    assert prov.value == 0.91


def test_post_provenance_round_trip(tmp_path):
    conn = connect(tmp_path / "evidence.db")
    obs = record_observation(
        competitor="competitor_a", platform="instagram", post_id="12345",
        theme="satiety", format="short_video", posted_at="2026-08-30",
        audience_size_observed_at_collection=412000, likes=32400, comments=1268,
        shares=940, collected_at="2026-09-22",
        source_url="https://www.instagram.com/p/<shortcode>/", collection_confidence=0.95,
    )
    insert_competitor_post(conn, obs)
    prov = provenance_for_post(conn, "competitor_a", "instagram", "12345")
    assert round(prov.value, 3) == 0.084
    assert prov.source_url == "https://www.instagram.com/p/<shortcode>/"


def test_analysis_run_round_trip_with_decision_output_worked_example(tmp_path):
    """Spec section 6.4's DecisionOutput worked example must validate
    against the frozen contract AND survive a round trip through the
    analysis_runs table byte-for-byte. This is Engineer 2's output shape
    -- it's already frozen, so this test doesn't need to wait on their
    implementation to exist."""
    output = DecisionOutput.model_validate(DECISION_OUTPUT_EXAMPLE)
    assert output.confidence.verdict == "moderate_high"

    conn = connect(tmp_path / "evidence.db")
    insert_analysis_run(conn, run_id="run-001", recommendation_id="rec-001",
                         created_at="2026-09-21T12:00:00Z", output=output.model_dump())

    stored = get_analysis_run(conn, "run-001")
    round_tripped = DecisionOutput.model_validate(stored)
    assert round_tripped == output


def test_sync_db_with_real_records(tmp_path):
    from scripts.load_real_data_to_db import sync_db
    test_db = tmp_path / "test_evidence.db"
    sync_db(test_db)

    conn = connect(test_db)
    prov_signal = provenance_for_signal(conn, "ev-real-006")
    assert prov_signal.source_id == "ev-real-006"
    assert prov_signal.value == 0.94

    prov_post = provenance_for_post(conn, "somnifix", "tiktok", "7513226054262132010")
    assert prov_post.source == "somnifix"
    assert prov_post.platform == "tiktok"

