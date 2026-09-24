"""FastAPI app, one endpoint per Engineer 1 stage (spec section 14).

Local integration surface for Engineer 2's side to pull from --
not required for the demo path itself, which can call the module
functions directly. Every route here reads fixtures or the SQLite
evidence store. Existing read routes remain offline. The explicitly requested
POST /audits/recommendation optionally invokes the external planner through the
existing audit agent; dashboard loading never invokes it.
"""

import json
from pathlib import Path
from threading import Lock
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from api.collection import append_to_dataset, load_observations, record_observation
from api.contracts import CompetitorObservation, DecisionOutput, Evidence, ProvenanceRecord, Recommendation
from api.evidence_store import (
    connect,
    insert_competitor_post,
    insert_signal,
    provenance_for_post,
    provenance_for_signal,
)
from api.intake import load_evidence, load_recommendation
from api.peers import PeerCandidateSet, PeerConfig, load_peer_candidates, load_peer_config, save_peer_candidates
from api.projects import (
    create_project,
    ensure_default_project,
    get_project,
    list_projects,
    resolve_project_paths,
)
from starlette.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures"
DATA = ROOT / "data"
# The PROJECT REGISTRY (the `projects` table -- brand/category/created_at
# for every project) lives in exactly one shared DB, because listing all
# projects has to look across all of them. This is unchanged from before.
DB_PATH = ROOT / "data" / "evidence.db"
DB_PATH.parent.mkdir(exist_ok=True)

app = FastAPI(title="CREWASIS Evidence Layer -- Evidence Acquisition")
# Local demo server: at most one model audit per process, with no request queue.
AUDIT_LOCK = Lock()


@app.exception_handler(ValueError)
async def value_error_handler(request: Request, exc: ValueError):
    # Covers resolve_project_paths' slug validation (path traversal guard)
    # and any other input-validation ValueError raised inside a route --
    # a bad request, not a server bug, so 400 not an unhandled 500.
    return JSONResponse(status_code=400, content={"detail": str(exc)})


def get_conn():
    """Connection to the shared project REGISTRY DB only. Never use this
    for signals/competitor_posts/analysis_runs -- use get_project_conn()."""
    return connect(DB_PATH)


def resolve_db_path_for_project(project: str) -> Path:
    """The one place that decides which physical SQLite file a project's
    signals/competitor_posts/analysis_runs live in.

    hostage-tape/default routes through the module-level `DB_PATH` global
    -- not resolve_project_paths' recomputed path -- specifically so that
    tests which do `monkeypatch.setattr(main, "DB_PATH", tmp_path / ...)`
    (the established isolated_db pattern in test_main.py/
    test_project_endpoints.py) still isolate the default project too.
    Recomputing hostage-tape's path independently here was a real bug: it
    silently bypassed that monkeypatch and let a live test write a row
    straight into the real production data/evidence.db (found by a
    code-reviewer pass, confirmed live -- the polluting row has since been
    removed, see TASKS.md). Every other project still gets its own file
    via resolve_project_paths, so cross-project ID collisions still can't
    happen.
    """
    if project in ("default", "hostage-tape"):
        return DB_PATH
    paths = resolve_project_paths(project, root_dir=ROOT)
    paths["data_dir"].mkdir(parents=True, exist_ok=True)
    return paths["db_file"]


def get_project_conn(project: str = "hostage-tape"):
    """Connection to ONE project's own signals/competitor_posts/analysis_runs.

    Each non-default project gets its own SQLite file (see
    resolve_project_paths' "db_file") specifically so that two different
    projects' evidence_ids (e.g. both producing "ev-real-001") can never
    collide -- the schema's primary keys aren't project-scoped, so a
    shared DB would silently let one project's data overwrite another's.
    """
    return connect(resolve_db_path_for_project(project))


class ProjectInput(BaseModel):
    brand: str
    category: str
    website_url: Optional[str] = None
    recommendation_text: Optional[str] = None


@app.on_event("startup")
def startup_event():
    conn = get_conn()
    ensure_default_project(conn)


