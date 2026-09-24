"""Tests for the Customer-Facing Executive Decision & Provenance Dashboard (web/).

This repo has no JS test runner and no browser automation on purpose -- the
whole suite is pytest. The established way to test the dashboard here is to
fetch the static asset through the FastAPI test client and assert on the
served source text (see `test_dashboard_copy_avoids_causal_language`, which
greps the served JS for banned causal phrasing). The Stage 5 generalization
tests below extend that same pattern rather than introducing a toolchain.

Static-source assertions can only prove "the code says X", not "the DOM
renders Y" -- so they are paired here with:
  * contract tests against `api/contracts.py` (`model_fields`), which catch
    the frontend-reads-a-field-that-does-not-exist class of bug, and
  * live `/observations` + `/evidence` reads, which prove the real served
    payloads actually carry the fields the render code reaches for.
"""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api.main as main
from api.contracts import CompetitorEvidence, CompetitorObservation, Evidence

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    """Point the app at a throwaway SQLite DB -- the TestClient startup event
    calls ensure_default_project(), which writes. Same hard rule as
    tests/test_main.py: no test ever touches the real data/evidence.db.
    `ROOT` is deliberately NOT patched: every test in this file is a
    read-only GET that needs the real fixtures and real project data."""
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "evidence.db")


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.fixture
def app_js(client):
    res = client.get("/app.js")
    assert res.status_code == 200
    return res.text


def _slice_between(text, start_marker, end_marker):
    """Return the served-source region of a single render function.

    Scoping assertions to one function matters: `this.observationsData` and
    `theme_velocity` also appear in renderCompetitorLandscape, so an
    unscoped `in js` assertion would pass even if renderTimeline were
    reverted to its scaffold."""
    start = text.find(start_marker)
    assert start != -1, f"marker not found in served app.js: {start_marker!r}"
    end = text.find(end_marker, start)
    assert end != -1, f"end marker not found after {start_marker!r}: {end_marker!r}"
    return text[start:end]


def _timeline_source(js):
    return _slice_between(js, "renderTimeline(isReal) {", "renderPricing(isReal) {")


def _voc_source(js):
    return _slice_between(js, "renderVoiceOfCustomer(isReal) {", "renderSimulationCanvas() {")


def _real_evidence_projects():
    """Project slugs that have real (not mock) evidence on disk.

    hostage-tape's evidence lives at the repo-root data/ dir; every other
    project namespaces under projects/<slug>/data/."""
    slugs = []
    if (ROOT / "data" / "evidence.json").is_file():
        slugs.append("hostage-tape")
    projects_dir = ROOT / "projects"
    if projects_dir.is_dir():
        slugs += sorted(
            p.name for p in projects_dir.iterdir()
            if p.is_dir() and (p / "data" / "evidence.json").is_file()
        )
    return slugs


# Sources renderVoiceOfCustomer excludes because they already drive other
# dashboard sections (pricing, trend reads, activity audits).
NON_VOC_SOURCES = [
    "shopify_catalog_audit",
    "google_trends",
    "exploding_topics",
    "tiktok_activity_audit",
    "brand_tiktok_audit",
]

# Fields renderTimeline reads off each CompetitorObservation.
TIMELINE_OBSERVATION_FIELDS = [
    "competitor",
    "posted_at",
    "platform",
    "theme",
    "post_id",
    "engagement_rate",
    "audience_size_observed_at_collection",
]

# Fields renderVoiceOfCustomer reads off each Evidence record.
VOC_EVIDENCE_FIELDS = ["source", "content", "evidence_id", "observed_at", "relevance"]


