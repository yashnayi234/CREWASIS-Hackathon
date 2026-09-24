"""M5 Peer Configuration (Engineer 1).

The two-stage narrowing (category first, then size-matched peers) is
product logic performed by a person, not this module. What this module
builds: validation of a hand-written config that names 2-3 peers, their
audience size, and the stated reason each one qualifies -- plus recording
that rationale. It does NOT do category classification or automatic size
matching. See spec section 9, M5, and figure 5 for what this deliberately
does not automate.
"""

import json
from pathlib import Path

from pydantic import BaseModel, Field


class Peer(BaseModel):
    competitor: str
    platform: str
    audience_size: int
    reason: str = Field(min_length=1, description="Why this peer is a size-matched comparison, stated by a person")
    website_url: str | None = Field(
        default=None,
        description="Optional storefront domain, used by Stage 3 collectors (e.g. Shopify catalog "
                    "audits) to know where to look for this peer. Not required -- a peer confirmed "
                    "without one just can't be included in storefront-based collection.",
    )


class PeerConfig(BaseModel):
    category: str
    peers: list[Peer]

    def validate_peer_count(self) -> None:
        if not (2 <= len(self.peers) <= 3):
            raise ValueError(
                f"Peer set must have 2 or 3 named peers per the spec's definition of done; got {len(self.peers)}"
            )


def load_peer_config(config_path: str | Path) -> PeerConfig:
    data = json.loads(Path(config_path).read_text())
    config = PeerConfig.model_validate(data)
    config.validate_peer_count()
    return config


class PeerCandidate(BaseModel):
    """A suggested-but-not-yet-confirmed peer (Stage 2: assisted discovery).

    Separate from `Peer` on purpose: a candidate hasn't been reviewed by a
    person yet, so it carries a `source` (how it was found) and doesn't
    need to satisfy the 2-3 count rule. Confirming a candidate means a
    human (or an agent acting on a human's behalf) copies it into a
    `Peer` and POSTs it to /peers -- this file is never read directly by
    the analysis pipeline.
    """

    competitor: str
    platform: str
    estimated_audience_size: int | None = None
    reason: str = Field(min_length=1)
    source: str = Field(description="How this candidate was found, e.g. 'websearch_agent' or 'manual'")
    confidence: float = Field(ge=0, le=1, default=0.7)


class PeerCandidateSet(BaseModel):
    category: str
    researched_at: str
    candidates: list[PeerCandidate]


def load_peer_candidates(path: str | Path) -> PeerCandidateSet | None:
    p = Path(path)
    if not p.exists():
        return None
    return PeerCandidateSet.model_validate(json.loads(p.read_text()))


def save_peer_candidates(path: str | Path, candidate_set: PeerCandidateSet) -> None:
    Path(path).write_text(json.dumps(candidate_set.model_dump(), indent=2))
