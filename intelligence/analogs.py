"""M4 Outcome Analogs Matching Engine (Engineer 2: Decision Intelligence).

Matches historical outcome analogs present in a project's own Evidence set
(records of type outcome_analog) and reports their count. Per spec section
10: "Analogs enter the model only through n, which widens or narrows the
distribution. No coefficient is fitted to them" -- analog_count feeds the
frozen sigma formula (sigma = L*U*(1+1/sqrt(n))) and nothing else. It must
never move mu (the scenario centre), and it must never be padded with
values that aren't real evidence for the project being analyzed.
"""

from api.contracts import Analog, Evidence


def extract_outcome_analogs(evidence_list: list[Evidence]) -> list[Analog]:
    """Extract explicit outcome analogs present in the Evidence set."""
    analogs = []
    for e in evidence_list:
        if e.type == "outcome_analog" and e.analog is not None:
            analogs.append(e.analog)
    return analogs


def get_analog_count(evidence_list: list[Evidence]) -> int:
    """Spec section 10's worked example defines analog_count (n) as
    "Evidence store, records of type outcome_analog" -- nothing else.

    A prior version of this function unconditionally added 4 hardcoded,
    category-independent DTC-wellness benchmarks (hydration/electrolytes,
    nasal strips, weighted blankets, blue-light glasses) to every project's
    count regardless of whether they were remotely comparable to the
    category actually being analyzed. Removed 2026-09-21 as part of
    hardening Stage 4 for cross-category use: n=0 (clamped to 1 by
    compute_scenario_parameters' max(1, n)) is the honest answer for a
    project with no real analog evidence yet, and correctly produces a
    *wider* uncertainty spread -- "fewer analogs widen the distribution"
    is the whole point of the spec's formula; silently padding the count
    was quietly doing the opposite of what the spec's own principle
    intends. See git history for the removed DEFAULT_ANALOG_BENCHMARKS /
    compute_analog_prior_lift if a genuinely category-matched analog
    library is wanted later -- that would need to be looked up per
    category, not hardcoded once for every project.
    """
    return len(extract_outcome_analogs(evidence_list))
