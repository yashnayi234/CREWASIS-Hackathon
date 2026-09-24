"""Engineer 2 Decision Intelligence Package.

Modules:
- M2: Driver extraction & decomposition (intelligence.drivers)
- M3/M8: Opportunity evaluation & Monte Carlo simulation (intelligence.simulation)
- M4: Outcome analogs matching (intelligence.analogs)
- M7: Theme velocity calculation & dormancy handling (intelligence.velocity)
- Pipeline: End-to-end DecisionOutput synthesis (intelligence.pipeline)
"""

from intelligence.pipeline import run_decision_intelligence
from intelligence.velocity import compute_peer_theme_velocity, evaluate_competitor_evidence
from intelligence.drivers import extract_causal_drivers, compute_evidence_strength, evaluate_durability
from intelligence.simulation import calculate_simulation_inputs, run_monte_carlo_simulation

__all__ = [
    "run_decision_intelligence",
    "compute_peer_theme_velocity",
    "evaluate_competitor_evidence",
    "extract_causal_drivers",
    "compute_evidence_strength",
    "evaluate_durability",
    "calculate_simulation_inputs",
    "run_monte_carlo_simulation",
]
