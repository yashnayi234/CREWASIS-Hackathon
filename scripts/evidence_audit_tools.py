"""Read-only audit adapters. No imports from api.main and no database connections.

Metadata comes from stored fields, never from the planner. An observation date
is not silently promoted to a publication or capture date. Counts describe
stored records, not the number of reviews mentioned inside aggregate text.
"""

from datetime import date, datetime
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit, urlunsplit

from api.contracts import Evidence
from api.intake import load_observations, load_recommendation
from api.projects import resolve_project_paths
from intelligence.analogs import extract_outcome_analogs
from intelligence.drivers import get_causal_drivers
from intelligence.recommendations import score_action
from intelligence.velocity import evaluate_competitor_evidence


TOOL_DESCRIPTIONS = {
    "inspect_cited_records": "Read exact record content. Supply evidence_ids.",
    "audit_source_traceability": "Inspect recorded URLs, dates, identity and coverage. Supply evidence_ids or [] for all.",
    "examine_drivers": "Read existing interpretations; these are not independent evidence. No evidence_ids.",
    "examine_momentum": "Check peer measurement coverage and review/social signal limitations. No evidence_ids.",
    "inspect_outcome_analogs": "Check stored comparable outcomes; no new research. No evidence_ids.",
    "evaluate_recommendation": "Score the unchanged audit target with existing formulas. No evidence_ids.",
}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def original_url(value):
    """Accept only explicitly stored HTTP(S) URLs, not domains inferred from text."""
    if not isinstance(value, str) or any(c.isspace() for c in value):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            return None
        return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path, parsed.query, ""))
    except ValueError:
        return None


def date_info(value, today):
    if not isinstance(value, str):
        return None, None
    try:
        parsed = date.fromisoformat(value) if len(value) == 10 else datetime.fromisoformat(value).date()
    except ValueError:
        return None, None
    return parsed.isoformat(), (today - parsed).days


def normalize_record(raw, today, stale_days):
    content = raw.get("content", "")
    tag = re.search(r"\[src=[^|\]]+\|brand=([^|\]]+)\|platform=([^\]]+)\]", content)
    platform = raw.get("platform") or raw.get("source_platform")
    brand = raw.get("competitor") or raw.get("brand")
    if tag:
        brand = brand or tag[1]
        platform = platform or tag[2]
    source = raw.get("source", "unknown")
    if not platform and source == "shopify_catalog_audit":
        platform = "Shopify"
    if not platform and source.lower() in {"trustpilot", "judge.me", "stamped.io", "loox.io"}:
        platform = source
    source_type = raw.get("source_type") or raw.get("type", "unknown")
    if source == "shopify_catalog_audit":
        source_type = "catalog_summary"
    elif source == "review_platform_audit" or source == "trustpilot":
        source_type = "review_summary"
    url = original_url(raw.get("source_url"))
    source_date, age = date_info(raw.get("source_date") or raw.get("posted_at"), today)
    capture_date, capture_age = date_info(raw.get("capture_date") or raw.get("collected_at"), today)
    observed_date, observed_age = date_info(raw.get("observed_at"), today)
    freshness = "unknown" if age is None else "future_date" if age < 0 else "stale" if age > stale_days else "within_threshold"
    limitations = []
    if not url:
        limitations.append("Missing original source URL; source label and evidence ID do not establish an original source.")
    if not source_date:
        limitations.append("Original source date unknown; observation/capture recency does not establish source freshness.")
    if not capture_date:
        limitations.append("Capture date not explicitly recorded.")
    if freshness == "future_date":
        limitations.append("Source date is in the future relative to the audit date.")
    if freshness == "stale":
        limitations.append(f"Source older than the declared {stale_days}-day audit threshold.")
    if source_type.endswith("summary"):
        limitations.append("Aggregate summary: counted as one evidence record, not as independently audited reviews/products.")
    identities = (["url:" + url] if url else [])
    if platform and isinstance(raw.get("original_source_id"), str) and raw["original_source_id"].strip():
        identities.append(f"id:{platform}:{raw['original_source_id']}")
    return {
        "evidence_id": raw["evidence_id"], "content": content,
        "source_label": source, "source_platform": platform or "Unknown",
        "source_url": url, "source_url_status": "Recorded, not live-verified" if url else "Missing original source URL",
        "url_scope": raw.get("source_url_scope", "unspecified") if url else "missing",
        "source_date": source_date, "capture_date": capture_date,
        "recorded_observation_date": observed_date, "source_age_days": age,
        "capture_age_days": capture_age, "observation_age_days": observed_age,
        "source_type": source_type, "brand_or_competitor": brand,
        "freshness": freshness, "coverage_limitations": limitations,
        # A namespaced upstream ID is acceptable, but our own evidence_id is not.
        "source_identity": identities[0] if identities else None,
        "source_identity_aliases": identities,
        "claim_assessments": [],
    }


