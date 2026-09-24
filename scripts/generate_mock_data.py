"""Generate randomized-but-shape-correct Day 1 fixtures for the locked
example: brand = Hostage Tape, category = mouth tape / sleep wellness DTC.

Real, verifiable peers (SomniFix, Dream Recovery, Solid8 Sleep -- all
public competitors in this niche), but every quantitative value here is
randomly generated, not collected. That distinction is load-bearing, so
every synthetic record is tagged unmistakably:
    source_type          = "synthetic_placeholder"   (never "public_post")
    source_url            = "SYNTHETIC -- not yet collected"
    collection_confidence = 0.0

This satisfies spec section 5's Day 1 requirement (mock files, "correct
in shape even though the values are placeholders") without ever letting
a fabricated number pass as a real one -- spec section 7's rule. Real
collection (via api/cli.py) replaces this data peer by peer; see TASKS.md.

Run: python -m scripts.generate_mock_data
"""

import json
import random
from datetime import date, timedelta
from pathlib import Path

from api.collection import record_observation

random.seed(42)  # reproducible -- rerun any time, same output until reseeded

ROOT = Path(__file__).resolve().parent.parent
TODAY = date(2026, 9, 21)  # Day 1
THEME = "nasal_breathing"

RECOMMENDATION = {
    "recommendation_id": "rec-001",
    "action": "Test nasal-breathing recovery messaging",
    "category": "sleep wellness / mouth tape (DTC)",
    "brand": "Hostage Tape",
    "hazra_score": round(random.uniform(0.74, 0.88), 2),
    "signal": {"topic": THEME, "trend_stage": "accelerating"},
}

EVIDENCE = [
    {
        "evidence_id": "ev-synth-001", "source": "synthetic_placeholder",
        "type": "consumer_discussion",
        "content": "Nasal breathing during sleep increasingly framed as a recovery and energy lever, not just a snoring fix",
        "observed_at": "2026-08-20", "relevance": round(random.uniform(0.7, 0.95), 2),
    },
    {
        "evidence_id": "ev-synth-002", "source": "synthetic_placeholder",
        "type": "consumer_discussion",
        "content": "Morning grogginess and dry mouth cited as the trigger for trying mouth taping",
        "observed_at": "2026-08-25", "relevance": round(random.uniform(0.6, 0.9), 2),
    },
    {
        "evidence_id": "ev-synth-003", "source": "synthetic_placeholder",
        "type": "consumer_discussion",
        "content": "Skepticism thread about adhesive comfort and skin irritation for first-time users",
        "observed_at": "2026-09-01", "relevance": round(random.uniform(0.4, 0.7), 2),
    },
    {
        "evidence_id": "ev-synth-004", "source": "synthetic_placeholder",
        "type": "consumer_discussion",
        "content": "Creator content pairing mouth taping with broader sleep-optimization routines (magnesium, cool room, blue light)",
        "observed_at": "2026-09-05", "relevance": round(random.uniform(0.5, 0.85), 2),
    },
    {
        "evidence_id": "ev-synth-005", "source": "synthetic_placeholder",
        "type": "consumer_discussion",
        "content": "Comparison content directly pitting adhesive strength against comfort across brands",
        "observed_at": "2026-09-10", "relevance": round(random.uniform(0.6, 0.9), 2),
    },
    {
        "evidence_id": "ev-synth-006", "source": "historical_case_synthetic",
        "type": "outcome_analog",
        "content": "Placeholder analog: a DTC wellness brand shifted claim emphasis from a niche symptom fix to a general recovery/energy narrative",
        "observed_at": "2025-11-01", "relevance": round(random.uniform(0.6, 0.85), 2),
        "analog": {
            "category": "sleep wellness / mouth tape (DTC)",
            "action": "messaging shift to recovery framing",
            "outcome": "qualitative_positive",
            "outcome_known": False,
            "comparability": round(random.uniform(0.65, 0.88), 2),
        },
    },
    {
        "evidence_id": "ev-synth-007", "source": "historical_case_synthetic",
        "type": "outcome_analog",
        "content": "Placeholder analog: a sleep-adjacent DTC brand broadened from a single hero product claim to a routine/stack narrative",
        "observed_at": "2025-06-15", "relevance": round(random.uniform(0.5, 0.8), 2),
        "analog": {
            "category": "sleep wellness / mouth tape (DTC)",
            "action": "routine-based messaging expansion",
            "outcome": "unknown",
            "outcome_known": False,
            "comparability": round(random.uniform(0.5, 0.75), 2),
        },
    },
]

