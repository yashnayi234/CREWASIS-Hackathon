"""Tests for GET /recommendations -- the generate-then-validate surface.

`scripts/generate_recommendations.py` proposes candidate actions OFFLINE and
writes `data/recommendations.json`. This endpoint re-scores each of those
candidates at request time by running the frozen Spec section 10/11 pipeline
over the evidence that candidate itself cites (`intelligence.recommendations
.score_action`), and returns them ranked. It never makes an LLM call.

Three properties carry the weight here:

  1. EMPTY STATE. A project that has never had the generator run must get a
     clean `generated: False` answer naming the script to run -- not a 500,
     and not a fabricated empty-but-"generated" payload.
  2. RANKING. Candidates come back ordered by their own `expected_lift`,
     with unscorable ones last. This is only meaningful because scoring is
     per-citation; see tests/test_recommendation_scoring.py for the
     discrimination guarantee the ranking rests on.
  3. NO WRITES. Scoring a hypothetical must not leave an `analysis_run` row
     behind. This repo has already shipped one bug where a live endpoint
     silently wrote into the production `data/evidence.db` on every call
     (see resolve_db_path_for_project's docstring), so the row count is
     asserted to be UNCHANGED across a request rather than merely "small".

ISOLATION
---------
These tests build a throwaway project under `tmp_path` and repoint BOTH
`main.DB_PATH` (the shared project registry, which the TestClient startup
event writes to) and `main.ROOT` (which is what `resolve_project_paths`
uses to locate a project's data/ and fixtures/). `ROOT` is patched here --
unlike in tests/test_dashboard_integration.py -- because every test in this
file needs a project whose `recommendations.json` we control, and inventing
one under the real `projects/` tree would be exactly the production-data
pollution tests/conftest.py exists to catch.
"""

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api.main as main
from api.evidence_store import connect, insert_analysis_run

SLUG = "acme-wallets"


# ---------------------------------------------------------------------------
# Fake-project scaffolding
# ---------------------------------------------------------------------------

def _evidence_record(evidence_id: str, relevance: float) -> dict:
    return {
        "evidence_id": evidence_id,
        "source": "reddit",
        "type": "consumer_discussion",
        "content": f"a consumer comment recorded as {evidence_id}",
        "observed_at": "2026-08-14",
        "relevance": relevance,
    }


