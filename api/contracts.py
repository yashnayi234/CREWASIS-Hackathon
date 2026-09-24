"""
The frozen integration contract (Technical Build Spec V2, section 6).

Rules from the spec, restated so nobody "forgets" while editing this file:
  - Agreed by both engineers in the first three hours of Day 1, then frozen.
  - No silent additions. A field on one side and not the other breaks
    integration on Day 4 -- that already happened once in an earlier draft.
  - If a field turns out to be wrong, it gets discussed and changed once,
    together, and both engineers update in the same sitting.

Engineer 1 (Evidence Acquisition) guarantees: Recommendation, Evidence[],
CompetitorObservation[], all matching this file, via M1/M5/M6/M10.

Engineer 2 (Decision Intelligence) guarantees: DecisionOutput, given
anything that matches the input contract, via M2/M3/M4/M7/M8.
"""

from typing import Literal, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# 6.1 Recommendation
# ---------------------------------------------------------------------------

class Signal(BaseModel):
    topic: str
    trend_stage: Literal["emerging", "accelerating", "mainstream", "saturating", "declining"]


class Recommendation(BaseModel):
    recommendation_id: str
    action: str
    category: str
    brand: str
    hazra_score: float = Field(ge=0, le=1)
    signal: Signal


# ---------------------------------------------------------------------------
# 6.2 Evidence (two shapes, distinguished by `type`)
# ---------------------------------------------------------------------------

class Analog(BaseModel):
    category: str
    action: str
    outcome: str
    outcome_known: bool
    comparability: float = Field(ge=0, le=1)


class Evidence(BaseModel):
    evidence_id: str
    source: str
    type: Literal["consumer_discussion", "outcome_analog"] | str
    content: str
    observed_at: str  # date, e.g. "2026-08-14"
    relevance: float = Field(ge=0, le=1)
    # Present only when type == "outcome_analog".
    analog: Optional[Analog] = None


# ---------------------------------------------------------------------------
# 6.3 CompetitorObservation (one record per post; velocity is NOT here --
# it is a theme-level measure computed by M7 across many observations)
# ---------------------------------------------------------------------------

class RawEngagement(BaseModel):
    likes: int
    comments: int
    shares: int  # includes retweets and reposts


class CompetitorObservation(BaseModel):
    competitor: str
    platform: str
    post_id: str
    theme: str
    format: str
    posted_at: str  # date
    audience_size_observed_at_collection: int
    raw_engagement: RawEngagement
    engagement_rate: float
    collected_at: str  # date
    source_type: Literal["public_post"] | str
    source_url: str
    collection_confidence: float = Field(ge=0, le=1)


# ---------------------------------------------------------------------------
# 6.4 DecisionOutput (Engineer 2's guarantee -- included here because it is
# part of the same frozen contract both sides sign off on)
# ---------------------------------------------------------------------------

class SimulationInputs(BaseModel):
    evidence_strength: float
    audience_relevance: float
    competitive_support: float
    driver_durability: float
    uncertainty: float
    analog_count: int


class Simulation(BaseModel):
    expected: float
    range_80: tuple[float, float]
    downside: float
    inputs: SimulationInputs
    assumptions: list[str]


class Durability(BaseModel):
    class_: Literal["short_term_trigger", "medium_term_shift", "long_term_structural", "medium_to_long"] = Field(
        alias="class"
    )
    score: float = Field(ge=0, le=1)

    model_config = {"populate_by_name": True}


class Opportunity(BaseModel):
    stage: Literal["emerging", "accelerating", "mainstream", "saturating", "declining"]
    urgency: Literal["low", "medium", "high"]
    window: str


class ThemeVelocity(BaseModel):
    competitor: str
    theme: str
    velocity: Optional[float] = None
    basis: str


class CompetitorEvidence(BaseModel):
    peers_total: int
    peers_positive: int
    theme_velocity: list[ThemeVelocity]
    patterns: list = []


class Confidence(BaseModel):
    evidence_strength: float
    outcome_certainty: float
    competitive_support: float
    opportunity_confidence: float
    verdict: Literal["low", "moderate", "moderate_high", "high"]


class InformationPriority(BaseModel):
    question: str
    level: Literal["low", "medium", "high"]


class ProvenanceRecord(BaseModel):
    """Section 9, M10. source_url present iff a public URL exists;
    source_id and source_label are always present."""

    source: str
    source_type: str
    source_id: str
    source_url: Optional[str] = None
    source_label: str
    platform: Optional[str] = None
    metric: str
    value: float
    collected_at: str  # ISO datetime, e.g. "2026-09-22T14:10:00Z"
    confidence: float = Field(ge=0, le=1)


class DecisionOutput(BaseModel):
    recommendation_id: str
    drivers: list
    durability: Durability
    simulation: Simulation
    opportunity: Opportunity
    competitor_evidence: CompetitorEvidence
    confidence: Confidence
    information_priority: InformationPriority
    provenance: list[ProvenanceRecord]
