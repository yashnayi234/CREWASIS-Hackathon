"""Score a candidate action against the evidence that actually supports IT.

THE PROBLEM THIS SOLVES
-----------------------
`run_decision_intelligence` scores a recommendation using the project's
WHOLE corpus: `calculate_simulation_inputs` reads every evidence record and
every driver, and nothing anywhere reads the recommendation's action text.
That is correct when there is one hand-supplied hypothesis to judge. It
breaks the moment you generate several candidate actions, because every
candidate then receives an identical verdict and an identical expected
lift -- a ranking that is pure presentation order dressed up as analysis.

WHAT CHANGES, AND WHAT DELIBERATELY DOES NOT
--------------------------------------------
The frozen formulas are untouched (AGENTS.md rule 5). This module calls the
exact same `calculate_simulation_inputs`, `run_monte_carlo_simulation` and
`synthesize_confidence` the main pipeline calls, in the same order, with
the same constants -- only their INPUTS are narrowed.

Be precise about how far that reaches, because the first version of this
docstring undersold it. Narrowing `evidence_list` re-scopes FOUR of spec
section 10's terms, not one: `evidence_strength` and `audience_relevance`
(both intended), and also `analog_count` -- which the spec defines over the
evidence STORE, not one action's citations -- and `driver_durability`,
which `evaluate_durability` computes from evidence rather than from the
drivers this module narrows. The honest description is therefore an
ACTION-SCOPED VARIANT of the section 10/11 pipeline that reuses the frozen
arithmetic, not "the frozen pipeline run over less evidence". A
code-reviewer pass judged this legal under rule 5 (no formula edited) but
correctly rejected the narrower framing.

The inputs, then:

  - `evidence_list` is narrowed to the records the candidate actually
    cites. Spec section 10 defines evidence_strength over "supporting
    evidence", and for a specific action the supporting evidence is its own
    citations -- crediting an action with records that have nothing to do
    with it was always the looser reading. An action citing four
    high-relevance records now genuinely outscores one citing a single
    record, because `min(1, n/10)` finally sees a real n.
  - `drivers` is narrowed to those whose own `evidence_ids` overlap the
    candidate's citations, so `audience_relevance` and the durability read
    reflect the drivers bearing on THIS action.
  - `competitor_evidence` is deliberately NOT narrowed. Peer velocity is a
    property of the market, not of the action being considered, and
    slicing it per candidate would be meaningless.

HONEST CONSEQUENCE
------------------
Scoping evidence to citations makes scores LOWER, not higher, and usually
much lower: `min(1, n/10)` means an action citing 4 of a project's records
tops out at 40% of the achievable evidence strength. That is the truthful
answer -- an action backed by four records IS weakly evidenced -- and it is
why the ranking is informative.

What that does NOT license is the obvious follow-on advice. An earlier
version of this docstring said the correct response to a "low" verdict is
to collect more evidence. On the first project this ran against, that was
false: every candidate showed `outcome_certainty = 40.0`, which comes from
`analog_count = 0` (no `outcome_analog` records at all), and with that term
at zero no action can exceed a "moderate" verdict however much review or
pricing evidence is added. Which constraint actually binds is a property of
the project, so the endpoint computes it per request rather than asserting
a general rule here (see `_scoring_note` in api/main.py). Never widen the
scoring window to make a number look better; but do not assume more of the
same evidence type is the remedy either.
"""

from typing import Any, Optional

from api.contracts import CompetitorEvidence, Evidence, Recommendation
from intelligence.drivers import NEGATIVE_DRIVER_TYPES
from intelligence.simulation import (
    DEFAULT_MAX_PLAUSIBLE_LIFT,
    calculate_simulation_inputs,
    run_monte_carlo_simulation,
    synthesize_confidence,
)


def _cited_drivers(drivers: list[dict], cited_ids: set[str]) -> list[dict]:
    """Drivers whose own citations overlap this action's citations.

    A driver with no `evidence_ids` (the keyword-matching fallback path, or
    any file written before citations were persisted) cannot be matched to
    an action, so it is excluded rather than assumed relevant -- attributing
    an untraceable driver to a specific action would be exactly the kind of
    unsupported link this codebase keeps having to remove.
    """
    matched = []
    for d in drivers or []:
        ids = d.get("evidence_ids")
        if isinstance(ids, list) and cited_ids.intersection(ids):
            matched.append(d)
    return matched