@app.get("/projects")
def api_list_projects():
    conn = get_conn()
    ensure_default_project(conn)
    return list_projects(conn)


@app.post("/projects", status_code=201)
def api_create_project(body: ProjectInput):
    conn = get_conn()
    return create_project(
        conn=conn,
        brand=body.brand,
        category=body.category,
        website_url=body.website_url,
        recommendation_text=body.recommendation_text,
        root_dir=ROOT,
    )


@app.get("/recommendation", response_model=Recommendation)
def get_recommendation(project: str = "hostage-tape"):
    paths = resolve_project_paths(project, root_dir=ROOT)
    if paths["input_file"].exists():
        return load_recommendation(paths["input_file"])
    # Fallback: construct from project DB record when fixture is missing
    conn = get_conn()
    proj = get_project(conn, project)
    if not proj:
        raise HTTPException(status_code=404, detail=f"Project '{project}' not found")
    from api.contracts import Signal
    return Recommendation(
        recommendation_id="rec-001",
        brand=proj["brand"],
        category=proj["category"],
        action=proj.get("recommendation_text", f"Evaluate growth opportunities for {proj['brand']}"),
        hazra_score=0.80,
        signal=Signal(
            topic=proj["slug"].replace("-", "_"),
            trend_stage="accelerating",
        ),
    )


@app.get("/evidence", response_model=list[Evidence])
def get_evidence(source: str = "mock", project: str = "hostage-tape"):
    paths = resolve_project_paths(project, root_dir=ROOT)
    path = paths["evidence_file"] if source == "real" else paths["mock_evidence_file"]
    if not path.exists():
        return []
    return load_evidence(path)


@app.get("/observations", response_model=list[CompetitorObservation])
def get_observations(source: str = "mock", project: str = "hostage-tape"):
    paths = resolve_project_paths(project, root_dir=ROOT)
    path = paths["posts_file"] if source == "real" else paths["mock_competitors_file"]
    if not path.exists():
        return []
    return load_observations(path)


@app.get("/peers", response_model=PeerConfig)
def get_peers(project: str = "hostage-tape"):
    paths = resolve_project_paths(project, root_dir=ROOT)
    peer_path = paths["fixtures_dir"] / "peer_config.json"
    if peer_path.exists():
        return load_peer_config(peer_path)
    # New projects with no peer config yet -- empty peer list, not a crash.
    # A real PeerConfig instance (not a raw dict) so direct Python callers
    # (e.g. get_analysis) can access .peers without a type mismatch.
    return PeerConfig(category="unconfigured", peers=[])


@app.post("/peers", response_model=PeerConfig)
def set_peers(config: PeerConfig, project: str = "hostage-tape"):
    """Save a project's confirmed peer set (Stage 2: assisted peer discovery).

    This is the *confirm* half only -- no network call, no auto-selection.
    Per spec (api/peers.py docstring, M5): peer selection is product logic
    performed by a person. Candidates may come from a human's own research
    or from an assisted lookup (e.g. an agent's WebSearch pass) run outside
    this endpoint -- either way, a human reviews and submits the final list
    here. validate_peer_count() enforces the same 2-3 peer rule the CLI/file
    path already enforces, so this can't silently save a malformed set.
    """
    try:
        config.validate_peer_count()
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    paths = resolve_project_paths(project, root_dir=ROOT)
    paths["fixtures_dir"].mkdir(parents=True, exist_ok=True)
    peer_path = paths["fixtures_dir"] / "peer_config.json"
    peer_path.write_text(json.dumps(config.model_dump(), indent=2))
    return config


