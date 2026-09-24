"""FastAPI wrapper: exercises each route against the real fixtures and a
throwaway SQLite DB, offline."""

import pytest
from fastapi.testclient import TestClient

import api.main as main


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "evidence.db")


@pytest.fixture
def client():
    return TestClient(main.app)


def test_get_recommendation_returns_hostage_tape(client):
    resp = client.get("/recommendation")
    assert resp.status_code == 200
    assert resp.json()["brand"] == "Hostage Tape"


def test_get_evidence_returns_list_in_spec_range(client):
    resp = client.get("/evidence")
    assert resp.status_code == 200
    assert 5 <= len(resp.json()) <= 20


def test_get_evidence_real_returns_real_records(client):
    resp = client.get("/evidence?source=real")
    assert resp.status_code == 200
    evidence = resp.json()
    assert len(evidence) >= 5
    assert any(e["source"] == "exploding_topics" for e in evidence)


def test_get_observations_mock_and_real(client):
    resp_mock = client.get("/observations")
    assert resp_mock.status_code == 200
    assert len(resp_mock.json()) >= 24

    resp_real = client.get("/observations?source=real")
    assert resp_real.status_code == 200
    posts = resp_real.json()
    assert len(posts) >= 9
    assert any(p["competitor"] == "somnifix" for p in posts)


def test_get_peers_returns_locked_peer_set(client):
    resp = client.get("/peers")
    assert resp.status_code == 200
    competitors = {p["competitor"] for p in resp.json()["peers"]}
    assert competitors == {"somnifix", "dream_recovery", "solid8_sleep"}


def test_post_observation_then_fetch_provenance(client, tmp_path, monkeypatch):
    # POST /observations now also appends to this project's data/competitor_posts.json
    # (not just SQLite) -- for the default "hostage-tape" project that path is the
    # REAL production file (resolve_project_paths' root_dir=ROOT is independent of the
    # isolated_db fixture above, which only patches DB_PATH). Patch ROOT here too, just
    # for this test, so it can't write into real data. This test doesn't need any real
    # fixture content (it posts synthetic data and reads it straight back), so an empty
    # tmp_path is safe -- unlike the other tests in this file, which do need the real
    # fixtures and must NOT have ROOT patched.
    monkeypatch.setattr(main, "ROOT", tmp_path)
    resp = client.post("/observations", json={
        "competitor": "competitor_a", "platform": "instagram", "post_id": "12345",
        "theme": "satiety", "format": "short_video", "posted_at": "2026-08-30",
        "audience_size_observed_at_collection": 412000, "likes": 32400,
        "comments": 1268, "shares": 940, "collected_at": "2026-09-22",
        "source_url": "https://www.instagram.com/p/<shortcode>/",
        "collection_confidence": 0.95,
    })
    assert resp.status_code == 200
    assert round(resp.json()["engagement_rate"], 3) == 0.084

    prov = client.get("/provenance/post/competitor_a/instagram/12345")
    assert prov.status_code == 200
    assert round(prov.json()["value"], 3) == 0.084


def test_provenance_404_for_unknown_post(client):
    resp = client.get("/provenance/post/nobody/instagram/00000")
    assert resp.status_code == 404


def test_provenance_for_real_synced_data(client, tmp_path):
    from scripts.load_real_data_to_db import sync_db
    sync_db(main.DB_PATH)

    resp_sig = client.get("/provenance/signal/ev-real-006")
    assert resp_sig.status_code == 200
    data_sig = resp_sig.json()
    assert data_sig["source_id"] == "ev-real-006"
    assert data_sig["value"] == 0.94

    resp_post = client.get("/provenance/post/somnifix/tiktok/7513226054262132010")
    assert resp_post.status_code == 200
    data_post = resp_post.json()
    assert data_post["platform"] == "tiktok"
    assert "somnifix" in data_post["source_label"]


def test_get_analysis_real_and_mock(client):
    # Real data analysis
    resp_real = client.get("/analysis?source=real")
    assert resp_real.status_code == 200
    data_real = resp_real.json()
    assert data_real["recommendation_id"] == "rec-001"
    assert "simulation" in data_real
    assert data_real["competitor_evidence"]["peers_positive"] == 0

    # Mock data analysis
    resp_mock = client.get("/analysis?source=mock")
    assert resp_mock.status_code == 200
    data_mock = resp_mock.json()
    assert data_mock["recommendation_id"] == "rec-001"
    assert data_mock["competitor_evidence"]["peers_positive"] == 2


