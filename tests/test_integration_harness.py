"""Integration Test Harness: Engineer 1 (Acquisition) -> Engineer 2 (Intelligence).

Validates the full offline data contract and ingestion pathways:
1. Python direct loading: load_recommendation, load_evidence, load_observations, load_peer_config.
2. SQLite store & provenance queries: signals, competitor_posts, analysis_runs.
3. Offline FastAPI endpoints: GET /recommendation, /evidence, /observations, /peers, /provenance.
"""

from pathlib import Path
from fastapi.testclient import TestClient
import pytest

from api.contracts import Recommendation, Evidence, CompetitorObservation
from api.intake import load_recommendation, load_evidence, load_observations
from api.peers import load_peer_config
from api.evidence_store import connect, provenance_for_signal, provenance_for_post
from api import main
from api.main import app
from scripts.load_real_data_to_db import sync_db

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    """Without this, running this file wrote into the real data/evidence.db
    on every run -- caught by the pollution guard in conftest.py.

    The polluting path is specifically `GET /analysis` below:
    run_decision_intelligence(db_path=DB_PATH) calls insert_analysis_run,
    which appended a fresh run-rec-001-<timestamp> row to production on
    every single run. (It is NOT the TestClient startup event -- a bare
    TestClient(app) outside a `with` block never runs lifespan, and this
    module never calls /projects. Recording that here because the wrong
    explanation would send the next person auditing write paths astray.)

    The throwaway DB is synced from the same real JSON the production one
    is built from, so /provenance still has rows to serve."""
    tmp_db = tmp_path / "evidence.db"
    sync_db(tmp_db)
    monkeypatch.setattr(main, "DB_PATH", tmp_db)


def test_harness_python_ingestion():
    # 1. Recommendation
    rec = load_recommendation(ROOT / "fixtures" / "mock_input.json")
    assert isinstance(rec, Recommendation)
    assert rec.brand == "Hostage Tape"
    assert rec.signal.topic == "nasal_breathing"

    # 2. Real Evidence
    ev_real = load_evidence(ROOT / "data" / "evidence.json")
    assert len(ev_real) == 11
    assert all(isinstance(e, Evidence) for e in ev_real)

    # 3. Real Observations
    obs_real = load_observations(ROOT / "data" / "competitor_posts.json")
    assert len(obs_real) == 9
    assert all(isinstance(o, CompetitorObservation) for o in obs_real)

    # 4. Peer Config
    peers = load_peer_config(ROOT / "fixtures" / "peer_config.json")
    assert len(peers.peers) == 3
    assert {p.competitor for p in peers.peers} == {"somnifix", "dream_recovery", "solid8_sleep"}


def test_production_db_is_in_sync_with_its_source_json():
    """Deliberately reads the REAL data/evidence.db, not the throwaway one.

    Every other test now isolates onto a temp DB, which is correct -- but it
    left nothing checking the production DB the demo actually runs against.
    This is that check: it is a freshness test, not an isolated unit test.

    Skipped rather than failed when the file is absent: *.db is gitignored,
    so a fresh clone legitimately has none until someone runs the loader.
    """
    db_path = ROOT / "data" / "evidence.db"
    if not db_path.exists():
        pytest.skip("no production DB yet -- run scripts/load_real_data_to_db.py")
    conn = connect(db_path)

    # Every record, not one hardcoded id: a stale DB usually means SOME rows
    # drifted, and spot-checking ev-real-001 would miss that.
    for rec in load_evidence(ROOT / "data" / "evidence.json"):
        prov = provenance_for_signal(conn, rec.evidence_id)
        assert prov.value == rec.relevance, (
            f"{rec.evidence_id}: production DB is stale "
            f"({prov.value} vs {rec.relevance} on disk) -- re-run the loader"
        )
        assert prov.source_type == rec.type

    for obs in load_observations(ROOT / "data" / "competitor_posts.json"):
        prov = provenance_for_post(conn, obs.competitor, obs.platform, obs.post_id)
        assert prov.value == obs.engagement_rate, (
            f"{obs.post_id}: production DB is stale -- re-run the loader"
        )


def test_harness_fastapi_offline_endpoints():
    client = TestClient(app)

    # Recommendation
    r = client.get("/recommendation")
    assert r.status_code == 200
    assert r.json()["brand"] == "Hostage Tape"

    # Real & Mock Evidence
    r_real = client.get("/evidence?source=real")
    assert r_real.status_code == 200
    assert len(r_real.json()) == 11

    r_mock = client.get("/evidence?source=mock")
    assert r_mock.status_code == 200
    assert len(r_mock.json()) == 7

    # Real & Mock Observations
    o_real = client.get("/observations?source=real")
    assert o_real.status_code == 200
    assert len(o_real.json()) == 9

    o_mock = client.get("/observations?source=mock")
    assert o_mock.status_code == 200
    assert len(o_mock.json()) == 27

    # Peers
    p = client.get("/peers")
    assert p.status_code == 200
    assert len(p.json()["peers"]) == 3

    # Provenance
    prov_sig = client.get("/provenance/signal/ev-real-001")
    assert prov_sig.status_code == 200
    assert prov_sig.json()["source_id"] == "ev-real-001"

    prov_post = client.get("/provenance/post/somnifix/tiktok/7513226054262132010")
    assert prov_post.status_code == 200
    assert prov_post.json()["metric"] == "engagement_rate"

    # Analysis
    analysis = client.get("/analysis?source=real")
    assert analysis.status_code == 200
    assert analysis.json()["recommendation_id"] == "rec-001"
    assert "simulation" in analysis.json()

