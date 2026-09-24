"""M3 & M8 Decision Simulation Engine (Engineer 2: Decision Intelligence).

Implements Spec §10 & §11 evidence-weighted scenario simulation:
- Step 1: Support Score S = 0.35*E + 0.25*A + 0.25*C + 0.15*D
- Step 2: Scenario Centre mu = L * (2*S - 1)
- Step 3: Scenario Spread sigma = L * U * (1 + 1 / sqrt(n))
- Step 4: Sample 10,000 draws from Normal(mu, sigma), clipped to [-2*L, +2*L]
- Step 5: Confidence Components & Rule-Based Verdict (Spec §11)
"""

import math
import random
from typing import Optional

from api.contracts import (
    CompetitorEvidence,
    Confidence,
    Evidence,
    InformationPriority,
    Opportunity,
    Recommendation,
    Simulation,
    SimulationInputs,
)
from intelligence.analogs import get_analog_count
from intelligence.drivers import (
    NEGATIVE_DRIVER_TYPES,
    compute_evidence_strength,
    evaluate_durability,
)

DEFAULT_MAX_PLAUSIBLE_LIFT = 0.20  # L = 0.20 declared assumption for messaging test (Spec §10)


def calculate_simulation_inputs(
    recommendation: Recommendation,
    evidence_list: list[Evidence],
    competitor_evidence: CompetitorEvidence,
    drivers: Optional[list[dict]] = None,
    declared_uncertainty: float = 0.30,
) -> SimulationInputs:
    """Compute quantified input parameters for the Monte Carlo simulation strictly per Spec §10.

    Inputs:
      E = evidence_strength / 100
      A = audience_relevance
      C = competitive_support
      D = driver_durability
      U = uncertainty
      n = analog_count
    """
    # 1. Evidence Strength (E in 0-100 scale):
    # Spec §10: 100 * mean(relevance of supporting evidence) * min(1, n_supporting / 10)
    evidence_strength = compute_evidence_strength(evidence_list)

    # 2. Audience Relevance (A in 0-1 scale):
    # Derived from the mean weight of demand_driver-type entries in the
    # project's actual (category-adaptive, see intelligence/drivers.py
    # get_causal_drivers) driver set -- how strongly the real
    # evidence-derived drivers indicate audience fit. Replaces a keyword
    # check on the word "recovery" in the recommendation's action text,
    # which only ever matched Hostage Tape's specific wording and had no
    # mechanism to produce a meaningful value for any other product.
    demand_weights = [d["weight"] for d in (drivers or []) if d.get("type") == "demand_driver"]
    if demand_weights:
        audience_relevance = round(sum(demand_weights) / len(demand_weights), 2)
    else:
        # Neutral default when there are no demand drivers to derive from
        # yet (e.g. a brand-new project with no evidence/extraction) --
        # matches the prior non-"recovery" fallback value.
        audience_relevance = 0.65

    # 3. Competitive Support (C in 0-1 scale):
    # Spec §10: "share of peers with a computable positive velocity on the focal theme,
    # adjusted by brand fit. Peers with null velocity are excluded from the denominator."
    computable_peers = [tv for tv in competitor_evidence.theme_velocity if tv.velocity is not None]
    if computable_peers:
        positive_peers = [tv for tv in computable_peers if tv.velocity > 0]
        competitive_support = round(len(positive_peers) / len(computable_peers), 2)
    else:
        # All peers are null / dormant -> 0.0
        competitive_support = 0.0

    # 4. Driver Durability (D in 0-1 scale):
    durability = evaluate_durability(evidence_list)
    driver_durability = durability.score

    # 5. Uncertainty (U in 0-1 scale):
    # Stated assumption for a messaging test (Spec §10 default = 0.30)
    uncertainty = declared_uncertainty

    # 6. Analog Count (n):
    # Evidence store records of type outcome_analog (Spec §10)
    analog_count = get_analog_count(evidence_list)

    return SimulationInputs(
        evidence_strength=evidence_strength,
        audience_relevance=audience_relevance,
        competitive_support=competitive_support,
        driver_durability=driver_durability,
        uncertainty=uncertainty,
        analog_count=analog_count,
    )


def compute_scenario_parameters(
    inputs: SimulationInputs,
    max_plausible_lift: float = DEFAULT_MAX_PLAUSIBLE_LIFT,
) -> tuple[float, float, float]:
    """Compute (S, mu, sigma) strictly per Spec §10 formulas.
    
    step 1   support score:
      S = 0.35*E + 0.25*A + 0.25*C + 0.15*D
    
    step 2   scenario centre:
      mu = L * (2*S - 1)          S = 0.5 gives mu = 0
    
    step 3   scenario spread:
      sigma = L * U * (1 + 1/sqrt(n))
              fewer analogs widen the distribution, they do not move it
    """
    E = inputs.evidence_strength / 100.0
    A = inputs.audience_relevance
    C = inputs.competitive_support
    D = inputs.driver_durability
    U = inputs.uncertainty
    n = max(1, inputs.analog_count)
    L = max_plausible_lift

    S = 0.35 * E + 0.25 * A + 0.25 * C + 0.15 * D
    mu = L * (2.0 * S - 1.0)
    sigma = L * U * (1.0 + 1.0 / math.sqrt(n))

    return S, mu, sigma


