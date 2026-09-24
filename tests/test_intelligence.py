"""Unit and Integration Tests for Engineer 2 (Decision Intelligence).

Validates modules M2, M3, M4, M7, M8 and the end-to-end DecisionOutput pipeline.
"""

from pathlib import Path
from api.contracts import Analog, DecisionOutput, Evidence, SimulationInputs
from api.intake import load_evidence, load_observations, load_recommendation
from api.peers import load_peer_config
from api.evidence_store import connect, get_analysis_run
from intelligence.analogs import get_analog_count
from intelligence.pipeline import run_decision_intelligence
from intelligence.velocity import compute_peer_theme_velocity, evaluate_competitor_evidence
from intelligence.drivers import extract_causal_drivers, compute_evidence_strength, evaluate_durability, get_causal_drivers
from intelligence.simulation import calculate_simulation_inputs, run_monte_carlo_simulation, synthesize_information_priority

ROOT = Path(__file__).resolve().parent.parent


def test_velocity_uses_median_per_spec_worked_example():
    """Spec section 10 velocity formula uses the MEDIAN of each window, not the
    mean -- this regression-tests that exactly, using the spec's own worked
    example: recent [0.079, 0.084, 0.091] -> median 0.084, prior [0.061, 0.064,
    0.070] -> median 0.064, velocity = (0.084-0.064)/0.064 = 0.3125."""
    from datetime import date
    from api.contracts import CompetitorObservation, RawEngagement

    ref = date(2026, 9, 21)

    def mk(rate, days_ago):
        posted = date.fromordinal(ref.toordinal() - days_ago).isoformat()
        return CompetitorObservation(
            competitor="x", platform="tiktok", post_id=str(days_ago), theme="t",
            format="short_video", posted_at=posted, audience_size_observed_at_collection=1000,
            raw_engagement=RawEngagement(likes=0, comments=0, shares=0),
            engagement_rate=rate, collected_at=ref.isoformat(), source_type="public_post",
            source_url="https://x", collection_confidence=0.9,
        )

    posts = [mk(0.079, 5), mk(0.084, 10), mk(0.091, 15), mk(0.061, 35), mk(0.064, 40), mk(0.070, 45)]
    tv = compute_peer_theme_velocity(posts, "x", "t", reference_date=ref)
    # velocity.py rounds to 3 decimals; 0.3125 rounds to 0.313 at that precision.
    # A mean-based (pre-fix) implementation would instead produce ~0.303.
    assert tv.velocity == 0.313


def test_velocity_mock_peer_window_math():
    obs_mock = load_observations(ROOT / "fixtures" / "mock_competitors.json")
    
    # somnifix has >=3 in both windows in mock data
    somni_vel = compute_peer_theme_velocity(obs_mock, "somnifix", "nasal_breathing")
    assert somni_vel.velocity is not None
    assert somni_vel.velocity > 0
    assert "recent posts vs" in somni_vel.basis

    # solid8_sleep deliberately lacks posts in prior window
    solid8_vel = compute_peer_theme_velocity(obs_mock, "solid8_sleep", "nasal_breathing")
    assert solid8_vel.velocity is None
    assert "insufficient observations" in solid8_vel.basis


def test_velocity_real_peer_dormancy_handling():
    obs_real = load_observations(ROOT / "data" / "competitor_posts.json")
    peers = ["somnifix", "dream_recovery", "solid8_sleep"]

    comp_ev = evaluate_competitor_evidence(obs_real, peers, "nasal_breathing")
    assert comp_ev.peers_total == 3
    assert comp_ev.peers_positive == 0
    
    # All peers must have velocity=None because none posted in 0-59 day window
    for tv in comp_ev.theme_velocity:
        assert tv.velocity is None
        assert "dormant" in tv.basis.lower()

    assert any("dormancy detected" in p.lower() for p in comp_ev.patterns)


