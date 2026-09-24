"""M1 Recommendation Intake (Engineer 1).

An adapter, not an integration: reads one recommendation from a fixture
file for the hackathon. Should be trivial to point at a real CREWASIS
export later -- keep the fixture-reading and the parsing separate for
exactly that reason.
"""

import json
from pathlib import Path

from api.collection import load_observations
from api.contracts import Evidence, Recommendation

__all__ = ["load_recommendation", "load_evidence", "load_observations"]


def load_recommendation(fixture_path: str | Path) -> Recommendation:
    data = json.loads(Path(fixture_path).read_text())
    return Recommendation.model_validate(data)


def load_evidence(fixture_path: str | Path) -> list[Evidence]:
    """Evidence array is part of Engineer 1's guarantee (spec section 5),
    loaded the same way as the recommendation: a fixture for the
    hackathon, a real CREWASIS/evidence-store export later."""
    data = json.loads(Path(fixture_path).read_text())
    return [Evidence.model_validate(item) for item in data]
