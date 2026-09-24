"""Tests for FastAPI Project Management & Routing Endpoints (Stage 1).

Uses an isolated throwaway SQLite DB (monkeypatched DB_PATH) so test-created
projects never pollute the real data/evidence.db — same pattern as test_main.py.
"""

import shutil
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api.main as main

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    """Point the app at a throwaway SQLite DB for every test."""
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "evidence.db")


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.fixture(autouse=True)
def cleanup_test_projects():
    """Clean up any on-disk project directories created during tests."""
    yield
    projects_dir = ROOT / "projects"
    if projects_dir.exists():
        for p in projects_dir.iterdir():
            if p.is_dir() and (
                p.name.startswith("brand-")
                or p.name.startswith("cereal-")
                or p.name.startswith("beverage-")
            ):
                shutil.rmtree(p, ignore_errors=True)


def test_get_projects_returns_default_hostage_tape(client):
    res = client.get("/projects")
    assert res.status_code == 200
    projects = res.json()
    assert isinstance(projects, list)
    assert len(projects) >= 1
    slugs = [p["slug"] for p in projects]
    assert "hostage-tape" in slugs


def test_post_projects_creates_new_project_and_scaffolds(client):
    unique_brand = f"Brand-{uuid.uuid4().hex[:6]}"
    payload = {
        "brand": unique_brand,
        "category": "Haircare DTC",
        "website_url": "https://example.com",
        "recommendation_text": "Test bond-maintenance salon subscription bundle",
    }
    res = client.post("/projects", json=payload)
    assert res.status_code == 201
    created = res.json()
    assert created["slug"].startswith("brand-")
    assert created["brand"] == unique_brand
    assert created["category"] == "Haircare DTC"

    # Verify project appears in GET /projects
    list_res = client.get("/projects")
    slugs = [p["slug"] for p in list_res.json()]
    assert created["slug"] in slugs


def test_get_recommendation_with_project_slug(client):
    # Hostage Tape
    res_default = client.get("/recommendation")
    assert res_default.status_code == 200
    assert res_default.json()["brand"] == "Hostage Tape"

    res_param = client.get("/recommendation?project=hostage-tape")
    assert res_param.status_code == 200
    assert res_param.json()["brand"] == "Hostage Tape"

    # New Project
    unique_brand = f"Cereal-{uuid.uuid4().hex[:6]}"
    res_post = client.post(
        "/projects",
        json={
            "brand": unique_brand,
            "category": "High-Protein Cereal",
            "website_url": "https://magicspoon.com",
            "recommendation_text": "Test variety-pack trial discount",
        },
    )
    assert res_post.status_code == 201
    slug = res_post.json()["slug"]

    res_new = client.get(f"/recommendation?project={slug}")
    assert res_new.status_code == 200
    rec = res_new.json()
    assert rec["brand"] == unique_brand
    assert rec["category"] == "High-Protein Cereal"
    assert rec["action"] == "Test variety-pack trial discount"


def test_get_analysis_with_project_slug(client):
    # Existing project analysis continues to work
    res_real = client.get("/analysis?source=real&project=hostage-tape")
    assert res_real.status_code == 200
    assert res_real.json()["recommendation_id"] == "rec-001"

    # Create a project and query analysis
    unique_brand = f"Beverage-{uuid.uuid4().hex[:6]}"
    res_post = client.post(
        "/projects",
        json={
            "brand": unique_brand,
            "category": "Canned Water",
            "website_url": "https://liquiddeath.com",
            "recommendation_text": "Launch iced tea multipack promo",
        },
    )
    slug = res_post.json()["slug"]
    res_analysis = client.get(f"/analysis?source=real&project={slug}")
    assert res_analysis.status_code == 200
    data = res_analysis.json()
    assert data["recommendation_id"] == "rec-001"
    assert "simulation" in data
    assert "confidence" in data


def test_get_recommendation_for_nonexistent_project_returns_404(client):
    res = client.get("/recommendation?project=does-not-exist")
    assert res.status_code == 404


def test_get_peers_returns_peer_config_for_hostage_tape(client):
    res = client.get("/peers?project=hostage-tape")
    assert res.status_code == 200
    data = res.json()
    assert "peers" in data
    assert len(data["peers"]) >= 2


def test_get_peers_returns_empty_for_new_project(client):
    unique_brand = f"Brand-{uuid.uuid4().hex[:6]}"
    client.post(
        "/projects",
        json={
            "brand": unique_brand,
            "category": "Pet Food DTC",
            "recommendation_text": "Test subscription bundle",
        },
    )
    slug_res = client.get("/projects")
    new_proj = [p for p in slug_res.json() if p["brand"] == unique_brand][0]
    res = client.get(f"/peers?project={new_proj['slug']}")
    assert res.status_code == 200
    data = res.json()
    assert data["peers"] == []