# competitor, platform, base audience size range, trend
# "up": recent window rate trends above prior window -> positive velocity
# "insufficient": too few on-theme posts in one window -> velocity null,
#                 by design (spec section 9: this is a feature, not a gap)
PEERS = [
    {"competitor": "somnifix", "platform": "instagram", "audience_range": (90_000, 150_000), "trend": "up"},
    {"competitor": "dream_recovery", "platform": "tiktok", "audience_range": (40_000, 90_000), "trend": "up"},
    {"competitor": "solid8_sleep", "platform": "instagram", "audience_range": (20_000, 60_000), "trend": "insufficient"},
]

FORMATS = ["short_video", "carousel", "static_image"]
OFF_THEMES = ["comfort", "unboxing", "routine_stack"]


def random_date(days_back_low: int, days_back_high: int) -> str:
    offset = random.randint(days_back_low, days_back_high)
    return (TODAY - timedelta(days=offset)).isoformat()


def gen_counts(audience_size: int, target_rate: float) -> tuple[int, int, int]:
    total = max(3, round(target_rate * audience_size))
    comments = max(1, round(total * random.uniform(0.03, 0.06)))
    shares = max(1, round(total * random.uniform(0.02, 0.05)))
    likes = max(1, total - comments - shares)
    return likes, comments, shares


def gen_post(competitor: str, platform: str, audience_size: int, theme: str,
             days_back_low: int, days_back_high: int, target_rate: float, idx: int):
    likes, comments, shares = gen_counts(audience_size, target_rate)
    return record_observation(
        competitor=competitor, platform=platform,
        post_id=f"synthetic-{competitor}-{idx:03d}",
        theme=theme, format=random.choice(FORMATS),
        posted_at=random_date(days_back_low, days_back_high),
        audience_size_observed_at_collection=audience_size,
        likes=likes, comments=comments, shares=shares,
        collected_at=TODAY.isoformat(),
        source_url="SYNTHETIC -- not yet collected",
        collection_confidence=0.0,
        source_type="synthetic_placeholder",
    )


def gen_peer_posts(peer: dict, idx_start: int) -> list:
    audience_size = random.randint(*peer["audience_range"])
    posts = []
    idx = idx_start

    if peer["trend"] == "up":
        # 3-4 on-theme posts in each window; recent rate > prior rate
        prior_rate = random.uniform(0.025, 0.045)
        recent_rate = prior_rate * random.uniform(1.25, 1.6)
        for _ in range(random.randint(3, 4)):
            posts.append(gen_post(peer["competitor"], peer["platform"], audience_size, THEME, 30, 59, prior_rate, idx))
            idx += 1
        for _ in range(random.randint(3, 4)):
            posts.append(gen_post(peer["competitor"], peer["platform"], audience_size, THEME, 0, 29, recent_rate, idx))
            idx += 1
    else:
        # deliberately insufficient: only 2 on-theme posts, both in the
        # recent window, none in the prior window -> velocity = null
        rate = random.uniform(0.02, 0.04)
        for _ in range(2):
            posts.append(gen_post(peer["competitor"], peer["platform"], audience_size, THEME, 0, 29, rate, idx))
            idx += 1

    # off-theme posts for context, spread across the last 60 days.
    # The deliberately-short peer gets a few more off-theme posts so its
    # total still lands in a believable per-competitor range even though
    # its on-theme count stays intentionally below the velocity minimum.
    n_off_theme = random.randint(3, 4) if peer["trend"] == "up" else random.randint(5, 7)
    for _ in range(n_off_theme):
        off_theme = random.choice(OFF_THEMES)
        rate = random.uniform(0.02, 0.05)
        posts.append(gen_post(peer["competitor"], peer["platform"], audience_size, off_theme, 0, 59, rate, idx))
        idx += 1

    return posts


def main():
    all_posts = []
    for peer in PEERS:
        all_posts.extend(gen_peer_posts(peer, idx_start=1))

    (ROOT / "fixtures" / "mock_input.json").write_text(json.dumps(RECOMMENDATION, indent=2) + "\n")
    (ROOT / "fixtures" / "mock_evidence.json").write_text(json.dumps(EVIDENCE, indent=2) + "\n")
    (ROOT / "fixtures" / "mock_competitors.json").write_text(
        json.dumps([p.model_dump() for p in all_posts], indent=2) + "\n"
    )

    by_peer = {}
    for p in all_posts:
        by_peer.setdefault(p.competitor, 0)
        by_peer[p.competitor] += 1
    print(f"Generated {len(all_posts)} synthetic posts total:")
    for competitor, n in by_peer.items():
        print(f"  {competitor}: {n}")
    print(f"Generated {len(EVIDENCE)} synthetic evidence records")


if __name__ == "__main__":
    main()
