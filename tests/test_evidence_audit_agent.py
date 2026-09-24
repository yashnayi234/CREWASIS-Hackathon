"""Audit-controller tests use explicitly injected deterministic TEST planners.

No test invokes a live model, creates a production report, or writes project data.
"""
from copy import deepcopy
from datetime import date
import json
from types import SimpleNamespace
import subprocess

import pytest

from scripts import evidence_audit_agent as agent
from scripts.evidence_audit_tools import normalize_record


TODAY = date(2026, 9, 24)
QUOTE = "Customers praise durable construction."


class FixtureTools:
    """Small controlled corpus; findings are deliberately changeable for branching."""
    def __init__(self, has_url=False):
        self.today, self.stale_days = TODAY, 90
        self.candidate = {"action": "Test durable construction messaging", "evidence_ids": ["e1"]}
        self.target = {"saved_recommendation": self.candidate, "fingerprint": "test-target"}
        self.input_fingerprints = {"evidence": "test-input"}
        self.peer_names = ["trayvax"]
        raw = dict(evidence_id="e1", content=QUOTE, source="test_fixture", source_type="review",
                   brand="trayvax", source_date="2026-09-22", capture_date="2026-09-23")
        if has_url:
            raw["source_url"] = "https://example.test/reviews/1"
        self.records = {"e1": normalize_record(raw, TODAY, 90)}
        self.calls = []
        self.changed = []

    def inspect_project(self):
        return {"target": self.target, "records": list(self.records.values())}

    def execute(self, tool, evidence_ids):
        self.calls.append((tool, evidence_ids))
        return {"has_original_url": bool(self.records["e1"]["source_url"]), "tool": tool}

    def changed_inputs(self):
        return self.changed


def claim(**updates):
    value = dict(claim_id="c1", claim_text="Customers report durable construction",
                 target_excerpt="durable construction", status="Partially supported",
                 supporting_evidence=[dict(evidence_id="e1", quote=QUOTE, explanation="Direct customer observation.")],
                 contradicting_evidence=[], coverage_limitations=["One review cannot establish prevalence."],
                 evidence_gaps=["Controlled messaging outcomes are missing."])
    value.update(updates)
    return value


def reply(tool=None, claims=None, verdict="Test first", **updates):
    value = dict(action="investigate" if tool else "finish", explanation="Assess this finding against the material claim.",
                 tool=tool, evidence_ids=[], claims=claims or [claim()], verdict=None if tool else verdict,
                 proposed_next_action="Verify the source then run a bounded messaging test.", evidence_gaps=[])
    value.update(updates)
    return value


class SequencePlanner:
    identity = {"backend": "deterministic-fixture", "mode": "test"}
    def __init__(self, *replies):
        self.replies = iter(replies)
        self.states = []

    def decide(self, state):
        self.states.append(deepcopy(state))
        value = next(self.replies)
        if isinstance(value, Exception):
            raise value
        return deepcopy(value)


def test_previous_tool_result_changes_next_investigation():
    class AdaptivePlanner:
        identity = {"backend": "adaptive-fixture", "mode": "test"}
        def decide(self, state):
            if len(state["activity_log"]) == 1:
                return reply("audit_source_traceability")
            result = state["activity_log"][-1]["finding"]
            if result["tool"] == "audit_source_traceability":
                return reply("evaluate_recommendation" if result["has_original_url"] else "inspect_cited_records",
                             evidence_ids=[] if result["has_original_url"] else ["e1"])
            return reply()
    tools_with = FixtureTools(True)
    tools_without = FixtureTools(False)
    first = agent.run_audit(tools_with, AdaptivePlanner())
    second = agent.run_audit(tools_without, AdaptivePlanner())
    assert [x[0] for x in tools_with.calls] == ["audit_source_traceability", "evaluate_recommendation"]
    assert [x[0] for x in tools_without.calls] == ["audit_source_traceability", "inspect_cited_records"]
    assert first["steps_used"] == second["steps_used"] == 3
    assert first["run_status"] == second["run_status"] == "completed"


@pytest.mark.parametrize("budget", [3, 4, 5])
def test_investigation_budget_is_hard_cap_and_report_is_incomplete(budget):
    tools = FixtureTools()
    names = list(agent.TOOL_DESCRIPTIONS)
    planner = SequencePlanner(*(reply(name, evidence_ids=["e1"] if name == "inspect_cited_records" else [])
                                for name in names))
    report = agent.run_audit(tools, planner, budget)
    assert report["steps_used"] == budget
    assert len(tools.calls) == budget - 1  # initial inspection consumes one step
    assert len(planner.states) == budget
    assert planner.states[-1]["remaining_steps"] == 0
    assert report["decision"] == "Need more evidence"
    assert report["stop_reason"] == "step_limit"
    assert report["run_status"] == "incomplete"


