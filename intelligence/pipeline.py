"""Decision Intelligence Synthesis Pipeline (Engineer 2: Decision Intelligence).

Orchestrates modules M2, M3, M4, M7, and M8 to generate the complete
DecisionOutput (Spec §6.4) and record the run in SQLite.
"""

from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from api.contracts import (
    CompetitorObservation,
    DecisionOutput,
    Evidence,
    ProvenanceRecord,
    Recommendation,
)
from api.evidence_store import connect, insert_analysis_run, provenance_for_post, provenance_for_signal
from intelligence.drivers import evaluate_durability, get_causal_drivers
from intelligence.simulation import (
    calculate_simulation_inputs,
    run_monte_carlo_simulation,
    synthesize_confidence,
    synthesize_information_priority,
    synthesize_opportunity,
)
from intelligence.velocity import evaluate_competitor_evidence


def run_decision_intelligence(
    recommendation: Recommendation,
    evidence_list: list[Evidence],
    observations: list[CompetitorObservation],
    peer_names: list[str],
    db_path: Optional[str | Path] = None,
    run_id: Optional[str] = None,
    drivers_path: Optional[str | Path] = None,
    cadence_path: Optional[str | Path] = None,
) -> DecisionOutput:
    """Execute complete Decision Intelligence pipeline for a given recommendation.
    
    Consumes:
        - Recommendation: Focal recommendation contract
        - Evidence: List of validated real or mock evidence records
        - Observations: List of validated real or mock competitor posts
        - Peer names: List of size-matched competitor identifiers
        
    Produces:
        - DecisionOutput: Validated contract output matching Spec §6.4
    """
    # 1. M7: Competitor Velocity & Dormancy Evaluation
    comp_evidence = evaluate_competitor_evidence(
        observations=observations,
        peer_names=peer_names,
        theme=recommendation.signal.topic,
        cadence_path=Path(cadence_path) if cadence_path else None,
    )

    # 2. M2: Causal Driver Extraction & Durability
    drivers = get_causal_drivers(evidence_list, drivers_path=Path(drivers_path) if drivers_path else None)
    durability = evaluate_durability(evidence_list)

    # 3. M3: Simulation Inputs
    sim_inputs = calculate_simulation_inputs(
        recommendation=recommendation,
        evidence_list=evidence_list,
        competitor_evidence=comp_evidence,
        drivers=drivers,
    )

    # 4. M8: Monte Carlo Simulation
    simulation = run_monte_carlo_simulation(
        inputs=sim_inputs,
        evidence_list=evidence_list,
        iterations=10000,
        seed=42,
    )

    # 5. Opportunity, Confidence & Information Priority
    opportunity = synthesize_opportunity(recommendation, sim_inputs)
    confidence = synthesize_confidence(sim_inputs)
    info_priority = synthesize_information_priority(sim_inputs, drivers=drivers)

    # 6. Provenance Aggregation
    provenance_records: list[ProvenanceRecord] = []
    if db_path:
        # connect() creates the file + schema if it doesn't exist yet --
        # gating on Path(db_path).exists() meant a brand-new project's
        # very first analysis run silently got zero provenance and was
        # never persisted at all (found live-testing a new "ridge-wallet"
        # project: no analysis_runs row, no DB file even created).
        conn = connect(db_path)
        # Add provenance for signals
        for ev in evidence_list[:5]:  # Key supporting signals
            try:
                prov = provenance_for_signal(conn, ev.evidence_id)
                provenance_records.append(prov)
            except KeyError:
                pass

        # Add provenance for key competitor posts
        for obs in observations[:5]:
            try:
                prov = provenance_for_post(conn, obs.competitor, obs.platform, obs.post_id)
                provenance_records.append(prov)
            except KeyError:
                pass

    # 7. Assemble Complete DecisionOutput
    output = DecisionOutput(
        recommendation_id=recommendation.recommendation_id,
        drivers=drivers,
        durability=durability,
        simulation=simulation,
        opportunity=opportunity,
        competitor_evidence=comp_evidence,
        confidence=confidence,
        information_priority=info_priority,
        provenance=provenance_records,
    )

    # 8. Record in SQLite if a database path was given
    if db_path:
        conn = connect(db_path)
        if run_id is None:
            run_id = f"run-{recommendation.recommendation_id}-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
        created_at = datetime.now(timezone.utc).isoformat()
        insert_analysis_run(conn, run_id=run_id, recommendation_id=recommendation.recommendation_id,
                            created_at=created_at, output=output.model_dump())

    return output