def test_dashboard_index_serves_html(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers.get("content-type", "")
    assert "CREWASIS" in response.text
    assert "simulationCanvas" in response.text
    # Assert the element exists, NOT that it ships a value. It used to
    # assert "REC-001" was present, which quietly required index.html to
    # ship a real-looking hardcoded analysis -- see the test below.
    assert 'id="recBadge"' in response.text
    # Assert newly added high-value evidence sections
    assert "dormancyTimelineSection" in response.text
    assert "pricingSection" in response.text
    assert "vocQuotesSection" in response.text
    assert "actionPlanSection" in response.text


def test_index_html_ships_no_prepopulated_analysis_values(client):
    """index.html must not contain a runnable-looking analysis.

    Deleting the JS fallback (`loadFallbackData`) was not enough: the static
    markup itself shipped a fully-populated Hostage Tape dashboard (+4.4%
    expected lift, "Evidence: 90.5 | Certainty: 55.0%", 78.0/100 durability,
    invented calibration assumptions). With the JS gone, an unreachable API
    left exactly those numbers on screen -- under a banner claiming nothing
    was being displayed. Every value node now ships a neutral placeholder
    and is filled only from real API data.
    """
    html = client.get("/").text
    fabricated = [
        "+4.4%", "[-7.3%, +16.0%]", "-10.4%",      # KPI values
        "Evidence: 90.5", "78.0 / 100",             # confidence / durability
        "+6.5%", "[-4.4%, +17.2%]", "-6.0%",        # chart legend
        "Liquid I.V.", "Whoop",                      # invented analogs
        "Test Nasal-Breathing Recovery Messaging",   # a real recommendation
        "Accelerating (Macro Plateau)",
    ]
    found = [f for f in fabricated if f in html]
    assert not found, (
        f"index.html ships pre-populated analysis values: {found}. "
        "These render as a real analysis when the API is unreachable."
    )


def test_dashboard_copy_avoids_causal_language(client):
    """Spec section 10's language rule is explicit: 'Say: associated with
    higher engagement. Do not say: caused higher engagement, or proved this
    strategy works.' We have observational data, not an experiment -- the
    UI copy must not claim otherwise."""
    forbidden = re.compile(r"\bprov(e|es|ed|ing)\b|\bcaused\b|\bcauses\b", re.IGNORECASE)

    html = client.get("/").text
    js = client.get("/app.js").text

    html_hits = forbidden.findall(html)
    js_hits = forbidden.findall(js)
    assert not html_hits, f"causal language found in index.html: {html_hits}"
    assert not js_hits, f"causal language found in app.js: {js_hits}"


def test_dashboard_static_assets_serve(client):
    # CSS asset
    res_css = client.get("/style.css")
    assert res_css.status_code == 200
    assert "text/css" in res_css.headers.get("content-type", "")
    assert "--bg-primary" in res_css.text
    assert ".timeline-section" in res_css.text
    assert ".pricing-section" in res_css.text
    assert ".voc-section" in res_css.text

    # JS asset
    res_js = client.get("/app.js")
    assert res_js.status_code == 200
    assert ("javascript" in res_js.headers.get("content-type", "") or
            "application/x-javascript" in res_js.headers.get("content-type", ""))
    assert "CrewasisDashboard" in res_js.text
    assert "renderTimeline" in res_js.text
    assert "renderPricing" in res_js.text
    assert "renderVoiceOfCustomer" in res_js.text


def test_api_endpoints_still_resolve_alongside_dashboard(client):
    # Ensure static mount does not mask API routes
    res_rec = client.get("/recommendation")
    assert res_rec.status_code == 200
    assert res_rec.json()["recommendation_id"] == "rec-001"

    res_analysis = client.get("/analysis?source=real")
    assert res_analysis.status_code == 200
    data = res_analysis.json()
    assert data["recommendation_id"] == "rec-001"
    assert "simulation" in data
    assert "drivers" in data


# ---------------------------------------------------------------------------
# Stage 5: the last two hardcoded sections (renderTimeline,
# renderVoiceOfCustomer) were generalized to read real project data for any
# non-hostage-tape project. These tests lock that in.
# ---------------------------------------------------------------------------

def test_dead_scaffold_placeholders_are_gone(app_js):
    """Before Stage 5, every non-hostage-tape project got a static scaffold
    card from renderTimeline and renderVoiceOfCustomer -- copy that described
    a pipeline rather than reporting data. These exact strings are the
    fingerprint of that dead code; if any reappears, someone reverted Stage 5
    (or copy-pasted the old placeholder back into a new section)."""
    dead_strings = [
        "Activity timeline ready to monitor",
        "Review and sentiment ingestion pipeline configured",
        "Awaiting Review Crawl",
        "Phase 2 Target",
        "Scaffold Active",
    ]
    found = [s for s in dead_strings if s in app_js]
    assert not found, f"Stage 5 scaffold placeholders are back in app.js: {found}"


def test_generic_timeline_branch_reads_real_observation_data(app_js):
    """renderTimeline's non-hostage-tape branch must derive its nodes from
    real CompetitorObservation records plus the confirmed peer set, not from
    a template literal of prose. Assertions are scoped to renderTimeline's
    own source because renderCompetitorLandscape reads the same globals."""
    timeline = _timeline_source(app_js)

    # Real data sources, not a static string.
    assert "this.observationsData" in timeline
    assert "theme_velocity" in timeline

    # Per-peer facts the nodes are actually built from.
    for field in ("posted_at", "platform", "theme", "post_id",
                  "engagement_rate", "audience_size_observed_at_collection"):
        assert field in timeline, f"renderTimeline no longer reads {field}"

    # Peer-set summary node reads the real CompetitorEvidence counters.
    assert "peers_total" in timeline
    # It deliberately no longer reads `peers_positive`. That counter now
    # aggregates focal-theme velocity AND theme-agnostic review cadence, so
    # rendering it as "N showing positive theme velocity" asserted movement
    # on the focal theme for peers that had zero focal-theme observations.
    # The summary goes through velocityBreakdown(), which separates them.
    assert "peers_positive" not in timeline, (
        "renderTimeline is reading peers_positive again -- that conflates "
        "cadence-derived positives with focal-theme velocity"
    )
    assert "velocityBreakdown()" in timeline
    assert "onThemePositive" in timeline

    # A confirmed peer with zero collected posts must render as explicitly
    # unobserved. "We have not observed them" is a different claim from
    # "they are dormant", and the dashboard must not silently upgrade one
    # into the other (Spec section 9: unavailable is a feature).
    assert "Unobserved" in timeline
    assert "dormancy claim can be made" in timeline

    # Nothing confirmed and nothing collected gets an honest empty state,
    # not a node implying a timeline exists.
    assert "Awaiting Collection" in timeline


def test_generic_voc_branch_reads_real_evidence_data(app_js):
    """renderVoiceOfCustomer's non-hostage-tape branch must render real
    collected Evidence, one card per storefront block, each labelled with its
    own real source/id/date/relevance."""
    voc = _voc_source(app_js)

    assert "this.evidenceData" in voc

    # The five non-customer-voice sources are excluded by name.
    for source in NON_VOC_SOURCES:
        assert source in voc, f"renderVoiceOfCustomer no longer excludes {source}"

    # Stage 3's review collector joins per-storefront blocks with ' || '.
    assert "' || '" in voc, "VoC no longer splits on the review collector's delimiter"

    # Each card is labelled from the record itself, not from a fixed string.
    for field in VOC_EVIDENCE_FIELDS:
        assert f"ev.{field}" in voc, f"renderVoiceOfCustomer no longer reads ev.{field}"

    # Empty state is honest about there being no evidence, and names the
    # real next action instead of promising a future phase.
    assert "No customer-voice evidence" in voc
    # Names the collector, without pinning the exact invocation form
    # (`scripts/collect_reviews.py` vs `python -m scripts.collect_reviews`).
    assert "collect_reviews" in voc


def test_hostage_tape_timeline_nodes_are_still_hardcoded_and_intact(app_js):
    """The hostage-tape demo path is hand-verified against real TikTok
    snowflake ids and must not be generalized away by a future refactor.
    Scoped to renderTimeline so a matching id elsewhere cannot satisfy it."""
    timeline = _timeline_source(app_js)

    # Real snowflake post ids for the three dormant peers + the active client.
    for snowflake in ("7307369498430999839",   # Solid8 Sleep, Nov 30 2023
                      "7513226054262132010",   # SomniFix, June 7 2025
                      "7488446744536124702",   # Dream Recovery, Apr 29 2026
                      "7678053471131602207"):  # Hostage Tape, active
        assert snowflake in timeline, f"hostage-tape timeline lost snowflake {snowflake}"

    # All five verified nodes, by their brand label.
    for brand in ("Solid8 Sleep", "SomniFix", "Dream Recovery",
                  "DTC Category Window", "Hostage Tape (Client)"):
        assert f'<div class="timeline-brand">{brand}</div>' in timeline, (
            f"hostage-tape timeline lost the {brand} node"
        )

    # The 60-day observed-silence window node carries the spec citation.
    assert "60-Day Silence" in timeline
    assert "0 posts observed across all peers" in timeline


def test_hostage_tape_voc_quotes_are_still_hardcoded_and_intact(app_js):
    """The four real verbatim customer quotes (Stamped.io, Loox, Judge.me)
    are hand-verified demo content. Assert distinctive fragments of each, so
    a refactor that swapped them for generic rendering fails loudly."""
    voc = _voc_source(app_js)

    quotes = [
        "only one I can wear all night",                 # SomniFix, ev-real-010
        "Wake up a lot less tired",                      # Hostage Tape, ev-real-003
        "I use a nasal CPAP and need mouth tape",        # Solid8 Sleep, ev-real-004
        "I truly need these to sleep now",               # Dream Recovery, ev-real-011
    ]
    for quote in quotes:
        assert quote in voc, f"hostage-tape VoC lost the quote fragment: {quote!r}"

    for evidence_id in ("ev-real-010", "ev-real-003", "ev-real-004", "ev-real-011"):
        assert evidence_id in voc, f"hostage-tape VoC lost provenance link {evidence_id}"

    # Each quote is attributed to the real review platform it came from.
    for platform in ("Stamped.io API", "Loox API", "Judge.me API"):
        assert platform in voc


def test_frozen_contract_carries_every_field_the_renderers_read():
    """The failure mode this catches: the frontend reads a field name that
    does not exist on the frozen contract, so the template silently
    interpolates `undefined` and the dashboard shows a confident-looking
    blank. Nothing else in the suite would notice.

    There is a live instance of exactly this bug elsewhere in web/app.js
    (renderCompetitorLandscape's synthetic-benchmark branch reads
    `peerPosts[0].audience_size`, which is not a contract field -- the real
    one is `audience_size_observed_at_collection`). That path is out of
    scope here and is deliberately left alone; the `audience_size` assertion
    below documents why it is wrong."""
    obs_fields = set(CompetitorObservation.model_fields)
    for field in TIMELINE_OBSERVATION_FIELDS:
        assert field in obs_fields, (
            f"renderTimeline reads CompetitorObservation.{field}, which is not "
            f"on the frozen contract -- it would render as undefined"
        )
    assert "audience_size" not in obs_fields, (
        "If a bare `audience_size` field was added to the contract, revisit "
        "renderCompetitorLandscape's synthetic branch -- it reads that name "
        "today and currently always falls back to a hardcoded '85,000'"
    )

    ce_fields = set(CompetitorEvidence.model_fields)
    for field in ("peers_total", "peers_positive", "theme_velocity"):
        assert field in ce_fields, f"renderTimeline reads CompetitorEvidence.{field}"

    ev_fields = set(Evidence.model_fields)
    for field in VOC_EVIDENCE_FIELDS:
        assert field in ev_fields, (
            f"renderVoiceOfCustomer reads Evidence.{field}, which is not on "
            f"the frozen contract -- it would render as undefined"
        )


def test_observations_endpoint_serves_every_field_the_timeline_renders(client):
    """End-to-end: the real /observations payload must actually carry the
    timeline's fields, populated. A contract field that exists but is served
    as null still renders as an empty node."""
    res = client.get("/observations?source=real&project=hostage-tape")
    assert res.status_code == 200
    observations = res.json()
    assert observations, "no real observations served -- timeline test is vacuous"

    for post in observations:
        for field in TIMELINE_OBSERVATION_FIELDS:
            assert field in post, f"/observations record missing {field}"
            assert post[field] is not None, f"/observations served null {field}"

        # renderTimeline does `new Date(`${posted_at}T00:00:00`)` and then
        # date arithmetic -- anything but a bare YYYY-MM-DD gives NaN days.
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", post["posted_at"]), (
            f"posted_at {post['posted_at']!r} is not the YYYY-MM-DD shape "
            f"renderTimeline's date math depends on"
        )
        # `.toLocaleString()` is only called when this is a number; a string
        # would silently degrade to "audience size not recorded".
        assert isinstance(post["audience_size_observed_at_collection"], int)
        assert isinstance(post["engagement_rate"], (int, float))
        assert post["post_id"] and post["platform"] and post["theme"]