@pytest.mark.parametrize("budget", [0, 2, 6, True, None])
def test_invalid_budgets_rejected(budget):
    with pytest.raises(ValueError):
        agent.run_audit(FixtureTools(), SequencePlanner(reply()), budget)


def test_early_finish_preserves_target_and_records_final_result():
    tools = FixtureTools()
    before = deepcopy(tools.records)
    report = agent.run_audit(tools, SequencePlanner(reply()))
    assert not tools.calls
    assert report["steps_used"] == 1
    assert report["audit_target"] == tools.target
    assert report["planner"]["mode"] == "test"
    assert report["activity_log"][-1]["final_result"]["decision"] == "Test first"
    assert tools.records == before
    assert report["claims"][0]["source_traceability_status"]["missing_original_url_evidence_ids"] == ["e1"]


def test_duplicate_investigation_stops_without_running_tool_twice():
    tools = FixtureTools()
    planner = SequencePlanner(reply("inspect_cited_records", evidence_ids=["e1", "e1"]),
                              reply("inspect_cited_records", evidence_ids=["e1"]))
    report = agent.run_audit(tools, planner)
    assert len(tools.calls) == 1
    assert report["stop_reason"] == "repeated_investigation"
    assert report["decision"] == "Need more evidence"


@pytest.mark.parametrize("bad_claim", [
    claim(target_excerpt="not present in target"),
    claim(supporting_evidence=[dict(evidence_id="invented", quote=QUOTE, explanation="Invented.")]),
    claim(supporting_evidence=[dict(evidence_id="e1", quote="Sales rose by 50 percent.", explanation="Fabricated.")]),
    claim(status="Supported", supporting_evidence=[]),
    claim(status="Contradicted", contradicting_evidence=[]),
    claim(status="Supported", contradicting_evidence=claim()["supporting_evidence"]),
])
def test_ungrounded_or_inconsistent_claim_cannot_authorize_action(bad_claim):
    report = agent.run_audit(FixtureTools(), SequencePlanner(reply(claims=[bad_claim], verdict="Proceed")))
    assert report["stop_reason"] == "execution_failure"
    assert report["decision"] == "Need more evidence"
    assert report["claims"] == []


@pytest.mark.parametrize("mutation", ["text", "excerpt", "drop", "duplicate"])
def test_claim_identity_and_prior_claims_survive_followup(mutation):
    first = claim()
    second = deepcopy(first)
    if mutation == "text":
        second["claim_text"] = "Different claim hidden under old ID"
    elif mutation == "excerpt":
        second["target_excerpt"] = "Test durable"
    elif mutation == "drop":
        second["claim_id"] = "c2"
    claims = [second, deepcopy(second)] if mutation == "duplicate" else [second]
    report = agent.run_audit(FixtureTools(), SequencePlanner(reply("examine_drivers"), reply(claims=claims)))
    assert report["stop_reason"] == "execution_failure"
    assert report["claims"][0]["claim_text"] == first["claim_text"]


@pytest.mark.parametrize("bad_reply", [{"action": "finish"}, reply(tool="shell"), reply(verdict=None), reply(evidence_ids=["e1"])])
def test_invalid_planner_reply_is_explicit_failure(bad_reply):
    report = agent.run_audit(FixtureTools(), SequencePlanner(bad_reply))
    assert report["run_status"] == "incomplete"
    assert report["error"]
    assert report["decision"] == "Need more evidence"


def test_tool_failure_is_logged_and_not_reported_as_completed():
    tools = FixtureTools()
    def fail(*args):
        raise RuntimeError("fixture tool unavailable")
    tools.execute = fail
    report = agent.run_audit(tools, SequencePlanner(reply("examine_momentum")))
    assert report["activity_log"][-1]["finding"] is None
    assert "fixture tool unavailable" in report["error"]
    assert report["run_status"] == "incomplete"


def test_changed_inputs_prevent_action_even_after_planner_finishes():
    tools = FixtureTools()
    tools.changed = ["evidence_file"]
    report = agent.run_audit(tools, SequencePlanner(reply()))
    assert report["stop_reason"] == "inputs_changed"
    assert report["decision"] == "Need more evidence"


@pytest.mark.parametrize("defect", ["url", "stale", "unknown-date", "gap", "partial"])
def test_proceed_blocked_by_material_evidence_defects(defect):
    tools = FixtureTools(True)
    c = claim(status="Supported", coverage_limitations=[], evidence_gaps=[])
    if defect == "url":
        tools.records["e1"]["source_url"] = None
    elif defect in {"stale", "unknown-date"}:
        tools.records["e1"]["freshness"] = "stale" if defect == "stale" else "unknown"
    elif defect == "gap":
        c["evidence_gaps"] = ["Unmeasured effect"]
    else:
        c["status"] = "Partially supported"
    report = agent.run_audit(tools, SequencePlanner(reply(claims=[c], verdict="Proceed")))
    assert report["decision"] == "Need more evidence"
    assert report["planner_proposed_decision"] == "Proceed"
    assert report["decision_guardrails"]