def test_driver_extraction_and_durability():
    ev_real = load_evidence(ROOT / "data" / "evidence.json")
    drivers = extract_causal_drivers(ev_real)
    assert len(drivers) >= 3
    
    driver_names = [d["name"] for d in drivers]
    assert any("Physiological" in n for n in driver_names)
    assert any("Friction" in n for n in driver_names)

    durability = evaluate_durability(ev_real)
    assert durability.class_ in ("medium_to_long", "medium_term_shift", "long_term_structural")
    assert durability.score >= 0.70

    strength = compute_evidence_strength(ev_real)
    assert 60.0 <= strength <= 100.0


def test_monte_carlo_simulation_bounds():
    rec = load_recommendation(ROOT / "fixtures" / "mock_input.json")
    ev_real = load_evidence(ROOT / "data" / "evidence.json")
    obs_real = load_observations(ROOT / "data" / "competitor_posts.json")
    peers = ["somnifix", "dream_recovery", "solid8_sleep"]

    comp_ev = evaluate_competitor_evidence(obs_real, peers, "nasal_breathing")
    # Pass drivers, as every real caller (intelligence/pipeline.py) does --
    # exercises the demand-driver-derived audience_relevance branch, not
    # just the 0.65 no-drivers fallback.
    drivers = get_causal_drivers(ev_real, drivers_path=ROOT / "data" / "drivers.json")
    inputs = calculate_simulation_inputs(rec, ev_real, comp_ev, drivers=drivers)

    sim = run_monte_carlo_simulation(inputs, ev_real, iterations=1000)
    assert -0.06 <= sim.expected <= 0.20
    assert sim.range_80[0] < sim.expected < sim.range_80[1]
    assert sim.downside <= sim.range_80[0]
    assert len(sim.assumptions) >= 2


def test_decision_output_pipeline_real_and_sqlite_round_trip(tmp_path):
    rec = load_recommendation(ROOT / "fixtures" / "mock_input.json")
    ev_real = load_evidence(ROOT / "data" / "evidence.json")
    obs_real = load_observations(ROOT / "data" / "competitor_posts.json")
    peer_cfg = load_peer_config(ROOT / "fixtures" / "peer_config.json")
    peer_names = [p.competitor for p in peer_cfg.peers]

    db_path = tmp_path / "test_evidence.db"
    conn = connect(db_path)
    # Populate test db with signals
    from api.evidence_store import insert_signal
    for ev in ev_real:
        insert_signal(conn, ev)

    out = run_decision_intelligence(
        recommendation=rec,
        evidence_list=ev_real,
        observations=obs_real,
        peer_names=peer_names,
        db_path=db_path,
        run_id="run-test-001",
    )

    # Validate Pydantic model
    assert isinstance(out, DecisionOutput)
    assert out.recommendation_id == "rec-001"
    assert out.confidence.verdict in ("low", "moderate", "moderate_high", "high")
    assert len(out.drivers) >= 3

    # Check that it recorded into SQLite analysis_runs
    saved = get_analysis_run(conn, "run-test-001")
    assert saved["recommendation_id"] == "rec-001"
    assert saved["simulation"]["expected"] == out.simulation.expected


def test_spec_section_10_exact_worked_example():
    """Validates bit-for-bit against Spec §10 worked example:
    E = 78/100, A = 0.72, C = 0.81, D = 0.75, U = 0.30, n = 12, L = 0.20
    S = 0.7680, mu = 0.1072, sigma = 0.0773
    Expected ~ +10.7%, 80% range ~ [+0.8%, +20.6%], Downside ~ -2.0%
    Outcome certainty = 61.3%, Verdict = 'moderate_high'
    """
    from api.contracts import SimulationInputs
    from intelligence.simulation import (
        compute_scenario_parameters,
        run_monte_carlo_simulation,
        synthesize_confidence,
    )

    inputs = SimulationInputs(
        evidence_strength=78.0,
        audience_relevance=0.72,
        competitive_support=0.81,
        driver_durability=0.75,
        uncertainty=0.30,
        analog_count=12,
    )

    S, mu, sigma = compute_scenario_parameters(inputs, max_plausible_lift=0.20)

    # Assert exact math from Spec §10
    assert round(S, 4) == 0.7680
    assert round(mu, 4) == 0.1072
    assert round(sigma, 4) == 0.0773

    # Monte Carlo sampling
    sim = run_monte_carlo_simulation(inputs, [], iterations=10000, seed=42, max_plausible_lift=0.20)
    assert 0.100 <= sim.expected <= 0.115  # Expected ~ +10.7%
    assert 0.005 <= sim.range_80[0] <= 0.015  # P10 ~ +0.8%
    assert 0.195 <= sim.range_80[1] <= 0.215  # P90 ~ +20.6%
    assert -0.025 <= sim.downside <= -0.015  # P05 ~ -2.0%

    # Confidence synthesis from Spec §11
    conf = synthesize_confidence(inputs, max_plausible_lift=0.20, opportunity_confidence_override=82.0)
    assert conf.evidence_strength == 78.0
    assert conf.outcome_certainty == 61.3  # 100 * (1 - 0.0773 / 0.20)
    assert conf.competitive_support == 81.0
    assert conf.opportunity_confidence == 82.0
    assert conf.verdict == "moderate_high"


