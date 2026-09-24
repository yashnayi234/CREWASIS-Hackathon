"""Dashboard audit API tests: real controller, isolated data, injected test planners.

No live planner/model is invoked. Only temporary project copies receive writes.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
import shutil
from threading import Event, Lock

from fastapi.testclient import TestClient
import pytest

from api import main
from scripts import evidence_audit_agent as agent
from scripts.evidence_audit_tools import fingerprint


REPO = Path(__file__).resolve().parents[1]
URL = "/audits/recommendation?project=ridge-wallet"


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    project = tmp_path / "projects" / "ridge-wallet"
    shutil.copytree(REPO / "projects" / "ridge-wallet", project,
                    ignore=shutil.ignore_patterns("*.db", "*.db-*", "__pycache__"))
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "registry.db")
    monkeypatch.setattr(main, "AUDIT_LOCK", Lock())
    # Even a accidentally unpatched planner must never invoke a real model.
    monkeypatch.setattr(agent.shutil, "which", lambda _: None)
    with TestClient(main.app) as client:
        yield client, tmp_path, project


def saved(project):
    return json.loads((project / "data" / "recommendations.json").read_text(encoding="utf-8"))


def body(project, index=1):
    return {"recommendation_id": f"gen-{index:03d}",
            "expected_fingerprint": fingerprint(saved(project)["recommendations"][index - 1])}


def snapshot(project):
    return {str(p.relative_to(project)): p.read_bytes() for p in project.rglob("*") if p.is_file()}


def finish(state):
    target = state["activity_log"][0]["finding"]["target"]["saved_recommendation"]
    record = state["activity_log"][0]["finding"]["records"][0]
    return {
        "action": "finish", "explanation": "Test planner: saved observations do not establish messaging outcomes.",
        "claims": [{"claim_id": "c1", "claim_text": "The proposed action has measured messaging outcomes.",
                    "target_excerpt": target["action"], "status": "Partially supported",
                    "supporting_evidence": [{"evidence_id": record["evidence_id"],
                        "quote": record["content"], "explanation": "Test fixture citation; causal outcome remains unverified."}],
                    "contradicting_evidence": [], "coverage_limitations": ["No controlled experiment."],
                    "evidence_gaps": ["Measured messaging outcomes."]}],
        "verdict": "Test first", "proposed_next_action": "Verify sources, then run a bounded messaging test.",
        "evidence_gaps": ["Original source verification."]}


class TestPlanner:
    __test__ = False
    identity = {"backend": "endpoint-test-fixture", "mode": "test"}

    def __init__(self, callback=finish):
        self.callback = callback
        self.states = []

    def decide(self, state):
        self.states.append(deepcopy(state))
        return self.callback(state)


def install(monkeypatch, planner):
    monkeypatch.setattr(agent, "ClaudePlanner", lambda: planner)


def report_files(root):
    return list((root / "agent_runs").glob("*/audit.json"))


def assert_error(response, status, code):
    assert response.status_code == status, response.text
    assert response.json()["detail"]["code"] == code
    assert "decision" not in response.json()
    assert "verdict" not in response.json()


def test_fingerprint_tracks_raw_saved_object_after_rank_sorting(isolated):
    client, _, project = isolated
    path = project / "data" / "recommendations.json"
    payload = saved(project)
    payload["recommendations"].reverse()  # saved gen-001 is now the lowest-scoring action
    payload["recommendations"][0]["evidence_ids"].append("missing-test-citation")
    path.write_text(json.dumps(payload), encoding="utf-8")
    before = snapshot(project)
    response = client.get("/recommendations?project=ridge-wallet&source=real")
    assert response.status_code == 200
    rows = response.json()["recommendations"]
    assert rows[0]["recommendation_id"] != "gen-001"
    for row in rows:
        index = int(row["recommendation_id"].split("-")[1]) - 1
        assert row["audit_target_fingerprint"] == fingerprint(payload["recommendations"][index])
    row = next(r for r in rows if r["recommendation_id"] == "gen-001")
    assert "missing-test-citation" not in row["evidence_ids"]
    assert "missing-test-citation" in row["evidence_missing"]
    assert snapshot(project) == before


def test_saved_id_runs_real_controller_and_saves_claim_report(isolated, monkeypatch):
    client, root, project = isolated
    planner = TestPlanner()
    install(monkeypatch, planner)
    before = snapshot(project)
    registry_before = main.DB_PATH.read_bytes()  # normal startup creates the registry
    response = client.post(URL, json=body(project, 2))
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["run_status"] == "completed"
    assert report["decision"] == "Test first"
    assert report["audit_target"]["recommendation_index"] == 2
    assert report["audit_target"]["saved_recommendation"] == saved(project)["recommendations"][1]
    assert report["claims"][0]["supporting_evidence"]
    assert report["claims"][0]["source_traceability_status"]["records_missing_original_urls"] == 1
    assert report["source_traceability_summary"]["total_audited_evidence_records"] == 5
    assert report["activity_log"][-1]["final_result"]["decision"] == "Test first"
    assert report["max_steps"] == 4
    assert planner.states[0]["remaining_steps"] == 3
    files = report_files(root)
    assert len(files) == 1
    assert json.loads(files[0].read_text(encoding="utf-8")) == report
    assert files[0].with_suffix(".md").exists()
    assert snapshot(project) == before
    assert main.DB_PATH.read_bytes() == registry_before


def test_changed_fingerprint_rejected_before_planner(isolated, monkeypatch):
    client, root, project = isolated
    def forbidden():
        pytest.fail("Planner constructed before fingerprint validation")
    monkeypatch.setattr(agent, "ClaudePlanner", forbidden)
    request = body(project)
    request["expected_fingerprint"] = "0" * 64
    assert_error(client.post(URL, json=request), 409, "target_changed")
    assert not report_files(root)
    assert not main.AUDIT_LOCK.locked()


def test_missing_cli_returns_explicit_error_and_saves_incomplete_log(isolated):
    client, root, project = isolated
    before = snapshot(project)
    response = client.post(URL, json=body(project))
    assert_error(response, 503, "planner_unavailable")
    assert "authenticate" in response.json()["detail"]["message"]
    report = json.loads(report_files(root)[0].read_text(encoding="utf-8"))
    assert report["run_status"] == "incomplete"
    assert report["claims"] == []
    assert "CLI is not installed" in report["error"]
    assert response.json()["detail"]["run_id"] == report["run_id"]
    assert snapshot(project) == before
    assert not main.AUDIT_LOCK.locked()


@pytest.mark.parametrize("message,status,code", [
    ("Planner timed out after 90s", 504, "planner_timeout"),
    ("Planner exited with status 1", 503, "planner_unavailable"),
    ("Planner returned an error envelope", 503, "planner_unavailable"),
    ("Unclosed JSON fence", 502, "audit_failed"),
])
def test_planner_failure_status_and_lock_release(isolated, monkeypatch, message, status, code):
    client, root, project = isolated
    def fail(_):
        raise RuntimeError(message)
    install(monkeypatch, TestPlanner(fail))
    assert_error(client.post(URL, json=body(project)), status, code)
    assert len(report_files(root)) == 1
    assert not main.AUDIT_LOCK.locked()
    install(monkeypatch, TestPlanner())
    assert client.post(URL, json=body(project)).status_code == 200


def test_malformed_planner_output_is_not_a_completed_verdict(isolated, monkeypatch):
    client, root, project = isolated
    install(monkeypatch, TestPlanner(lambda _: {"action": "finish"}))
    assert_error(client.post(URL, json=body(project)), 502, "audit_failed")
    assert len(report_files(root)) == 1


def test_completed_need_more_evidence_is_returned_as_real_verdict(isolated, monkeypatch):
    client, _, project = isolated
    def unresolved(state):
        result = finish(state)
        result["claims"][0].update(status="Unverified", supporting_evidence=[])
        result["verdict"] = "Need more evidence"
        return result
    install(monkeypatch, TestPlanner(unresolved))
    response = client.post(URL, json=body(project))
    assert response.status_code == 200
    assert response.json()["decision"] == "Need more evidence"
    assert response.json()["run_status"] == "completed"


def test_repeated_investigation_returns_incomplete_error(isolated, monkeypatch):
    client, root, project = isolated
    def repeat(state):
        result = finish(state)
        result.update(action="investigate", verdict=None, tool="audit_source_traceability")
        return result
    install(monkeypatch, TestPlanner(repeat))
    assert_error(client.post(URL, json=body(project)), 422, "audit_incomplete")
    report = json.loads(report_files(root)[0].read_text(encoding="utf-8"))
    assert report["stop_reason"] == "repeated_investigation"
    assert report["steps_used"] == 2


def test_step_limit_is_explicit_incomplete_error(isolated, monkeypatch):
    client, root, project = isolated
    names = iter(["audit_source_traceability", "examine_drivers", "inspect_outcome_analogs", "examine_momentum"])
    def investigate(state):
        result = finish(state)
        result.update(action="investigate", verdict=None, tool=next(names))
        return result
    install(monkeypatch, TestPlanner(investigate))
    assert_error(client.post(URL, json=body(project)), 422, "audit_incomplete")
    report = json.loads(report_files(root)[0].read_text(encoding="utf-8"))
    assert report["stop_reason"] == "step_limit"
    assert report["steps_used"] == 4


def test_input_change_during_run_returns_conflict(isolated, monkeypatch):
    client, root, project = isolated
    def changed(state):
        path = project / "data" / "evidence.json"
        path.write_bytes(path.read_bytes() + b"\n")
        return finish(state)
    install(monkeypatch, TestPlanner(changed))
    assert_error(client.post(URL, json=body(project)), 409, "evidence_changed")
    report = json.loads(report_files(root)[0].read_text(encoding="utf-8"))
    assert report["stop_reason"] == "inputs_changed"


def test_inflight_audit_blocks_second_audit_but_not_ordinary_get(isolated, monkeypatch):
    client, root, project = isolated
    entered, release = Event(), Event()
    def delayed(state):
        entered.set()
        assert release.wait(10), "Test did not release the delayed planner"
        return finish(state)
    install(monkeypatch, TestPlanner(delayed))
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(client.post, URL, json=body(project))
        try:
            assert entered.wait(5)
            assert_error(client.post(URL, json=body(project)), 409, "audit_busy")
            ordinary = pool.submit(client.get, "/evidence?source=real&project=ridge-wallet")
            assert ordinary.result(timeout=3).status_code == 200
        finally:
            release.set()
        assert first.result(timeout=5).status_code == 200
    assert len(report_files(root)) == 1
    assert not main.AUDIT_LOCK.locked()


def test_foreign_origin_rejected_before_execution(isolated):
    client, root, project = isolated
    assert_error(client.post(URL, json=body(project), headers={"Origin": "https://foreign.example"}),
                 403, "foreign_origin")
    assert not report_files(root)


def test_same_origin_accepted(isolated, monkeypatch):
    client, _, project = isolated
    install(monkeypatch, TestPlanner())
    assert client.post(URL, json=body(project), headers={"Origin": "http://testserver"}).status_code == 200


@pytest.mark.parametrize("updates", [
    {"recommendation_id": "../../file"}, {"recommendation_id": "gen-1"},
    {"expected_fingerprint": "wrong"}, {"max_steps": 100},
])
def test_body_validation_prevents_planner_execution(isolated, updates):
    client, root, project = isolated
    request = body(project)
    request.update(updates)
    assert client.post(URL, json=request).status_code == 422
    assert not report_files(root)


def test_invalid_project_and_nonexistent_target(isolated):
    client, root, project = isolated
    request = body(project)
    assert client.post("/audits/recommendation?project=../ridge-wallet", json=request).status_code == 400
    request["recommendation_id"] = "gen-999"
    assert_error(client.post(URL, json=request), 422, "invalid_target")
    request["recommendation_id"] = "gen-001"
    assert_error(client.post("/audits/recommendation?project=missing-project", json=request), 404, "target_unavailable")
    assert not report_files(root)


def test_report_save_failure_releases_lock_and_hides_internal_details(isolated, monkeypatch):
    client, _, project = isolated
    install(monkeypatch, TestPlanner())
    def fail_save(*args, **kwargs):
        raise OSError("private-path private-token")
    monkeypatch.setattr(agent, "save_report", fail_save)
    response = client.post(URL, json=body(project))
    assert_error(response, 500, "audit_error")
    assert "private-" not in response.text
    assert not main.AUDIT_LOCK.locked()