def reconcile_source_identities(records):
    """A recorded upstream ID can connect records with/without a URL.

Keep both identifiers so a URL-only third record also joins the same source;
choosing just one identifier would inflate the count. No text-based guesses.
"""
    parent = {}
    def find(key):
        parent.setdefault(key, key)
        if parent[key] != key:
            parent[key] = find(parent[key])
        return parent[key]
    for record in records:
        aliases = record.get("source_identity_aliases", [])
        for alias in aliases:
            parent[find(alias)] = find(aliases[0])
    for record in records:
        aliases = record.get("source_identity_aliases", [])
        record["source_identity"] = find(aliases[0]) if aliases else None


def traceability_summary(records, stale_days):
    # Work on copies to keep summary generation itself observational.
    copied = [dict(r) for r in records]
    reconcile_source_identities(copied)
    identities = {r["source_identity"] for r in copied if r["source_identity"]}
    return {
        "total_audited_evidence_records": len(records),
        "records_with_original_source_urls": sum(r["source_url"] is not None for r in records),
        "records_missing_original_urls": sum(r["source_url"] is None for r in records),
        "unique_identifiable_sources": len(identities),
        "records_with_unresolved_source_identity": sum(not r["source_identity"] for r in records),
        "source_types_represented": sorted({r["source_type"] for r in records}),
        "unknown_source_date_count": sum(r["source_date"] is None for r in records),
        "unknown_capture_date_count": sum(r["capture_date"] is None for r in records),
        "stale_source_count": sum(r["freshness"] == "stale" for r in records),
        "future_source_date_count": sum(r["freshness"] == "future_date" for r in records),
        "freshness_criterion": f"Source publication date older than {stale_days} days at audit time; unknown dates are not classified as fresh.",
        "counting_note": "Counts cover the inspected evidence inventory, including contextual/unassigned records; they do not imply every record supports a claim or the audit completed. Identifiable sources are a lower bound, not proof of independence. Collection URLs may cover multiple items; aggregate review totals are not independent audited records.",
    }