@app.get("/peers/candidates")
def get_peer_candidates(project: str = "hostage-tape"):
    """The *suggest* half of Stage 2 (assisted peer discovery).

    Returns whatever candidate peers have been researched for this project
    so far -- today that research is agent-assisted (a WebSearch pass run
    by whoever is operating this repo, saved via POST /peers/candidates
    below); the endpoint shape is deliberately identical to what an
    automated search/LLM-API integration would populate later, so wiring
    one in is a drop-in replacement for the research step, not a new
    contract. Returns an empty candidate list (not an error) if nothing's
    been researched yet -- the frontend shows a "not researched yet" state
    for that, not a broken page.
    """
    paths = resolve_project_paths(project, root_dir=ROOT)
    candidates_path = paths["fixtures_dir"] / "peer_candidates.json"
    result = load_peer_candidates(candidates_path)
    if result is None:
        return {"category": "unresearched", "researched_at": None, "candidates": []}
    return result


@app.post("/peers/candidates", response_model=PeerCandidateSet)
def set_peer_candidates(candidate_set: PeerCandidateSet, project: str = "hostage-tape"):
    """Save a batch of researched-but-unconfirmed peer candidates.

    Never read by the analysis pipeline -- only /peers (the confirmed set)
    is. This just gives the frontend something to show in the "review
    candidates" step before a human confirms via POST /peers.
    """
    paths = resolve_project_paths(project, root_dir=ROOT)
    paths["fixtures_dir"].mkdir(parents=True, exist_ok=True)
    save_peer_candidates(paths["fixtures_dir"] / "peer_candidates.json", candidate_set)
    return candidate_set


class ObservationInput(BaseModel):
    competitor: str
    platform: str
    post_id: str
    theme: str
    format: str
    posted_at: str
    audience_size_observed_at_collection: int
    likes: int
    comments: int
    shares: int
    collected_at: str
    source_url: str
    collection_confidence: float
    source_type: str = "public_post"


@app.post("/observations", response_model=CompetitorObservation)
def post_observation(body: ObservationInput, project: str = "hostage-tape"):
    """Records a real observation both to SQLite (for /provenance lookups)
    AND to this project's own data/competitor_posts.json (what /observations
    and /analysis actually read) -- writing only to SQLite here was a real
    gap: anything posted through this endpoint was invisible to the actual
    analysis pipeline and dashboard until someone separately edited the
    JSON file by hand."""
    obs = record_observation(**body.model_dump())
    conn = get_project_conn(project)
    insert_competitor_post(conn, obs)
    paths = resolve_project_paths(project, root_dir=ROOT)
    paths["data_dir"].mkdir(parents=True, exist_ok=True)
    append_to_dataset(obs, paths["posts_file"])
    return obs


@app.post("/signals", response_model=Evidence)
def post_signal(evidence: Evidence, project: str = "hostage-tape"):
    """Same fix as post_observation above: also appends to this project's
    data/evidence.json, not just SQLite."""
    conn = get_project_conn(project)
    insert_signal(conn, evidence)
    paths = resolve_project_paths(project, root_dir=ROOT)
    evidence_path = paths["evidence_file"]
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    existing = json.loads(evidence_path.read_text()) if evidence_path.exists() else []
    existing.append(evidence.model_dump())
    evidence_path.write_text(json.dumps(existing, indent=2))
    return evidence


@app.get("/provenance/signal/{evidence_id}", response_model=ProvenanceRecord)
def get_signal_provenance(evidence_id: str, project: str = "hostage-tape"):
    conn = get_project_conn(project)
    try:
        return provenance_for_signal(conn, evidence_id)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/provenance/post/{competitor}/{platform}/{post_id}", response_model=ProvenanceRecord)
def get_post_provenance(competitor: str, platform: str, post_id: str, project: str = "hostage-tape"):
    conn = get_project_conn(project)
    try:
        return provenance_for_post(conn, competitor, platform, post_id)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/analysis", response_model=DecisionOutput)
def get_analysis(source: str = "real", project: str = "hostage-tape"):
    from intelligence.pipeline import run_decision_intelligence
    rec = get_recommendation(project=project)
    ev_list = get_evidence(source=source, project=project)
    obs_list = get_observations(source=source, project=project)
    peer_cfg = get_peers(project=project)
    peer_names = [p.competitor for p in peer_cfg.peers]
    paths = resolve_project_paths(project, root_dir=ROOT)
    db_path = resolve_db_path_for_project(project)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return run_decision_intelligence(
        rec, ev_list, obs_list, peer_names, db_path=db_path,
        drivers_path=paths["drivers_file"], cadence_path=paths["cadence_file"],
    )