def _candidate(action: str, evidence_ids: list[str], confidence_basis: float = 0.8) -> dict:
    """Shaped exactly like what scripts/generate_recommendations.py writes."""
    return {
        "action": action,
        "rationale": f"rationale for {action}",
        "competitor_basis": f"competitor basis for {action}",
        "mechanism": f"mechanism for {action}",
        "evidence_ids": list(evidence_ids),
        "evidence_count": len(evidence_ids),
        "confidence_basis": confidence_basis,
    }


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    """Registry DB redirected to tmp_path: the TestClient startup event calls
    ensure_default_project(), which writes."""
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "evidence.db")


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A throwaway project tree under tmp_path, with `main.ROOT` pointed at
    it so resolve_project_paths never reaches the real repo."""
    monkeypatch.setattr(main, "ROOT", tmp_path)

    root = tmp_path / "projects" / SLUG
    data = root / "data"
    fixtures = root / "fixtures"
    data.mkdir(parents=True)
    fixtures.mkdir(parents=True)

    (fixtures / "mock_input.json").write_text(json.dumps({
        "recommendation_id": "rec-001",
        "action": "Evaluate growth opportunities for Acme Wallets",
        "category": "everyday carry / wallets (DTC)",
        "brand": "Acme Wallets",
        "hazra_score": 0.80,
        "signal": {"topic": "minimalist_wallets", "trend_stage": "accelerating"},
    }))

    (data / "evidence.json").write_text(json.dumps([
        _evidence_record("e1", 0.91),
        _evidence_record("e2", 0.88),
        _evidence_record("e3", 0.86),
        _evidence_record("e4", 0.90),
        _evidence_record("e5", 0.20),
        _evidence_record("e6", 0.15),
    ]))

    (data / "drivers.json").write_text(json.dumps([
        {"name": "Premium Materials Demand", "type": "demand_driver", "weight": 0.82,
         "description": "Reviewers cite leather quality as the switch trigger.",
         "evidence_count": 2, "evidence_ids": ["e1", "e2"]},
        {"name": "Bulkiness Complaints", "type": "barrier_driver", "weight": 0.55,
         "description": "Several reviewers say it is thicker than expected.",
         "evidence_count": 1, "evidence_ids": ["e3"]},
        {"name": "Category Price Deflation", "type": "category_headwind", "weight": 0.61,
         "description": "Entrants are undercutting the category on price.",
         "evidence_count": 1, "evidence_ids": ["e4"]},
    ]))

    return {"root": root, "data": data, "fixtures": fixtures}


@pytest.fixture
def client():
    return TestClient(main.app)


def _write_recommendations(project, candidates, **payload_overrides):
    payload = {
        "project": SLUG,
        "generated_at": "2026-09-22T12:00:00+00:00",
        "backend": "cli",
        "model": "claude-sonnet-5",
        "evidence_considered": 6,
        "evidence_fingerprint": "deadbeef",
        "recommendations": candidates,
        "rejected_or_adjusted": [],
    }
    payload.update(payload_overrides)
    (project["data"] / "recommendations.json").write_text(json.dumps(payload, indent=2))


def _analysis_run_count(db_file: Path) -> int:
    conn = sqlite3.connect(db_file)
    try:
        return conn.execute("SELECT COUNT(*) FROM analysis_runs").fetchone()[0]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 1. Empty state: no recommendations.json on disk.
# ---------------------------------------------------------------------------

def test_no_recommendations_file_returns_clean_empty_state_not_a_500(project, client):
    assert not (project["data"] / "recommendations.json").exists()

    res = client.get(f"/recommendations?project={SLUG}&source=real")

    assert res.status_code == 200
    body = res.json()
    assert body["generated"] is False
    assert body["recommendations"] == []
    assert body["project"] == SLUG
    # The note has to tell the operator what to actually run, naming both the
    # script and this project -- a bare "no data" message leaves a customer
    # staring at an empty panel with no next step.
    assert "note" in body
    assert "generate_recommendations.py" in body["note"]
    assert SLUG in body["note"]


def test_empty_state_does_not_claim_a_generation_timestamp_or_model(project, client):
    """No imputed values (AGENTS.md rule 2): nothing was generated, so there
    is nothing to report a model or timestamp for."""
    body = client.get(f"/recommendations?project={SLUG}&source=real").json()
    assert body.get("generated_at") is None
    assert body.get("model") is None


def test_empty_recommendations_array_in_the_file_is_handled_cleanly(project, client):
    """The generator legitimately returns zero candidates when the evidence
    supports none ('a recommendation the evidence cannot support is worse
    than a short list'). That is a GENERATED empty result, distinct from
    never having run."""
    _write_recommendations(project, [])

    res = client.get(f"/recommendations?project={SLUG}&source=real")

    assert res.status_code == 200
    body = res.json()
    assert body["generated"] is True
    assert body["recommendations"] == []
    assert body["generated_at"] == "2026-09-22T12:00:00+00:00"
    assert body["model"] == "claude-sonnet-5"


# ---------------------------------------------------------------------------
# 2. With a file: every scorable candidate carries a full decision payload.
# ---------------------------------------------------------------------------

def test_each_candidate_carries_a_full_scored_payload(project, client):
    _write_recommendations(project, [
        _candidate("Lead with the lifetime-warranty claim", ["e1", "e2", "e3", "e4"]),
        _candidate("Add a second colourway", ["e1"]),
    ])

    body = client.get(f"/recommendations?project={SLUG}&source=real").json()

    assert body["generated"] is True
    assert len(body["recommendations"]) == 2
    for entry in body["recommendations"]:
        assert entry["scorable"] is True
        assert entry["verdict"] in {"low", "moderate", "moderate_high", "high"}
        assert isinstance(entry["expected_lift"], float)
        assert isinstance(entry["range_80"], list) and len(entry["range_80"]) == 2
        assert entry["range_80"][0] <= entry["expected_lift"] <= entry["range_80"][1]
        assert set(entry["inputs"]) == {
            "evidence_strength", "audience_relevance", "competitive_support",
            "driver_durability", "uncertainty", "analog_count",
        }
        assert "supporting_drivers" in entry
        assert "opposing_drivers" in entry
        # The generator's own fields survive the scoring pass.
        assert entry["action"]
        assert entry["competitor_basis"]
        assert entry["mechanism"]
        assert entry["recommendation_id"].startswith("gen-")


def test_candidate_is_scored_against_only_its_own_citations(project, client):
    """The endpoint-level restatement of the discrimination guarantee: the
    four-record candidate's evidence_strength is its OWN subset's, not the
    six-record corpus's (which would be 100 * 0.65 * 0.6 = 39.0)."""
    _write_recommendations(project, [
        _candidate("Four cited records", ["e1", "e2", "e3", "e4"]),
        _candidate("One cited record", ["e1"]),
    ])

    body = client.get(f"/recommendations?project={SLUG}&source=real").json()
    by_action = {r["action"]: r for r in body["recommendations"]}

    # 100 * mean(0.91, 0.88, 0.86, 0.90) * min(1, 4/10) = 100 * 0.8875 * 0.4
    assert by_action["Four cited records"]["inputs"]["evidence_strength"] == 35.5
    # 100 * 0.91 * min(1, 1/10)
    assert by_action["One cited record"]["inputs"]["evidence_strength"] == 9.1
    assert by_action["Four cited records"]["evidence_scored"] == ["e1", "e2", "e3", "e4"]
    assert by_action["One cited record"]["evidence_scored"] == ["e1"]


def test_supporting_and_opposing_drivers_are_scoped_to_the_candidates_citations(project, client):
    _write_recommendations(project, [
        _candidate("Cites the demand-driver evidence only", ["e1", "e2"]),
        _candidate("Cites the headwind evidence only", ["e4"]),
    ])

    body = client.get(f"/recommendations?project={SLUG}&source=real").json()
    by_action = {r["action"]: r for r in body["recommendations"]}

    demand_side = by_action["Cites the demand-driver evidence only"]
    assert [d["name"] for d in demand_side["supporting_drivers"]] == ["Premium Materials Demand"]
    assert demand_side["opposing_drivers"] == []

    headwind_side = by_action["Cites the headwind evidence only"]
    assert headwind_side["supporting_drivers"] == []
    # category_headwind must surface on the opposing side, not be dropped or
    # counted as support.
    assert [d["name"] for d in headwind_side["opposing_drivers"]] == ["Category Price Deflation"]
    assert headwind_side["opposing_drivers"][0]["type"] == "category_headwind"


def test_response_explains_that_scores_are_narrowed_and_therefore_lower(project, client):
    """The scoring note is load-bearing product copy, not decoration: without
    it a customer reads a per-action 'low' as 'this idea is bad' rather than
    'we have four records on this specific idea'."""
    _write_recommendations(project, [_candidate("An action", ["e1", "e2"])])

    body = client.get(f"/recommendations?project={SLUG}&source=real").json()

    assert "expected_lift" in body["ranked_by"]
    assert "only the evidence it cites" in body["ranked_by"]

    note = body["scoring_note"]
    # It must say the scores are narrowed and therefore lower.
    assert "ONLY the evidence it cites" in note
    assert "lower than the project-level verdict" in note

    # It must name the constraint that is ACTUALLY binding, which is
    # data-dependent. This test previously pinned "min(1, n/10)" and
    # "collect more evidence" unconditionally -- but a reviewer pass
    # measured the real ceiling on a project with no outcome_analog
    # records: outcome_certainty is held at 40 regardless of citations, so
    # no action can exceed "moderate" however much review evidence is
    # added. Telling that customer to collect more evidence was
    # actionable-sounding and false, so the note now branches.
    scorable = [r for r in body["recommendations"] if r.get("scorable")]
    analog_count = min(r["inputs"]["analog_count"] for r in scorable)
    if analog_count == 0:
        assert "outcome_analog" in note
        assert "no matter how much review or pricing evidence is collected" in note
        assert "collect more evidence" not in note, (
            "the note must not advise collecting more evidence when the binding "
            "constraint is the absence of outcome_analog records, which more "
            "review evidence cannot fix"
        )
    else:
        assert "min(1, n/10)" in note


# ---------------------------------------------------------------------------
# 3. Ranking by expected_lift descending, unscorable last.
# ---------------------------------------------------------------------------

def test_candidates_are_ranked_by_expected_lift_descending(project, client):
    # Written to the file in deliberately WRONG order, so passing requires a
    # real sort rather than file order being coincidentally right.
    _write_recommendations(project, [
        _candidate("Weakest -- one record", ["e6"]),
        _candidate("Strongest -- four strong records", ["e1", "e2", "e3", "e4"]),
        _candidate("Middle -- two strong records", ["e1", "e2"]),
    ])

    body = client.get(f"/recommendations?project={SLUG}&source=real").json()
    ordered = body["recommendations"]

    assert [r["action"] for r in ordered] == [
        "Strongest -- four strong records",
        "Middle -- two strong records",
        "Weakest -- one record",
    ]
    lifts = [r["expected_lift"] for r in ordered]
    assert lifts == sorted(lifts, reverse=True)
    # ...and they are genuinely distinct, so the ordering above is not three
    # equal numbers that happened to land in a pleasing sequence.
    assert len(set(lifts)) == 3


def test_unscorable_candidates_sort_last_and_are_not_dropped(project, client):
    _write_recommendations(project, [
        # Stale citation: the record was in evidence.json when the generator
        # ran and has since been removed.
        _candidate("Stale citations", ["ev-removed-999"]),
        _candidate("Weak but real", ["e6"]),
        _candidate("Strong and real", ["e1", "e2", "e3", "e4"]),
    ])

    body = client.get(f"/recommendations?project={SLUG}&source=real").json()
    ordered = body["recommendations"]

    assert [r["action"] for r in ordered] == [
        "Strong and real", "Weak but real", "Stale citations",
    ]
    unscorable = ordered[-1]
    assert unscorable["scorable"] is False
    assert unscorable["verdict"] is None
    assert unscorable["expected_lift"] is None
    assert "cannot be scored against evidence" in unscorable["reason"]
    # Reported, not deleted -- an operator needs to see that a candidate went
    # stale, and it must not be scored against the whole corpus instead.
    assert "inputs" not in unscorable
    assert "evidence_scored" not in unscorable


def test_a_candidate_with_no_evidence_ids_key_is_unscorable_not_corpus_scored(project, client):
    _write_recommendations(project, [{"action": "Citation-free candidate"}])

    body = client.get(f"/recommendations?project={SLUG}&source=real").json()

    entry = body["recommendations"][0]
    assert entry["scorable"] is False
    assert entry["expected_lift"] is None


# ---------------------------------------------------------------------------
# 4. Scoring hypotheticals must NOT write an analysis_run row.
# ---------------------------------------------------------------------------

def test_scoring_does_not_write_an_analysis_run_row(project, client):
    """The regression class: GET /analysis deliberately persists a run via
    `db_path=`; GET /recommendations scores hypotheticals and must not. A
    seeded row makes the assertion two-sided -- a new insert takes the count
    to 2, and a wipe takes it to 0."""
    db_file = project["data"] / "evidence.db"
    conn = connect(db_file)
    insert_analysis_run(conn, run_id="run-seed", recommendation_id="rec-001",
                        created_at="2026-09-22T00:00:00Z", output={"seeded": True})
    conn.close()
    assert _analysis_run_count(db_file) == 1

    _write_recommendations(project, [
        _candidate("First", ["e1", "e2", "e3", "e4"]),
        _candidate("Second", ["e1"]),
        _candidate("Third", ["e5", "e6"]),
    ])

    res = client.get(f"/recommendations?project={SLUG}&source=real")
    assert res.status_code == 200
    assert len(res.json()["recommendations"]) == 3

    assert _analysis_run_count(db_file) == 1, (
        "GET /recommendations wrote to the project's analysis_runs table -- "
        "scoring a hypothetical must pass db_path=None"
    )

    # Repeated calls must stay flat too: the original incident only showed up
    # as accumulation across runs.
    client.get(f"/recommendations?project={SLUG}&source=real")
    client.get(f"/recommendations?project={SLUG}&source=real")
    assert _analysis_run_count(db_file) == 1


def test_scoring_does_not_create_a_project_db_when_none_exists(project, client):
    """Stronger form of the same rule for a project that has never had a run:
    reading recommendations must not bring a SQLite file into existence."""
    db_file = project["data"] / "evidence.db"
    assert not db_file.exists()

    _write_recommendations(project, [_candidate("An action", ["e1", "e2"])])
    res = client.get(f"/recommendations?project={SLUG}&source=real")

    assert res.status_code == 200
    assert not db_file.exists()


def test_scoring_does_not_modify_the_recommendations_file(project, client):
    """Scores are computed at request time, never baked back into the file --
    otherwise the endpoint becomes a write path on a customer's data."""
    rec_file = project["data"] / "recommendations.json"
    _write_recommendations(project, [_candidate("An action", ["e1", "e2"])])
    before = rec_file.read_bytes()

    client.get(f"/recommendations?project={SLUG}&source=real")

    assert rec_file.read_bytes() == before


# ---------------------------------------------------------------------------
# 5. Determinism and input validation at the HTTP boundary.
# ---------------------------------------------------------------------------

def test_two_identical_requests_return_identical_scores(project, client):
    _write_recommendations(project, [
        _candidate("First", ["e1", "e2", "e3"]),
        _candidate("Second", ["e4"]),
    ])

    first = client.get(f"/recommendations?project={SLUG}&source=real").json()
    second = client.get(f"/recommendations?project={SLUG}&source=real").json()

    assert first == second


def test_invalid_project_slug_is_a_400_not_a_500(project, client):
    res = client.get("/recommendations?project=../../../etc&source=real")
    assert res.status_code == 400
