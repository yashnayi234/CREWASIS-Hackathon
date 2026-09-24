"""Audit adapters: provenance honesty, distinct-source counts and Ridge parity."""

from datetime import date
import hashlib
import json
from pathlib import Path
import sqlite3

import pytest

from scripts.evidence_audit_tools import (
    AuditTools, normalize_record, original_url, traceability_summary,
)
from intelligence.drivers import get_causal_drivers
from intelligence.recommendations import score_action
from intelligence.velocity import evaluate_competitor_evidence

ROOT = Path(__file__).resolve().parent.parent
TODAY = date(2026, 9, 24)


def record(evidence_id="e1", **updates):
    raw = dict(evidence_id=evidence_id, source="review_platform_audit", type="consumer_discussion",
               content="Published review summary for a peer.", observed_at="2026-09-22", relevance=0.85)
    raw.update(updates)
    return normalize_record(raw, TODAY, 90)


def test_observation_date_is_not_publication_or_capture_date():
    r = record()
    assert r["recorded_observation_date"] == "2026-09-22"
    assert r["source_date"] is r["capture_date"] is r["source_age_days"] is None
    assert r["freshness"] == "unknown"
    assert r["source_url_status"] == "Missing original source URL"
    summary = traceability_summary([r], 90)
    assert summary["unknown_source_date_count"] == summary["unknown_capture_date_count"] == 1
    assert summary["stale_source_count"] == summary["unique_identifiable_sources"] == 0


def test_explicit_dates_have_separate_ages_and_staleness():
    r = record(source_date="2026-05-01", capture_date="2026-09-23T12:00:00Z")
    assert r["source_age_days"] == 146
    assert r["capture_age_days"] == 1
    assert r["freshness"] == "stale"
    assert traceability_summary([r], 90)["stale_source_count"] == 1


@pytest.mark.parametrize("value", ["garbage", "2026-99-22", "2026-09-22FAKE", None, 20260922])
def test_invalid_source_dates_stay_unknown(value):
    r = record(source_date=value)
    assert r["source_date"] is None
    assert r["freshness"] == "unknown"


def test_future_source_dates_are_not_fresh():
    r = record(source_date="2026-10-01")
    summary = traceability_summary([r], 90)
    assert r["freshness"] == "future_date"
    assert summary["future_source_date_count"] == 1
    assert summary["stale_source_count"] == 0


@pytest.mark.parametrize("url", [None, "example.com", "javascript:alert(1)", "file:///a", "https://user:secret@example.com/a", "https://example.com/a b"])
def test_no_url_is_inferred_or_unsafe_url_promoted(url):
    assert original_url(url) is None


def test_duplicate_urls_count_once_and_fragments_do_not_split_sources():
    records = [record("e1", source_url="https://EXAMPLE.com/review/123#top"),
               record("e2", source_url="https://example.com/review/123#quote"), record("e3")]
    summary = traceability_summary(records, 90)
    assert summary["total_audited_evidence_records"] == 3
    assert summary["records_with_original_source_urls"] == 2
    assert summary["records_missing_original_urls"] == 1
    assert summary["unique_identifiable_sources"] == 1


def test_upstream_id_connects_url_missing_and_url_only_records():
    records = [record("e1", platform="review-platform", original_source_id="review-123", source_url="https://example.com/review/123"),
               record("e2", platform="review-platform", original_source_id="review-123"),
               record("e3", source_url="https://example.com/review/123")]
    before = json.dumps(records, sort_keys=True)
    summary = traceability_summary(records, 90)
    assert summary["unique_identifiable_sources"] == 1
    assert summary["records_missing_original_urls"] == 1
    assert summary["records_with_unresolved_source_identity"] == 0
    assert json.dumps(records, sort_keys=True) == before


def test_source_labels_and_internal_evidence_ids_do_not_establish_identity():
    records = [record("e1", source="trustpilot"), record("e2", source="trustpilot")]
    summary = traceability_summary(records, 90)
    assert summary["unique_identifiable_sources"] == 0
    assert summary["records_with_unresolved_source_identity"] == 2