def _scoring_note(scored: list[dict], evidence_list: list) -> str:
    """Name the constraint that is ACTUALLY binding for this project.

    The first version of this string blamed the min(1, n/10) term on
    citation count and told the reader to collect more evidence. A reviewer
    pass measured the ceiling and that advice was wrong: every candidate
    showed outcome_certainty = 40.0, which comes from analog_count = 0 (no
    outcome_analog records), not from how many records an action cites.
    With that at zero, no action can exceed a "moderate" verdict however
    much review or pricing evidence is added -- so the advice was
    actionable-sounding and false.
    """
    parts = [
        "Each action is scored over ONLY the evidence it cites, using the section "
        "10/11 arithmetic unchanged. Scores are therefore lower than the project-level "
        "verdict by design -- they measure how well THIS action is evidenced."
    ]
    scorable = [r for r in scored if r.get("scorable")]
    if not scorable:
        return " ".join(parts)

    analog_count = min(
        (r.get("inputs", {}).get("analog_count", 0) for r in scorable), default=0
    )
    certainties = sorted(
        c for c in (r.get("confidence", {}).get("outcome_certainty") for r in scorable)
        if c is not None
    )
    if analog_count == 0:
        held_at = certainties[0] if certainties else "its current value"
        parts.append(
            "BINDING CONSTRAINT: this project has no outcome_analog evidence records, "
            f"which holds outcome certainty at {held_at} for every action. Until "
            "comparable-outcome records exist, no action here can score above a "
            "'moderate' verdict no matter how much review or pricing evidence is "
            "collected -- so a 'low' verdict reflects that gap, not a flaw in the action."
        )
    else:
        parts.append(
            "Citation count is the main lever: the min(1, n/10) term caps an action "
            f"citing k of this project's {len(evidence_list)} records at k/10 of the "
            "achievable evidence strength."
        )
    imputed = sorted({i for r in scorable for i in r.get("imputed_inputs", [])})
    if imputed:
        parts.append(
            f"Some actions have no supporting driver, so their {', '.join(imputed)} falls "
            "back to a neutral default instead of being derived from evidence. Those are "
            "flagged per action -- their expected lift rests partly on that default."
        )
    return " ".join(parts)