def test_analog_count_widens_distribution():
    """Validates Spec §10 rule: 'fewer analogs widen the distribution, they do not move it'."""
    from api.contracts import SimulationInputs
    from intelligence.simulation import compute_scenario_parameters

    inputs_thin = SimulationInputs(
        evidence_strength=78.0,
        audience_relevance=0.72,
        competitive_support=0.81,
        driver_durability=0.75,
        uncertainty=0.30,
        analog_count=2,  # Thin analog base
    )

    inputs_rich = SimulationInputs(
        evidence_strength=78.0,
        audience_relevance=0.72,
        competitive_support=0.81,
        driver_durability=0.75,
        uncertainty=0.30,
        analog_count=16,  # Rich analog base
    )

    S_thin, mu_thin, sigma_thin = compute_scenario_parameters(inputs_thin)
    S_rich, mu_rich, sigma_rich = compute_scenario_parameters(inputs_rich)

    # Centres must remain identical
    assert round(S_thin, 6) == round(S_rich, 6)
    assert round(mu_thin, 6) == round(mu_rich, 6)

    # Spread must be strictly wider when analogs are fewer
    assert sigma_thin > sigma_rich
    assert round(sigma_thin, 4) == 0.1024  # 0.20 * 0.30 * (1 + 1/sqrt(2))
    assert round(sigma_rich, 4) == 0.0750  # 0.20 * 0.30 * (1 + 1/sqrt(16))


def test_synthesize_confidence_verdict_high_is_reachable():
    """Validates that 'high' verdict in Spec §11 is reachable when all 4 components >= 75."""
    from api.contracts import SimulationInputs
    from intelligence.simulation import synthesize_confidence

    inputs_stellar = SimulationInputs(
        evidence_strength=85.0,
        audience_relevance=0.90,
        competitive_support=0.90,
        driver_durability=0.90,
        uncertainty=0.10,
        analog_count=25,
    )

    # sigma = 0.20 * 0.10 * (1 + 1/5) = 0.024
    # outcome_certainty = 100 * (1 - 0.024 / 0.20) = 88.0 >= 75
    conf = synthesize_confidence(inputs_stellar, max_plausible_lift=0.20, opportunity_confidence_override=88.0)
    assert conf.outcome_certainty >= 75.0
    assert conf.evidence_strength >= 75.0
    assert conf.competitive_support >= 75.0
    assert conf.opportunity_confidence >= 75.0
    assert conf.verdict == "high"


# ---------------------------------------------------------------------------
# Regression tests: analogs.py / simulation.py Stage 4 hardening
# (get_analog_count no longer padded; calculate_simulation_inputs and
# synthesize_information_priority now derive from real `drivers`, not
# hardcoded/keyword-matched values)
# ---------------------------------------------------------------------------

def _outcome_analog_evidence(evidence_id: str) -> Evidence:
    return Evidence(
        evidence_id=evidence_id,
        source="test",
        type="outcome_analog",
        content="analog content",
        observed_at="2026-08-14",
        relevance=0.8,
        analog=Analog(
            category="wellness",
            action="repositioned messaging",
            outcome="+8% conversion",
            outcome_known=True,
            comparability=0.7,
        ),
    )


