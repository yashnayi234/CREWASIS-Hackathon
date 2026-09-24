"""M6 Public Competitor Data Collection (Engineer 1).

Manual by design (spec section 5: "M6 is manual work by design"). This
module is the thin layer a human uses while hand-collecting public posts:
it computes the frozen engagement_rate formula (section 10, shared with
Engineer 2's M7 so collection and analysis cannot drift apart) and appends
a validated CompetitorObservation to the local dataset file.

Sources: strictly public, post-level data -- likes, comments, shares/
retweets, view counts where exposed. Not collected: proprietary analytics,
private traffic data, anything behind an account the brand doesn't own.
"""

import json
from pathlib import Path

from api.contracts import CompetitorObservation, RawEngagement


def compute_engagement_rate(likes: int, comments: int, shares: int, audience_size_observed_at_collection: int) -> float:
    """Frozen formula, spec section 10.

    (likes + comments + shares) / audience_size_observed_at_collection

    shares includes retweets/reposts. Saves and watch time are NOT
    included -- we do not collect them. Denominator is audience size at
    COLLECTION, not at posting, because historical follower counts are
    not public (this understates the rate for older posts on growing
    accounts -- see spec section 7, Data Assumptions).

    Worked example from the spec: (32400 + 1268 + 940) / 412000 = 0.084
    """
    return (likes + comments + shares) / audience_size_observed_at_collection


def record_observation(
    *,
    competitor: str,
    platform: str,
    post_id: str,
    theme: str,
    format: str,
    posted_at: str,
    audience_size_observed_at_collection: int,
    likes: int,
    comments: int,
    shares: int,
    collected_at: str,
    source_url: str,
    collection_confidence: float,
    source_type: str = "public_post",
) -> CompetitorObservation:
    engagement_rate = compute_engagement_rate(likes, comments, shares, audience_size_observed_at_collection)
    return CompetitorObservation(
        competitor=competitor,
        platform=platform,
        post_id=post_id,
        theme=theme,
        format=format,
        posted_at=posted_at,
        audience_size_observed_at_collection=audience_size_observed_at_collection,
        raw_engagement=RawEngagement(likes=likes, comments=comments, shares=shares),
        engagement_rate=engagement_rate,
        collected_at=collected_at,
        source_type=source_type,
        source_url=source_url,
        collection_confidence=collection_confidence,
    )


def append_to_dataset(observation: CompetitorObservation, dataset_path: str | Path) -> None:
    """Append one hand-collected observation to the local JSON dataset.

    Missing metrics are never imputed (spec section 7): if a field
    couldn't be collected, it stays absent rather than guessed.
    """
    path = Path(dataset_path)
    records = json.loads(path.read_text()) if path.exists() else []
    records.append(observation.model_dump())
    path.write_text(json.dumps(records, indent=2))


def load_observations(dataset_path: str | Path) -> list[CompetitorObservation]:
    """Load and validate an array of CompetitorObservation records from a JSON dataset."""
    path = Path(dataset_path)
    if not path.exists():
        return []
    records = json.loads(path.read_text())
    return [CompetitorObservation.model_validate(item) for item in records]