@app.get("/recommendations")
def get_recommendations(source: str = "real", project: str = "hostage-tape"):
    """Candidate growth actions generated FROM this project's competitor
    evidence, each scored by running it through the same decision pipeline
    a hand-written recommendation goes through.

    Generate-then-validate: `scripts/generate_recommendations.py` proposes
    the actions offline (that step makes the LLM call and is never invoked
    here), and this endpoint re-runs the frozen simulation per candidate so
    the customer sees both what to do AND whether the evidence supports it.
    Scoring happens at request time rather than being baked into the file,
    so it always reflects the current evidence rather than a snapshot.
    """
    from intelligence.drivers import get_causal_drivers
    from intelligence.recommendations import score_action
    from intelligence.velocity import evaluate_competitor_evidence
    from scripts.evidence_audit_tools import fingerprint

    paths = resolve_project_paths(project, root_dir=ROOT)
    rec_path = paths["recommendations_file"]
    if not rec_path.exists():
        return {"project": project, "generated": False, "recommendations": [],
                "note": "No recommendations generated yet for this project. Run "
                        f"scripts/generate_recommendations.py --project {project} --save"}

    payload = json.loads(rec_path.read_text())
    raw_candidates = payload.get("recommendations", [])
    # This file is LLM output persisted to disk, so a schema drift or a
    # hand-edit must produce a clean 400, not a raw KeyError/TypeError 500.
    if not isinstance(raw_candidates, list):
        raise ValueError(
            f"{rec_path.name} has a recommendations field of type "
            f"{type(raw_candidates).__name__}, expected a list"
        )
    candidates = []
    for c in raw_candidates:
        if not isinstance(c, dict) or not isinstance(c.get("action"), str):
            raise ValueError(
                f"{rec_path.name} contains a malformed recommendation "
                "(each entry must be an object with a string action)"
            )
        ids = c.get("evidence_ids")
        if ids is not None and not isinstance(ids, list):
            raise ValueError(
                f"{rec_path.name}: evidence_ids must be a list, got {type(ids).__name__}"
            )
        candidates.append(c)

    base = get_recommendation(project=project)
    ev_list = get_evidence(source=source, project=project)
    obs_list = get_observations(source=source, project=project)
    peer_names = [p.competitor for p in get_peers(project=project).peers]

    # Peer velocity is a market property, so it is computed once and shared
    # across candidates; everything else is scoped per action below.
    comp_evidence = evaluate_competitor_evidence(
        observations=obs_list,
        peer_names=peer_names,
        theme=base.signal.topic,
        cadence_path=paths["cadence_file"],
    )
    drivers = get_causal_drivers(ev_list, drivers_path=paths["drivers_file"])

    scored = []
    for i, c in enumerate(candidates):
        # Only the action varies. brand/category/hazra_score/signal carry
        # from the project's own record -- inventing a per-candidate
        # hazra_score would be an imputed value, and nothing reads it.
        result = score_action(
            recommendation=base,
            action=c["action"],
            cited_evidence_ids=c.get("evidence_ids", []),
            evidence_list=ev_list,
            drivers=drivers,
            competitor_evidence=comp_evidence,
        )
        entry = {**c, "recommendation_id": f"gen-{i + 1:03d}"}
        # Transport identity only; preserve the original saved object before
        # scoring overwrites its counts/citations and the response is sorted.
        entry["audit_target_fingerprint"] = fingerprint(c)
        if not result["scorable"]:
            # Distinguish "this corpus is empty" from "these citations are
            # fabricated". Conflating them told the customer, in a product
            # sold on provenance, that its own recommendations cited
            # nonexistent evidence -- when the real cause was selecting the
            # mock source, whose evidence file is an empty array.
            reason = result["reason"]
            if not ev_list:
                reason = (
                    f"no evidence is loaded for source={source!r}, so this action could "
                    "not be scored. Its citations are not in question -- switch to the "
                    "real data source."
                )
            entry.update({"scorable": False, "reason": reason,
                          "verdict": None, "expected_lift": None})
        else:
            entry.update({
                "scorable": True,
                "verdict": result["confidence"].verdict,
                "expected_lift": result["simulation"].expected,
                "range_80": result["simulation"].range_80,
                "downside": result["simulation"].downside,
                "confidence": result["confidence"].model_dump(),
                "inputs": result["inputs"].model_dump(),
                # Overwrite the splatted generation-time figures with what
                # was ACTUALLY scored just now. Leaving the stale ones put a
                # footer citing a deleted record beside a score computed
                # without it.
                "evidence_ids": result["evidence_scored"],
                "evidence_scored": result["evidence_scored"],
                "evidence_count": len(result["evidence_scored"]),
                "evidence_missing": result["evidence_missing"],
                "imputed_inputs": result["imputed_inputs"],
                "supporting_drivers": result["supporting_drivers"],
                "opposing_drivers": result["opposing_drivers"],
            })
        scored.append(entry)

    # Ranked on each action's OWN expected lift, which is now meaningful:
    # every candidate is scored against only the evidence it cites, so a
    # better-evidenced action genuinely outscores a thinly-cited one.
    # Unscorable candidates sort last rather than being dropped.
    scored.sort(
        key=lambda r: (
            r.get("scorable", False),
            -99 if r.get("expected_lift") is None else r["expected_lift"],
        ),
        reverse=True,
    )
    return {
        "project": project,
        "generated": True,
        "generated_at": payload.get("generated_at"),
        "model": payload.get("model"),
        "evidence_considered": payload.get("evidence_considered"),
        "ranked_by": "expected_lift, scored per action against only the evidence it cites",
        "scoring_note": _scoring_note(scored, ev_list),
        "recommendations": scored,
    }


class RecommendationAuditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recommendation_id: str = Field(pattern=r"^gen-[0-9]{3,8}$")
    expected_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")


def _audit_http_error(status: int, code: str, message: str, run_id=None):
    detail = {"code": code, "message": message}
    if run_id:
        detail["run_id"] = run_id
    return HTTPException(status_code=status, detail=detail)


@app.post("/audits/recommendation")
def audit_recommendation(body: RecommendationAuditRequest, request: Request, project: str = "ridge-wallet"):
    """Explicit opt-in live audit; a sync route runs in FastAPI's worker pool.

Only the existing agent writes its own unique activity logs. It never invokes
GET /analysis (which writes analysis_runs) or rewrites saved recommendations.
The browser must send the pre-sort saved ID plus content fingerprint.
"""
    origin = request.headers.get("origin")
    if origin and origin.rstrip("/") != str(request.base_url).rstrip("/"):
        raise _audit_http_error(403, "foreign_origin", "Audit requests must originate from this dashboard.")
    # Validate the project before opening any file; no arbitrary path inputs.
    resolve_project_paths(project, root_dir=ROOT)
    if not AUDIT_LOCK.acquire(blocking=False):
        raise _audit_http_error(409, "audit_busy", "An audit is already running. Wait for it to finish before trying again.")
    try:
        from scripts.evidence_audit_agent import ClaudePlanner, run_audit, save_report
        from scripts.evidence_audit_tools import AuditTools
        index = int(body.recommendation_id.removeprefix("gen-"))
        try:
            audit_tools = AuditTools(ROOT, project=project, recommendation_index=index)
        except FileNotFoundError:
            raise _audit_http_error(404, "target_unavailable", "Saved recommendation or required evidence files are missing.")
        except ValueError:
            raise _audit_http_error(422, "invalid_target", "The saved recommendation or evidence cannot be loaded. Refresh the dashboard and check the saved project data.")
        if audit_tools.target["fingerprint"] != body.expected_fingerprint:
            raise _audit_http_error(409, "target_changed", "Recommendation changed. Refresh the dashboard before auditing it.")
        report = run_audit(audit_tools, ClaudePlanner(), max_steps=4)
        save_report(report, root=ROOT)
        if report["run_status"] != "completed":
            error = str(report.get("error") or "").lower()
            run_id = report.get("run_id")
            if "timed out" in error:
                raise _audit_http_error(504, "planner_timeout", "Audit timed out waiting for the planner. No completed verdict is available. Try again after checking model access.", run_id)
            if any(s in error for s in ("claude cli is not installed", "planner exited with status", "planner returned an error envelope")):
                raise _audit_http_error(503, "planner_unavailable", "Audit unavailable: the Claude planner could not run. Install Claude CLI, authenticate it, and check model access on the server before trying again.", run_id)
            if report["stop_reason"] == "inputs_changed":
                raise _audit_http_error(409, "evidence_changed", "Evidence changed during the audit. Refresh and try again.", run_id)
            if report["stop_reason"] in {"step_limit", "repeated_investigation"}:
                raise _audit_http_error(422, "audit_incomplete", "Audit incomplete: the bounded investigation ended without a completed assessment. Review the saved activity log or use the CLI for another run.", run_id)
            raise _audit_http_error(502, "audit_failed", "Audit could not complete because the planner response or an investigation failed. No completed verdict is available; check the saved activity log.", run_id)
        return report
    except HTTPException:
        raise
    except Exception:
        # No internal paths, raw model output or credentials in browser errors.
        raise _audit_http_error(500, "audit_error", "Audit could not run or save its report. Check the server configuration and try again.")
    finally:
        AUDIT_LOCK.release()


# Mount customer-facing Decision & Provenance Dashboard
WEB_DIR = ROOT / "web"
if WEB_DIR.exists():
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")