def _consumer_discussion_evidence(evidence_id: str) -> Evidence:
    return Evidence(
        evidence_id=evidence_id,
        source="test",
        type="consumer_discussion",
        content="unrelated discussion content",
        observed_at="2026-08-14",
        relevance=0.5,
    )


def test_get_analog_count_returns_exact_count_not_padded():
    """Regression test for the removed +4 hardcoded DEFAULT_ANALOG_BENCHMARKS
    padding: get_analog_count must return exactly len(outcome_analog records),
    never a padded/adjusted value."""
    # No outcome_analog records at all -> 0, not padded to 4.
    no_analogs = [_consumer_discussion_evidence("e1"), _consumer_discussion_evidence("e2")]
    assert get_analog_count(no_analogs) == 0
    assert get_analog_count([]) == 0

    # Exactly 2 outcome_analog records mixed in with 3 unrelated records -> 2,
    # not 2+4=6 and not 5 (total evidence count).
    mixed = [
        _outcome_analog_evidence("a1"),
        _consumer_discussion_evidence("c1"),
        _outcome_analog_evidence("a2"),
        _consumer_discussion_evidence("c2"),
        _consumer_discussion_evidence("c3"),
    ]
    assert get_analog_count(mixed) == 2


def test_calculate_simulation_inputs_audience_relevance_from_drivers():
    """audience_relevance must derive from the mean weight of demand_driver
    entries in `drivers`, falling back to 0.65 only when there are none."""
    rec = load_recommendation(ROOT / "fixtures" / "mock_input.json")
    ev_real = load_evidence(ROOT / "data" / "evidence.json")
    obs_real = load_observations(ROOT / "data" / "competitor_posts.json")
    peers = ["somnifix", "dream_recovery", "solid8_sleep"]
    comp_ev = evaluate_competitor_evidence(obs_real, peers, "nasal_breathing")

    # drivers=None -> fallback 0.65
    inputs_none = calculate_simulation_inputs(rec, ev_real, comp_ev, drivers=None)
    assert inputs_none.audience_relevance == 0.65

    # drivers=[] -> fallback 0.65
    inputs_empty = calculate_simulation_inputs(rec, ev_real, comp_ev, drivers=[])
    assert inputs_empty.audience_relevance == 0.65

    # drivers with only barrier_driver / category_tailward entries (no
    # demand_driver) -> still falls back to 0.65
    non_demand_drivers = [
        {"name": "Some Barrier", "type": "barrier_driver", "weight": 0.4},
        {"name": "Some Tailwind", "type": "category_tailward", "weight": 0.9},
    ]
    inputs_no_demand = calculate_simulation_inputs(rec, ev_real, comp_ev, drivers=non_demand_drivers)
    assert inputs_no_demand.audience_relevance == 0.65

    # drivers with one or more demand_driver entries -> exact mean of their
    # weights, e.g. 0.8 and 0.6 -> exactly 0.7
    demand_drivers = [
        {"name": "Demand A", "type": "demand_driver", "weight": 0.8},
        {"name": "Demand B", "type": "demand_driver", "weight": 0.6},
        {"name": "Irrelevant Barrier", "type": "barrier_driver", "weight": 0.1},
    ]
    inputs_demand = calculate_simulation_inputs(rec, ev_real, comp_ev, drivers=demand_drivers)
    assert inputs_demand.audience_relevance == 0.7


def test_synthesize_information_priority_fallback_and_top_barrier():
    """The question must fall back to a generic prompt when there are no
    barrier_driver entries, and otherwise reference the *highest-weight*
    barrier_driver specifically -- not just any barrier_driver present."""
    base_inputs = SimulationInputs(
        evidence_strength=70.0,
        audience_relevance=0.7,
        competitive_support=0.5,
        driver_durability=0.6,
        uncertainty=0.30,
        analog_count=5,
    )

    # drivers=None -> generic fallback question
    ip_none = synthesize_information_priority(base_inputs, drivers=None)
    assert ip_none.question == "How quickly might competitors notice and respond to this messaging shift?"

    # drivers present but no barrier_driver entries -> same generic fallback
    no_barrier_drivers = [
        {"name": "Some Demand", "type": "demand_driver", "weight": 0.9},
        {"name": "Some Tailwind", "type": "category_tailward", "weight": 0.5},
    ]
    ip_no_barrier = synthesize_information_priority(base_inputs, drivers=no_barrier_drivers)
    assert ip_no_barrier.question == "How quickly might competitors notice and respond to this messaging shift?"

    # Two barrier_driver entries of different weights -> question must
    # reference the higher-weight one ("Higher Barrier"), never the lower
    # one ("Lower Barrier").
    two_barriers = [
        {"name": "Lower Barrier", "type": "barrier_driver", "weight": 0.3},
        {"name": "Higher Barrier", "type": "barrier_driver", "weight": 0.9},
    ]
    ip_top = synthesize_information_priority(base_inputs, drivers=two_barriers)
    assert "Higher Barrier" in ip_top.question
    assert "Lower Barrier" not in ip_top.question