def run_monte_carlo_simulation(
    inputs: SimulationInputs,
    evidence_list: list[Evidence],
    iterations: int = 10000,
    seed: int = 42,
    max_plausible_lift: float = DEFAULT_MAX_PLAUSIBLE_LIFT,
) -> Simulation:
    """Execute stochastic Monte Carlo simulation strictly per Spec §10."""
    S, mu, sigma = compute_scenario_parameters(inputs, max_plausible_lift)
    L = max_plausible_lift

    rng = random.Random(seed)
    clip_min = -2.0 * L
    clip_max = 2.0 * L

    draws = []
    for _ in range(iterations):
        val = rng.gauss(mu, sigma)
        clipped = max(min(val, clip_max), clip_min)
        draws.append(clipped)

    draws.sort()

    expected_lift = round(sum(draws) / len(draws), 3)
    p10_idx = int(0.10 * iterations)
    p90_idx = int(0.90 * iterations)
    p05_idx = int(0.05 * iterations)

    range_80 = (round(draws[p10_idx], 3), round(draws[p90_idx], 3))
    downside = round(draws[p05_idx], 3)

    assumptions = [
        f"max_plausible_lift (L) = {L} for messaging repositioning",
        f"support score (S) = {round(S, 4)} from 0.35E + 0.25A + 0.25C + 0.15D",
        f"scenario centre (mu) = {round(mu, 4)}, spread (sigma) = {round(sigma, 4)} with n={inputs.analog_count} analogs",
    ]

    return Simulation(
        expected=expected_lift,
        range_80=range_80,
        downside=downside,
        inputs=inputs,
        assumptions=assumptions,
    )


def synthesize_opportunity(recommendation: Recommendation, inputs: SimulationInputs) -> Opportunity:
    """Evaluate opportunity stage, urgency, and window per Spec §10 M4."""
    if inputs.competitive_support == 0.0:
        urgency = "high"
        window = "near_term"
    else:
        urgency = "medium"
        window = "3-6_months"

    stage = recommendation.signal.trend_stage
    return Opportunity(
        stage=stage,
        urgency=urgency,
        window=window,
    )


def synthesize_confidence(
    inputs: SimulationInputs,
    max_plausible_lift: float = DEFAULT_MAX_PLAUSIBLE_LIFT,
    opportunity_confidence_override: Optional[float] = None,
) -> Confidence:
    """Compute confidence components and rule-based verdict strictly per Spec §11.
    
    Components (0-100 scale):
    - Evidence strength: M2, evidence_strength
    - Outcome certainty: M3, 100 * (1 - min(1, sigma / L))
    - Competitive support: M7, competitive_support * 100
    - Opportunity confidence: M4, agreement between momentum, durability, and saturation
    
    The Verdict Rule:
    - HIGH: all four components >= 75
    - MODERATE-HIGH: at least three components >= 70 and no component below 50
    - MODERATE: at least two components >= 50 and no component below 35
    - LOW: any component below 35, or fewer than two components >= 50
    """
    _, _, sigma = compute_scenario_parameters(inputs, max_plausible_lift)
    L = max_plausible_lift

    ev_strength = round(inputs.evidence_strength, 1)
    outcome_certainty = round(100.0 * (1.0 - min(1.0, sigma / L)), 1)
    comp_support = round(inputs.competitive_support * 100.0, 1)

    if opportunity_confidence_override is not None:
        opp_conf = round(opportunity_confidence_override, 1)
    else:
        # M4: agreement between momentum, durability, and saturation
        opp_conf = round((inputs.driver_durability * 100.0 * 0.60) + (inputs.audience_relevance * 100.0 * 0.40), 1)

    components = [ev_strength, outcome_certainty, comp_support, opp_conf]

    # Spec §11 Verdict Rule (strictly evaluated in mutually exclusive descending order)
    if all(c >= 75.0 for c in components):
        verdict = "high"
    elif sum(1 for c in components if c >= 70.0) >= 3 and all(c >= 50.0 for c in components):
        verdict = "moderate_high"
    elif sum(1 for c in components if c >= 50.0) >= 2 and all(c >= 35.0 for c in components):
        verdict = "moderate"
    else:
        verdict = "low"

    return Confidence(
        evidence_strength=ev_strength,
        outcome_certainty=outcome_certainty,
        competitive_support=comp_support,
        opportunity_confidence=opp_conf,
        verdict=verdict,
    )


def synthesize_information_priority(
    inputs: SimulationInputs, drivers: Optional[list[dict]] = None
) -> InformationPriority:
    """Identify the highest value unresolved question for the client.

    Derived from the actual highest-weight barrier_driver in the project's
    (category-adaptive) driver set, rather than a hardcoded question about
    "$1.00/strip pricing resistance" that only made sense for the mouth-tape
    example it was written for. Falls back to a generic, category-neutral
    question when no drivers are available yet (e.g. a brand-new project)."""
    level = "high" if inputs.uncertainty >= 0.30 else "medium"

    # Both negative types count. A category headwind is as much a reason the
    # recommendation could fail as a brand-level barrier is, and excluding it
    # would mean the "highest value unresolved question" silently ignored an
    # entire class of risk.
    risks = [d for d in (drivers or []) if d.get("type") in NEGATIVE_DRIVER_TYPES]
    if risks:
        top_risk = max(risks, key=lambda d: d["weight"])
        question = f"Can the proposed messaging shift overcome {top_risk['name']}?"
    else:
        question = "How quickly might competitors notice and respond to this messaging shift?"

    return InformationPriority(question=question, level=level)