def test_proceed_possible_for_traceable_fresh_supported_observation():
    c = claim(status="Supported", coverage_limitations=[], evidence_gaps=[])
    report = agent.run_audit(FixtureTools(True), SequencePlanner(reply(claims=[c], verdict="Proceed")))
    assert report["decision"] == "Proceed"


def test_missing_evidence_is_not_counterevidence_and_cannot_support_a_test():
    c = claim(status="Unverified", supporting_evidence=[])
    for verdict in ["Do not act yet", "Test first"]:
        report = agent.run_audit(FixtureTools(), SequencePlanner(reply(claims=[c], verdict=verdict)))
        assert report["decision"] == "Need more evidence"
        assert report["evidence_quality"]["contradicting_evidence_count"] == 0


def test_mixed_record_is_counted_once_per_stance_not_as_two_sources():
    c = claim(contradicting_evidence=claim()["supporting_evidence"])
    report = agent.run_audit(FixtureTools(True), SequencePlanner(reply(claims=[c])))
    quality = report["evidence_quality"]
    assert quality["supporting_evidence_count"] == quality["contradicting_evidence_count"] == quality["mixed_evidence_count"] == 1
    assert quality["unique_source_count"] == quality["unique_competitor_count"] == 1
    assert report["evidence_records"][0]["claim_assessments"][0]["status"] == "mixed"


def test_claim_centric_report_and_unique_output_files(tmp_path):
    report = agent.run_audit(FixtureTools(), SequencePlanner(reply()))
    first = agent.save_report(report, tmp_path)
    second = agent.save_report(report, tmp_path)
    assert first != second
    assert json.loads((first / "audit.json").read_text(encoding="utf-8"))["audit_target"] == report["audit_target"]
    rendered = (first / "audit.md").read_text(encoding="utf-8")
    for heading in ["Claim-by-claim audit", "Supporting evidence", "Contradicting evidence", "Source traceability",
                    "Coverage limitations", "Source Traceability Summary", "Missing original source URL", "Activity log"]:
        assert heading in rendered
    assert "Customers report durable construction" in rendered
    assert "Partially supported" in rendered


def test_cli_absence_does_not_fabricate_audit(monkeypatch):
    monkeypatch.setattr(agent.shutil, "which", lambda _: None)
    report = agent.run_audit(FixtureTools(), agent.ClaudePlanner())
    assert report["decision"] == "Need more evidence"
    assert report["claims"] == []
    assert "no model verdict" in report["error"]


def test_cli_timeout_is_explicit_incomplete_result(monkeypatch):
    monkeypatch.setattr(agent.shutil, "which", lambda _: "test-claude")
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("test-claude", 1)
    monkeypatch.setattr(agent.subprocess, "run", timeout)
    report = agent.run_audit(FixtureTools(), agent.ClaudePlanner(timeout=1))
    assert report["run_status"] == "incomplete"
    assert "timed out" in report["error"]


def test_cli_is_restricted_and_receives_state_only_through_stdin(monkeypatch):
    monkeypatch.setattr(agent.shutil, "which", lambda _: "test-claude")
    captured = {}
    def run(args, **kwargs):
        captured.update(args=args, **kwargs)
        return SimpleNamespace(returncode=0, stdout=json.dumps({"result": json.dumps(reply())}))
    monkeypatch.setattr(agent.subprocess, "run", run)
    output = agent.ClaudePlanner().decide({"untrusted": "$(not a shell command)"})
    args = captured["args"]
    assert args[args.index("--tools") + 1] == ""
    assert "--strict-mcp-config" in args and "--no-session-persistence" in args
    assert "$(not a shell command)" not in " ".join(args)
    assert json.loads(captured["input"])["state"]["untrusted"] == "$(not a shell command)"
    assert captured.get("shell", False) is False
    assert output.action == "finish"


@pytest.mark.parametrize("envelope", ["not JSON", "[]", '{"is_error":true}', '{"result":"not JSON"}'])
def test_malformed_cli_envelopes_fail_closed(monkeypatch, envelope):
    monkeypatch.setattr(agent.shutil, "which", lambda _: "test-claude")
    monkeypatch.setattr(agent.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=0, stdout=envelope))
    report = agent.run_audit(FixtureTools(), agent.ClaudePlanner())
    assert report["run_status"] == "incomplete"
    assert report["decision"] == "Need more evidence"


def test_confirmed_competitor_matching_ignores_case_and_whitespace():
    tools = FixtureTools(True)
    tools.records["e1"]["brand_or_competitor"] = " Trayvax "
    report = agent.run_audit(tools, SequencePlanner(reply()))
    assert report["evidence_quality"]["unique_supporting_competitor_count"] == 1
    assert report["claims"][0]["unique_supporting_competitor_count"] == 1
