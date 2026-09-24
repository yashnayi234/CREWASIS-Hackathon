"""M5: a person performs the narrowing; this module only validates the
result -- 2 or 3 named peers, each with a stated reason."""

import json

import pytest

from api.peers import Peer, PeerCandidate, PeerCandidateSet, PeerConfig, load_peer_candidates, save_peer_candidates


def test_valid_peer_config():
    config = PeerConfig.model_validate({
        "category": "functional nutrition",
        "peers": [
            {"competitor": "competitor_a", "platform": "instagram", "audience_size": 412000, "reason": "similar audience size, same category"},
            {"competitor": "competitor_b", "platform": "instagram", "audience_size": 380000, "reason": "similar audience size, same category"},
        ],
    })
    config.validate_peer_count()


def test_rejects_fewer_than_two_peers():
    config = PeerConfig.model_validate({
        "category": "functional nutrition",
        "peers": [
            {"competitor": "competitor_a", "platform": "instagram", "audience_size": 412000, "reason": "x"},
        ],
    })
    with pytest.raises(ValueError):
        config.validate_peer_count()


# ---------------------------------------------------------------------------
# Peer.website_url backward compatibility
# ---------------------------------------------------------------------------

def test_peer_config_without_website_url_still_validates():
    """Regression test: existing peer_config.json fixtures on disk (e.g.
    projects/hostage-tape/fixtures/peer_config.json) were written before
    `website_url` existed on Peer. Adding a new optional field must not
    break parsing of that old, still-shipping shape."""
    old_shape_json = {
        "category": "functional nutrition",
        "peers": [
            {"competitor": "competitor_a", "platform": "instagram", "audience_size": 412000, "reason": "similar audience size, same category"},
            {"competitor": "competitor_b", "platform": "instagram", "audience_size": 380000, "reason": "similar audience size, same category"},
        ],
    }
    config = PeerConfig.model_validate(old_shape_json)
    config.validate_peer_count()
    assert all(p.website_url is None for p in config.peers)


def test_peer_accepts_optional_website_url():
    peer = Peer.model_validate({
        "competitor": "competitor_a",
        "platform": "instagram",
        "audience_size": 412000,
        "reason": "similar audience size, same category",
        "website_url": "https://competitor-a.example.com",
    })
    assert peer.website_url == "https://competitor-a.example.com"


# ---------------------------------------------------------------------------
# PeerCandidate / PeerCandidateSet models (Stage 2: assisted peer discovery)
# ---------------------------------------------------------------------------

def test_peer_candidate_defaults_confidence_and_allows_null_audience_size():
    candidate = PeerCandidate.model_validate({
        "competitor": "competitor_c",
        "platform": "tiktok",
        "reason": "similar follower count, adjacent category",
        "source": "websearch_agent",
    })
    # No audience size researched -- must stay None, never a manufactured 0.
    assert candidate.estimated_audience_size is None
    assert candidate.confidence == 0.7


def test_peer_candidate_reason_requires_min_length():
    with pytest.raises(ValueError):
        PeerCandidate.model_validate({
            "competitor": "competitor_c",
            "platform": "tiktok",
            "reason": "",
            "source": "websearch_agent",
        })


def test_peer_candidate_set_holds_a_list_of_candidates():
    candidate_set = PeerCandidateSet.model_validate({
        "category": "functional nutrition",
        "researched_at": "2026-09-22T00:00:00Z",
        "candidates": [
            {
                "competitor": "competitor_c",
                "platform": "tiktok",
                "estimated_audience_size": 95000,
                "reason": "similar follower count, adjacent category",
                "source": "websearch_agent",
                "confidence": 0.6,
            },
        ],
    })
    assert len(candidate_set.candidates) == 1
    assert candidate_set.candidates[0].estimated_audience_size == 95000


# ---------------------------------------------------------------------------
# load_peer_candidates / save_peer_candidates
# ---------------------------------------------------------------------------

def test_load_peer_candidates_returns_none_when_file_missing(tmp_path):
    """Proves the 'nothing researched yet' contract at the module level --
    a missing file is a legitimate, non-error state, not an exception."""
    missing_path = tmp_path / "peer_candidates.json"
    assert not missing_path.exists()
    assert load_peer_candidates(missing_path) is None


def test_save_then_load_peer_candidates_round_trips(tmp_path):
    path = tmp_path / "peer_candidates.json"
    candidate_set = PeerCandidateSet.model_validate({
        "category": "functional nutrition",
        "researched_at": "2026-09-22T00:00:00Z",
        "candidates": [
            {
                "competitor": "competitor_c",
                "platform": "tiktok",
                "estimated_audience_size": 95000,
                "reason": "similar follower count, adjacent category",
                "source": "websearch_agent",
                "confidence": 0.6,
            },
        ],
    })
    save_peer_candidates(path, candidate_set)

    assert path.exists()
    on_disk = json.loads(path.read_text())
    assert on_disk["candidates"][0]["competitor"] == "competitor_c"

    loaded = load_peer_candidates(path)
    assert loaded is not None
    assert loaded == candidate_set


def test_load_peer_candidates_validates_shape(tmp_path):
    """A malformed candidates file (missing a required field like
    `source`) must raise, not silently return a half-built model --
    load_peer_candidates() is expected to validate via
    PeerCandidateSet.model_validate, not just json.loads."""
    path = tmp_path / "peer_candidates.json"
    path.write_text(json.dumps({
        "category": "functional nutrition",
        "researched_at": "2026-09-22T00:00:00Z",
        "candidates": [
            {"competitor": "competitor_c", "platform": "tiktok", "reason": "x"},
        ],
    }))
    with pytest.raises(Exception):
        load_peer_candidates(path)