def test_analysis_endpoint_serves_the_peer_set_the_timeline_summarizes(client):
    """The timeline's summary node reads competitor_evidence.peers_total /
    peers_positive, and builds one node per theme_velocity[].competitor."""
    res = client.get("/analysis?source=real&project=hostage-tape")
    assert res.status_code == 200
    comp_ev = res.json()["competitor_evidence"]

    assert isinstance(comp_ev["peers_total"], int)
    assert isinstance(comp_ev["peers_positive"], int)
    assert comp_ev["theme_velocity"], "no theme_velocity served -- no peer nodes to render"
    for tv in comp_ev["theme_velocity"]:
        assert tv["competitor"], "theme_velocity entry without a competitor id"

    # One entry per confirmed peer -- duplicates would render duplicate
    # timeline nodes for the same brand.
    competitors = [tv["competitor"] for tv in comp_ev["theme_velocity"]]
    assert len(competitors) == len(set(competitors))


def test_evidence_endpoint_serves_every_field_the_voc_cards_render(client):
    """End-to-end across every project that has real evidence on disk: each
    served record must carry the fields the VoC card labels itself with, and
    splitting content on the collector's ' || ' delimiter must never yield an
    empty card."""
    slugs = _real_evidence_projects()
    assert slugs, "no project has real evidence.json on disk"

    checked_voc_records = 0
    delimiter_seen = False

    for slug in slugs:
        res = client.get(f"/evidence?source=real&project={slug}")
        assert res.status_code == 200, f"/evidence failed for project {slug}"
        for record in res.json():
            for field in VOC_EVIDENCE_FIELDS:
                assert field in record, f"{slug}/{record.get('evidence_id')} missing {field}"
                assert record[field] is not None, (
                    f"{slug}/{record.get('evidence_id')} served null {field}"
                )
            if record["source"] in NON_VOC_SOURCES:
                continue
            checked_voc_records += 1
            segments = [s.strip() for s in record["content"].split(" || ") if s.strip()]
            assert segments, (
                f"{slug}/{record['evidence_id']} splits into zero renderable "
                f"VoC cards -- the grid would come back empty"
            )
            if len(segments) > 1:
                delimiter_seen = True
            assert isinstance(record["relevance"], (int, float))
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", record["observed_at"])

    assert checked_voc_records > 0, (
        "every real evidence record is on the non-VoC exclusion list -- the "
        "VoC card path has no real data exercising it"
    )
    # The ' || ' delimiter is deliberately no longer produced. The review
    # collector now writes ONE RECORD PER STOREFRONT, so each VoC card maps
    # to its own evidence_id with its own provenance click-through, rather
    # than being carved out of a bundled record's prose. The renderer keeps
    # its split logic to stay compatible with any older combined record, but
    # nothing in the current corpus should rely on it -- assert the new,
    # stronger property instead.
    assert not delimiter_seen, (
        "a real evidence record still bundles multiple storefronts behind "
        "' || '; the collector should now emit one record per storefront"
    )