def test_structured_tags_expose_platform_competitor_without_fabricating_url():
    r = record(content="60 published reviews. [src=review_platform_audit|brand=trayvax|platform=stamped.io]")
    assert r["source_platform"] == "stamped.io"
    assert r["brand_or_competitor"] == "trayvax"
    assert r["source_type"] == "review_summary"
    assert r["source_url"] is None
    assert traceability_summary([r], 90)["total_audited_evidence_records"] == 1


def test_ridge_tools_read_only_and_score_matches_existing_functions(monkeypatch):
    paths = list((ROOT / "projects/ridge-wallet").rglob("*.json"))
    before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    def forbidden(*args, **kwargs):
        raise AssertionError("Audit must not connect to any database")
    monkeypatch.setattr(sqlite3, "connect", forbidden)
    tools = AuditTools(ROOT, today=TODAY)
    assert tools.target["recommendation_index"] == 1
    assert tools.target["saved_recommendation"]["action"].startswith("Test product-page")
    assert len(tools.records) == 5
    summary = tools.execute("audit_source_traceability")["summary"]
    assert summary["records_with_original_source_urls"] == 0
    assert summary["records_missing_original_urls"] == summary["unknown_source_date_count"] == 5
    assert tools.execute("inspect_outcome_analogs")["count"] == 0
    assert len(tools.execute("examine_drivers")["drivers"]) == 5
    momentum = evaluate_competitor_evidence(tools.observations, tools.peer_names, tools.base.signal.topic,
                                           reference_date=TODAY, cadence_path=tools.paths["cadence_file"])
    assert tools.execute("examine_momentum")["result"] == momentum.model_dump()
    drivers = get_causal_drivers(tools.evidence, drivers_path=tools.paths["drivers_file"])
    baseline = score_action(tools.base, tools.candidate["action"], tools.candidate["evidence_ids"], tools.evidence, drivers, momentum)
    actual = tools.execute("evaluate_recommendation")["result"]
    assert actual["simulation"] == baseline["simulation"].model_dump()
    assert actual["confidence"] == baseline["confidence"].model_dump()
    assert actual["simulation"]["expected"] == 0.057
    assert actual["confidence"]["verdict"] == "low"
    assert tools.changed_inputs() == []
    assert {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths} == before


@pytest.mark.parametrize("tool, ids", [("shell", []), ("inspect_cited_records", []),
                                      ("inspect_cited_records", ["made-up"]), ("examine_drivers", ["ev-real-001"])])
def test_allowlist_and_tool_arguments(tool, ids):
    tools = AuditTools(ROOT, today=TODAY)
    with pytest.raises(ValueError):
        tools.execute(tool, ids)


@pytest.mark.parametrize("project", ["../ridge-wallet", "../../data", "ridge/wallet"])
def test_project_path_traversal_rejected(project):
    with pytest.raises(ValueError):
        AuditTools(ROOT, project=project)


def test_saved_target_index_invalid_and_threshold_invalid():
    for index in [0, -1, 99, True]:
        with pytest.raises(ValueError):
            AuditTools(ROOT, recommendation_index=index)
    with pytest.raises(ValueError):
        AuditTools(ROOT, stale_days=0)


def test_missing_saved_drivers_does_not_invoke_category_specific_fallback(tmp_path):
    source = ROOT / "projects/ridge-wallet"
    dest = tmp_path / "projects/ridge-wallet"
    for relative in ["data/evidence.json", "data/recommendations.json", "fixtures/mock_input.json"]:
        target = dest / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((source / relative).read_bytes())
    tools = AuditTools(tmp_path, today=TODAY)
    assert tools.execute("examine_drivers")["drivers"] == []
    (dest / "data/evidence.json").write_text("[]", encoding="utf-8")
    assert tools.changed_inputs() == ["evidence_file"]