class AuditTools:
    def __init__(self, root, project="ridge-wallet", recommendation_index=1, today=None, stale_days=90):
        if isinstance(stale_days, bool) or not isinstance(stale_days, int) or stale_days < 1:
            raise ValueError("stale_days must be a positive integer")
        if isinstance(recommendation_index, bool) or not isinstance(recommendation_index, int) or recommendation_index < 1:
            raise ValueError("recommendation_index must be a positive integer")
        self.root = Path(root).resolve()
        self.project = project
        self.today = today or date.today()
        self.stale_days = stale_days
        self.paths = resolve_project_paths(project, root_dir=self.root)
        self.input_fingerprints = {}
        self.input_paths = {}
        for key in ("input_file", "evidence_file", "posts_file", "drivers_file", "cadence_file", "recommendations_file"):
            self._track(key, self.paths[key])
        self.peer_path = self.paths["fixtures_dir"] / "peer_config.json"
        self._track("peers", self.peer_path)
        self.base = load_recommendation(self.paths["input_file"])
        payload = json.loads(self.paths["recommendations_file"].read_text(encoding="utf-8"))
        candidates = payload.get("recommendations", [])
        if recommendation_index > len(candidates):
            raise ValueError("No saved recommendation at that 1-based index")
        candidate = candidates[recommendation_index - 1]
        if not isinstance(candidate, dict) or not isinstance(candidate.get("action"), str) or not candidate["action"].strip():
            raise ValueError("Saved recommendation has no action text")
        if not isinstance(candidate.get("evidence_ids", []), list) or any(not isinstance(i, str) for i in candidate.get("evidence_ids", [])):
            raise ValueError("Saved recommendation evidence_ids must be a list of strings")
        self.candidate = candidate
        self.target = {"project": project, "file": str(self.paths["recommendations_file"].resolve()),
                       "recommendation_index": recommendation_index, "fingerprint": fingerprint(candidate),
                       "saved_recommendation": candidate}
        raw = json.loads(self.paths["evidence_file"].read_text(encoding="utf-8"))
        self.evidence = [Evidence.model_validate(r) for r in raw]
        self.records = {r["evidence_id"]: normalize_record(r, self.today, stale_days) for r in raw}
        if len(self.records) != len(raw):
            raise ValueError("Duplicate evidence IDs; audit cannot disambiguate citations")
        self.observations = load_observations(self.paths["posts_file"]) if self.paths["posts_file"].exists() else []
        for obs in self.observations:
            item = obs.model_dump()
            item.update(evidence_id=f"post:{obs.competitor}:{obs.platform}:{obs.post_id}",
                        source=obs.platform, content=json.dumps(item, ensure_ascii=False))
            if item["evidence_id"] in self.records:
                raise ValueError("Duplicate observation/evidence ID")
            self.records[item["evidence_id"]] = normalize_record(item, self.today, stale_days)
        reconcile_source_identities(list(self.records.values()))
        peers = json.loads(self.peer_path.read_text(encoding="utf-8")) if self.peer_path.exists() else {"peers": []}
        self.peer_names = [p["competitor"] for p in peers["peers"]]

    def _track(self, key, path):
        self.input_paths[key] = path
        self.input_fingerprints[key] = hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None

    def changed_inputs(self):
        return [key for key, path in self.input_paths.items()
                if (hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None) != self.input_fingerprints[key]]

    def inspect_project(self):
        return {"target": self.target, "brand": self.base.brand, "confirmed_competitors": self.peer_names,
                "records": list(self.records.values()),
                "missing_target_citations": sorted(set(self.candidate.get("evidence_ids", [])) - self.records.keys()),
                "available_tools": TOOL_DESCRIPTIONS,
                "note": "All records are an inspected inventory, not automatically support for this recommendation. Tools examine saved data only; no fresh research is performed."}

    def _drivers(self):
        # No category-specific keyword fallback when no saved drivers exist.
        return get_causal_drivers(self.evidence, drivers_path=self.paths["drivers_file"]) if self.paths["drivers_file"].exists() else []

    def _momentum(self):
        return evaluate_competitor_evidence(self.observations, self.peer_names, self.base.signal.topic,
                                            reference_date=self.today, cadence_path=self.paths["cadence_file"])

    def execute(self, tool, evidence_ids=None):
        if tool not in TOOL_DESCRIPTIONS:
            raise ValueError(f"Tool not allowed: {tool}")
        ids = evidence_ids or []
        if any(i not in self.records for i in ids):
            raise ValueError("Tool requested an unknown evidence ID")
        if tool not in {"inspect_cited_records", "audit_source_traceability"} and ids:
            raise ValueError("This tool does not accept evidence_ids")
        if tool == "inspect_cited_records":
            if not ids:
                raise ValueError("inspect_cited_records requires evidence_ids")
            return {"records": [self.records[i] for i in dict.fromkeys(ids)]}
        if tool == "audit_source_traceability":
            records = [self.records[i] for i in dict.fromkeys(ids)] if ids else list(self.records.values())
            return {"records": records, "summary": traceability_summary(records, self.stale_days)}
        if tool == "examine_drivers":
            return {"drivers": self._drivers(), "limitation": "Derived interpretations, not independent evidence or causal proof."}
        if tool == "examine_momentum":
            return {"result": self._momentum().model_dump(),
                    "limitation": "No collected posts does not establish actual inactivity. Review cadence is theme-agnostic and may use a narrow sample."}
        if tool == "inspect_outcome_analogs":
            analogs = extract_outcome_analogs(self.evidence)
            return {"analogs": [a.model_dump() for a in analogs], "count": len(analogs),
                    "evidence_ids": [e.evidence_id for e in self.evidence if e.type == "outcome_analog" and e.analog is not None],
                    "limitation": "Presence is not proof of comparability; inspect action, category and outcome_known."}
        score = score_action(self.base, self.candidate["action"], self.candidate.get("evidence_ids", []),
                             self.evidence, self._drivers(), self._momentum())
        return {"result": {k: v.model_dump() if hasattr(v, "model_dump") else v for k, v in score.items()},
                "limitation": "Existing scenario scoring does not verify claim wording or predict a measured causal effect; a positive lift alone cannot authorize Proceed."}