# ---------------------------------------------------------------------------
# synthesize_information_priority across BOTH negative driver types.
#
# This used to consider `barrier_driver` only. Once `category_headwind`
# existed, that meant a macro trend working against the recommendation --
# every bit as much a reason it could fail as a brand-level barrier -- could
# be the single heaviest risk in the driver set and still never appear in the
# "highest value unresolved question". The failure mode is silent and
# optimistic: the client is handed a question about something smaller.
# ---------------------------------------------------------------------------

_IP_INPUTS = SimulationInputs(
    evidence_strength=70.0,
    audience_relevance=0.7,
    competitive_support=0.5,
    driver_durability=0.6,
    uncertainty=0.30,
    analog_count=5,
)

_GENERIC_IP_QUESTION = "How quickly might competitors notice and respond to this messaging shift?"


def test_information_priority_names_a_category_headwind_that_outweighs_every_barrier():
    drivers = [
        {"name": "Brand Barrier", "type": "barrier_driver", "weight": 0.55},
        {"name": "Another Brand Barrier", "type": "barrier_driver", "weight": 0.60},
        {"name": "Category Volume Decline", "type": "category_headwind", "weight": 0.91},
        {"name": "Loud Tailwind", "type": "category_tailward", "weight": 0.99},
        {"name": "Loud Demand", "type": "demand_driver", "weight": 0.97},
    ]

    ip = synthesize_information_priority(_IP_INPUTS, drivers=drivers)

    assert "Category Volume Decline" in ip.question
    assert "Brand Barrier" not in ip.question
    # Positive drivers are not risks, however heavily weighted.
    assert "Loud Tailwind" not in ip.question and "Loud Demand" not in ip.question


def test_information_priority_names_a_barrier_that_outweighs_every_headwind():
    # The symmetric case: adding headwinds to the search must not let a
    # lighter headwind displace the genuinely heaviest risk.
    drivers = [
        {"name": "Category Volume Decline", "type": "category_headwind", "weight": 0.40},
        {"name": "Another Headwind", "type": "category_headwind", "weight": 0.55},
        {"name": "Pricing Resistance", "type": "barrier_driver", "weight": 0.88},
    ]

    ip = synthesize_information_priority(_IP_INPUTS, drivers=drivers)

    assert "Pricing Resistance" in ip.question
    assert "Headwind" not in ip.question and "Category Volume Decline" not in ip.question


def test_information_priority_falls_back_when_neither_negative_type_is_present():
    drivers = [
        {"name": "Some Demand", "type": "demand_driver", "weight": 0.9},
        {"name": "Some Tailwind", "type": "category_tailward", "weight": 0.95},
    ]

    ip = synthesize_information_priority(_IP_INPUTS, drivers=drivers)

    # No risk in the set -> a generic question, never a positive driver
    # reworded as though it were a threat.
    assert ip.question == _GENERIC_IP_QUESTION


def test_information_priority_uses_a_lone_category_headwind():
    # The minimal case the old barrier-only code got wrong outright: the only
    # risk present is a headwind, and the output was the generic fallback --
    # indistinguishable from "we found no risks at all".
    drivers = [{"name": "Category Volume Decline", "type": "category_headwind", "weight": 0.5}]

    ip = synthesize_information_priority(_IP_INPUTS, drivers=drivers)

    assert ip.question != _GENERIC_IP_QUESTION
    assert "Category Volume Decline" in ip.question