def test_analysis_for_unconfigured_project_shows_zero_peers_not_hostage_tapes(client):
    """Regression test: /analysis must not silently fall back to Hostage
    Tape's peer set for a project with no peer_config.json of its own.
    Caught live on 2026-09-21 -- /peers was project-aware but /analysis
    never passed `project` through to it."""
    unique_brand = f"Cereal-{uuid.uuid4().hex[:6]}"
    res_post = client.post(
        "/projects",
        json={"brand": unique_brand, "category": "High-Protein Cereal"},
    )
    slug = res_post.json()["slug"]

    res = client.get(f"/analysis?source=real&project={slug}")
    assert res.status_code == 200
    comp_ev = res.json()["competitor_evidence"]
    assert comp_ev["peers_total"] == 0
    competitors = {tv["competitor"] for tv in comp_ev["theme_velocity"]}
    assert "somnifix" not in competitors
    assert "dream_recovery" not in competitors
    assert "solid8_sleep" not in competitors

    # Hostage Tape's own analysis must be unaffected
    res_ht = client.get("/analysis?source=real&project=hostage-tape")
    assert res_ht.json()["competitor_evidence"]["peers_total"] == 3


def test_post_peers_saves_and_validates_peer_config(client):
    unique_brand = f"Brand-{uuid.uuid4().hex[:6]}"
    res_post = client.post("/projects", json={"brand": unique_brand, "category": "Snack DTC"})
    slug = res_post.json()["slug"]

    valid_config = {
        "category": "Snack DTC",
        "peers": [
            {"competitor": "peer_a", "platform": "tiktok", "audience_size": 50000, "reason": "Direct competitor, similar scale"},
            {"competitor": "peer_b", "platform": "instagram", "audience_size": 42000, "reason": "Direct competitor, similar scale"},
        ],
    }
    res = client.post(f"/peers?project={slug}", json=valid_config)
    assert res.status_code == 200
    assert len(res.json()["peers"]) == 2

    # Confirm it round-trips via GET and actually feeds /analysis
    res_get = client.get(f"/peers?project={slug}")
    assert {p["competitor"] for p in res_get.json()["peers"]} == {"peer_a", "peer_b"}

    res_analysis = client.get(f"/analysis?source=real&project={slug}")
    competitors = {tv["competitor"] for tv in res_analysis.json()["competitor_evidence"]["theme_velocity"]}
    assert competitors == {"peer_a", "peer_b"}


def test_get_peers_rejects_path_traversal_project_slug(client):
    """Regression test for the path-traversal vuln fixed 2026-09-21:
    GET /peers?project=../../../../tmp/evil must come back as a clean 400
    (via the global ValueError handler in api/main.py), not a 500 and not
    a 200 that silently read/created something outside projects/."""
    res = client.get("/peers?project=../../../../tmp/evil")
    assert res.status_code == 400
    assert "detail" in res.json()
    # Nothing should have been read from or written to a path outside projects/.
    assert not Path("/tmp/evil").exists()


def test_post_peers_rejects_path_traversal_project_slug(client):
    """POST /peers?project=../../../../tmp/evil must be rejected as a 400
    before any file is written -- this is the write-primitive half of the
    vuln (set_peers writes peer_config.json under the resolved fixtures
    dir), so it's the more dangerous of the two to leave unguarded."""
    valid_config = {
        "category": "Snack DTC",
        "peers": [
            {"competitor": "peer_a", "platform": "tiktok", "audience_size": 50000, "reason": "Direct competitor, similar scale"},
            {"competitor": "peer_b", "platform": "instagram", "audience_size": 42000, "reason": "Direct competitor, similar scale"},
        ],
    }
    res = client.post("/peers?project=../../../../tmp/evil", json=valid_config)
    assert res.status_code == 400
    assert "detail" in res.json()
    # The attacker's target file must never have been created.
    assert not (Path("/tmp/evil") / "fixtures" / "peer_config.json").exists()
    assert not Path("/tmp/evil").exists()


def test_post_peers_rejects_invalid_peer_count(client):
    unique_brand = f"Brand-{uuid.uuid4().hex[:6]}"
    res_post = client.post("/projects", json={"brand": unique_brand, "category": "Snack DTC"})
    slug = res_post.json()["slug"]

    # Only 1 peer -- spec requires 2-3
    invalid_config = {
        "category": "Snack DTC",
        "peers": [{"competitor": "peer_a", "platform": "tiktok", "audience_size": 50000, "reason": "x"}],
    }
    res = client.post(f"/peers?project={slug}", json=invalid_config)
    assert res.status_code == 422


# ---------------------------------------------------------------------------
# GET/POST /peers/candidates (Stage 2: assisted peer discovery, "suggest" half)
# ---------------------------------------------------------------------------

def test_get_peer_candidates_returns_unresearched_state_for_new_project(client):
    """A project with no peer_candidates.json yet must get the documented
    'not researched yet' shape back, not a 404/500."""
    unique_brand = f"Brand-{uuid.uuid4().hex[:6]}"
    res_post = client.post("/projects", json={"brand": unique_brand, "category": "Snack DTC"})
    slug = res_post.json()["slug"]

    res = client.get(f"/peers/candidates?project={slug}")
    assert res.status_code == 200
    assert res.json() == {"category": "unresearched", "researched_at": None, "candidates": []}