def score_action(
    recommendation: Recommendation,
    action: str,
    cited_evidence_ids: list[str],
    evidence_list: list[Evidence],
    drivers: list[dict],
    competitor_evidence: CompetitorEvidence,
    declared_uncertainty: float = 0.30,
    max_plausible_lift: float = DEFAULT_MAX_PLAUSIBLE_LIFT,
    iterations: int = 10000,
    seed: int = 42,
) -> dict[str, Any]:
    """Run the frozen pipeline over only the evidence backing this action.

    Returns the simulation, the confidence breakdown, the scoped inputs,
    and which drivers support versus oppose the action -- the last of those
    is reported rather than folded into a number, because the spec's
    formulas have no term for it and inventing one would not be the spec.
    """
    cited = set(cited_evidence_ids or [])
    scoped_evidence = [e for e in evidence_list if e.evidence_id in cited]

    if not scoped_evidence:
        # No traceable support: report that, do not fall back to the whole
        # corpus. Silently widening the window is how an ungrounded action
        # would come to look as well-evidenced as a grounded one.
        return {
            "scorable": False,
            "reason": (
                "none of this action's cited evidence_ids resolve to real records, "
                "so it cannot be scored against evidence"
            ),
            "supporting_drivers": [],
            "opposing_drivers": [],
        }

    scoped_drivers = _cited_drivers(drivers, cited)

    # Note: `calculate_simulation_inputs` accepts a Recommendation but never
    # reads it -- only synthesize_opportunity consumes one, and that is not
    # called here. This copy is documentation of which action produced the
    # score, not an input to it. Nothing in this product analyses the
    # WORDING of an action, and no reader should come away thinking it does.
    scoped_rec = recommendation.model_copy(update={"action": action})

    # `calculate_simulation_inputs` substitutes a neutral audience_relevance
    # of 0.65 when the driver set contains no demand_driver. Under
    # whole-corpus scoring that almost never fires. Under action scoping it
    # fires routinely -- and it is load-bearing enough to flip the SIGN of
    # the headline number: an action with zero supporting drivers scored
    # +0.2% (green) on that default where the evidence alone gives -6.2%
    # (red). The fallback is pre-existing and shared with project-level
    # scoring, so it is not changed here, but a number resting on it must
    # never be presented as though evidence produced it.
    scoped_demand = [d for d in scoped_drivers if d.get("type") == "demand_driver"]
    imputed_inputs = [] if scoped_demand else ["audience_relevance"]

    inputs = calculate_simulation_inputs(
        recommendation=scoped_rec,
        evidence_list=scoped_evidence,
        competitor_evidence=competitor_evidence,
        drivers=scoped_drivers,
        declared_uncertainty=declared_uncertainty,
    )
    simulation = run_monte_carlo_simulation(
        inputs=inputs,
        evidence_list=scoped_evidence,
        iterations=iterations,
        seed=seed,
    )
    confidence = synthesize_confidence(inputs, max_plausible_lift=max_plausible_lift)

    supporting = [d for d in scoped_drivers if d.get("type") not in NEGATIVE_DRIVER_TYPES]
    opposing = [d for d in scoped_drivers if d.get("type") in NEGATIVE_DRIVER_TYPES]

    return {
        "scorable": True,
        "evidence_scored": [e.evidence_id for e in scoped_evidence],
        # Citations that no longer resolve. The caller must render
        # `evidence_scored`, not the count recorded at generation time --
        # otherwise a deleted record leaves a traceable-looking citation
        # beside a score that no longer includes it.
        "evidence_missing": sorted(cited - {e.evidence_id for e in scoped_evidence}),
        "imputed_inputs": imputed_inputs,
        "simulation": simulation,
        "confidence": confidence,
        "inputs": inputs,
        "supporting_drivers": [
            {"name": d.get("name"), "type": d.get("type"), "weight": d.get("weight")}
            for d in supporting
        ],
        "opposing_drivers": [
            {"name": d.get("name"), "type": d.get("type"), "weight": d.get("weight")}
            for d in opposing
        ],
    }