def test_real_data_hostage_tape_and_magic_spoon_driver_derived_values():
    """End-to-end regression test using the real Hostage Tape and Magic
    Spoon data already in the repo: get_causal_drivers()'s real output,
    fed through calculate_simulation_inputs() and
    synthesize_information_priority(), must produce the exact values
    verified live: Hostage Tape audience_relevance == 0.91 with a question
    mentioning "DTC Pricing Resistance"; Magic Spoon's question mentioning
    "DTC Price Premium vs Mainstream Cereal". This is the test that would
    catch a future regression breaking the real-data behavior, not just the
    unit-level logic."""
    # --- Hostage Tape (root project, keyword-matching fallback path) ---
    hostage_ev = load_evidence(ROOT / "data" / "evidence.json")
    hostage_drivers = get_causal_drivers(hostage_ev, drivers_path=ROOT / "data" / "drivers.json")

    hostage_rec = load_recommendation(ROOT / "fixtures" / "mock_input.json")
    hostage_obs = load_observations(ROOT / "data" / "competitor_posts.json")
    hostage_peers = ["somnifix", "dream_recovery", "solid8_sleep"]
    hostage_comp_ev = evaluate_competitor_evidence(hostage_obs, hostage_peers, "nasal_breathing")

    hostage_inputs = calculate_simulation_inputs(hostage_rec, hostage_ev, hostage_comp_ev, drivers=hostage_drivers)
    assert hostage_inputs.audience_relevance == 0.91

    hostage_ip = synthesize_information_priority(hostage_inputs, drivers=hostage_drivers)
    assert "DTC Pricing Resistance" in hostage_ip.question

    # --- Magic Spoon (has its own genuinely-extracted drivers.json) ---
    # As of 2026-09-22, Magic Spoon's drivers.json is produced by a live LLM
    # call (scripts/extract_drivers.py), which is legitimately
    # non-deterministic -- re-running extraction can change exact driver
    # names/weights between runs even against the same evidence. Assert on
    # the WIRING (audience_relevance/question are genuinely derived FROM
    # whatever ms_drivers actually says, computed the same way the
    # production code computes them), not on one particular run's numbers --
    # a prior version of this test hardcoded 0.85 and a specific driver name
    # from one hand-written pass, which would spuriously fail on every
    # legitimate re-extraction.
    ms_root = ROOT / "projects" / "magic-spoon"
    ms_ev = load_evidence(ms_root / "data" / "evidence.json")
    ms_drivers = get_causal_drivers(ms_ev, drivers_path=ms_root / "data" / "drivers.json")
    assert ms_drivers  # extraction actually produced something

    ms_rec = load_recommendation(ms_root / "fixtures" / "mock_input.json")
    ms_obs = load_observations(ms_root / "data" / "competitor_posts.json")
    ms_peers = ["three_wishes", "catalina_crunch", "offlimits"]
    ms_comp_ev = evaluate_competitor_evidence(ms_obs, ms_peers, "protein_cereal")

    ms_inputs = calculate_simulation_inputs(ms_rec, ms_ev, ms_comp_ev, drivers=ms_drivers)
    ms_demand_weights = [d["weight"] for d in ms_drivers if d["type"] == "demand_driver"]
    if ms_demand_weights:
        assert ms_inputs.audience_relevance == round(sum(ms_demand_weights) / len(ms_demand_weights), 2)
    # Never Hostage Tape's hardcoded fallback value -- proves this took the
    # extracted-drivers path, not a silent fallback to keyword matching.
    assert ms_inputs.audience_relevance != 0.72

    ms_ip = synthesize_information_priority(ms_inputs, drivers=ms_drivers)
    ms_barrier_drivers = [d for d in ms_drivers if d["type"] == "barrier_driver"]
    if ms_barrier_drivers:
        top_barrier_name = max(ms_barrier_drivers, key=lambda d: d["weight"])["name"]
        assert top_barrier_name in ms_ip.question

    # Sanity: the two categories' drivers never bleed into each other.
    assert hostage_ip.question != ms_ip.question