def test_post_then_get_peer_candidates_round_trips(client):
    """The core contract: whatever is POSTed as a candidate batch comes
    back unchanged from GET, and is namespaced per-project."""
    unique_brand = f"Brand-{uuid.uuid4().hex[:6]}"
    res_post = client.post("/projects", json={"brand": unique_brand, "category": "Snack DTC"})
    slug = res_post.json()["slug"]

    candidate_set = {
        "category": "Snack DTC",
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
            {
                "competitor": "competitor_d",
                "platform": "instagram",
                "estimated_audience_size": None,
                "reason": "manually spotted, audience size unknown",
                "source": "manual",
            },
        ],
    }
    res_save = client.post(f"/peers/candidates?project={slug}", json=candidate_set)
    assert res_save.status_code == 200
    assert res_save.json()["candidates"][0]["competitor"] == "competitor_c"

    res_get = client.get(f"/peers/candidates?project={slug}")
    assert res_get.status_code == 200
    data = res_get.json()
    assert data["category"] == "Snack DTC"
    assert data["researched_at"] == "2026-09-22T00:00:00Z"
    assert {c["competitor"] for c in data["candidates"]} == {"competitor_c", "competitor_d"}
    # Never fabricate an audience size for a candidate researched without one.
    d_candidate = next(c for c in data["candidates"] if c["competitor"] == "competitor_d")
    assert d_candidate["estimated_audience_size"] is None

    # A different, untouched project must still see the unresearched state --
    # candidates are namespaced per-project, not global.
    res_other = client.post("/projects", json={"brand": f"Brand-{uuid.uuid4().hex[:6]}", "category": "Other"})
    other_slug = res_other.json()["slug"]
    res_other_get = client.get(f"/peers/candidates?project={other_slug}")
    assert res_other_get.json()["candidates"] == []


def test_post_peer_candidates_has_no_2_3_count_requirement(client):
    """Unlike POST /peers, POST /peers/candidates is just saving suggestions
    -- 0, 1, or 5 candidates must all be accepted. If this test starts
    failing with a 422, someone copy-pasted the confirmed-peer validation
    onto the candidates endpoint by mistake."""
    unique_brand = f"Brand-{uuid.uuid4().hex[:6]}"
    res_post = client.post("/projects", json={"brand": unique_brand, "category": "Snack DTC"})
    slug = res_post.json()["slug"]

    empty_set = {"category": "Snack DTC", "researched_at": "2026-09-22T00:00:00Z", "candidates": []}
    res = client.post(f"/peers/candidates?project={slug}", json=empty_set)
    assert res.status_code == 200
    assert res.json()["candidates"] == []

    one_candidate_set = {
        "category": "Snack DTC",
        "researched_at": "2026-09-22T00:00:00Z",
        "candidates": [
            {"competitor": "solo_peer", "platform": "tiktok", "reason": "only one found so far", "source": "websearch_agent"},
        ],
    }
    res_one = client.post(f"/peers/candidates?project={slug}", json=one_candidate_set)
    assert res_one.status_code == 200
    assert len(res_one.json()["candidates"]) == 1


def test_post_peer_candidates_creates_fixtures_dir_when_missing(client):
    """The endpoint must mkdir(parents=True) the project's fixtures dir --
    exercise this against a project slug that was never created through
    POST /projects, so no directory exists on disk yet before the call."""
    slug = f"brand-{uuid.uuid4().hex[:8]}"
    fixtures_dir = ROOT / "projects" / slug / "fixtures"
    assert not fixtures_dir.exists()

    candidate_set = {
        "category": "Snack DTC",
        "researched_at": "2026-09-22T00:00:00Z",
        "candidates": [
            {"competitor": "peer_x", "platform": "tiktok", "reason": "similar scale", "source": "manual"},
        ],
    }
    res = client.post(f"/peers/candidates?project={slug}", json=candidate_set)
    assert res.status_code == 200
    assert fixtures_dir.is_dir()
    assert (fixtures_dir / "peer_candidates.json").is_file()


def test_get_peer_candidates_rejects_path_traversal_project_slug(client):
    """Same path-traversal contract as GET /peers -- a malicious ?project=
    must come back as a clean 400 via the global ValueError handler, not a
    500 and not a 200 that silently read outside projects/."""
    res = client.get("/peers/candidates?project=../../../../tmp/evil")
    assert res.status_code == 400
    assert "detail" in res.json()
    assert not Path("/tmp/evil").exists()


def test_post_peer_candidates_rejects_path_traversal_project_slug(client):
    """Write-primitive half of the same vuln for the candidates endpoint --
    must be rejected before peer_candidates.json is ever written."""
    candidate_set = {
        "category": "Snack DTC",
        "researched_at": "2026-09-22T00:00:00Z",
        "candidates": [
            {"competitor": "peer_x", "platform": "tiktok", "reason": "similar scale", "source": "manual"},
        ],
    }
    res = client.post("/peers/candidates?project=../../../../tmp/evil", json=candidate_set)
    assert res.status_code == 400
    assert "detail" in res.json()
    assert not (Path("/tmp/evil") / "fixtures" / "peer_candidates.json").exists()
    assert not Path("/tmp/evil").exists()
