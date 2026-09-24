"""M7 Theme Velocity Engine (Engineer 2: Decision Intelligence).

Calculates theme-level competitive velocity across peer brands according to
frozen spec section 10 and spec section 9 rules:
- Recent window: 0-29 days prior to reference date
- Prior window: 30-59 days prior to reference date
- Minimum threshold: >= 3 on-theme posts per window
- Velocity formula: (median_recent_rate - median_prior_rate) / median_prior_rate
- Unavailable handling: If either window has < 3 posts, velocity is None.
  Per spec §9, "unavailable is a feature", never imputed or lowered.
"""

import json
import statistics
from datetime import date
from pathlib import Path
from typing import Optional

from api.contracts import CompetitorEvidence, CompetitorObservation, ThemeVelocity

# Spec section 9's per-window minimum. Named rather than repeated so the
# review-cadence signal below stays locked to the same threshold as the
# social-post signal it stands in for.
MIN_POSTS_PER_WINDOW = 3


def compute_peer_theme_velocity(
    observations: list[CompetitorObservation],
    competitor: str,
    theme: str,
    reference_date: Optional[date] = None,
) -> ThemeVelocity:
    """Compute velocity for one competitor on a focal theme."""
    if reference_date is None:
        reference_date = date(2026, 9, 21)

    on_theme = [
        o for o in observations
        if o.competitor == competitor and o.theme == theme
    ]

    recent_posts = [
        o for o in on_theme
        if 0 <= (reference_date - date.fromisoformat(o.posted_at)).days <= 29
    ]
    prior_posts = [
        o for o in on_theme
        if 30 <= (reference_date - date.fromisoformat(o.posted_at)).days <= 59
    ]

    n_recent = len(recent_posts)
    n_prior = len(prior_posts)

    if n_recent < MIN_POSTS_PER_WINDOW or n_prior < MIN_POSTS_PER_WINDOW:
        if n_recent == 0 and n_prior == 0:
            basis = f"dormant: 0 posts in 0-59 day window (recent={n_recent}, prior={n_prior})"
        else:
            basis = f"insufficient observations: recent={n_recent}, prior={n_prior} (minimum 3 required per window)"
        return ThemeVelocity(
            competitor=competitor,
            theme=theme,
            velocity=None,
            basis=basis,
        )

    recent_rate = statistics.median(p.engagement_rate for p in recent_posts)
    prior_rate = statistics.median(p.engagement_rate for p in prior_posts)

    if prior_rate > 0:
        vel = (recent_rate - prior_rate) / prior_rate
    else:
        vel = 0.0

    basis = f"{n_recent} recent posts vs {n_prior} prior"
    return ThemeVelocity(
        competitor=competitor,
        theme=theme,
        velocity=round(vel, 3),
        basis=basis,
    )


def load_review_cadence(cadence_path: Optional[Path]) -> Optional[dict]:
    """Read a project's peer review-cadence file, if one has been collected.

    Returns None for a missing or malformed file -- absence is the normal
    state (the collector is opt-in), and a malformed file must never be
    guessed at.
    """
    if cadence_path is None or not Path(cadence_path).exists():
        return None
    try:
        data = json.loads(Path(cadence_path).read_text())
    except (json.JSONDecodeError, OSError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("peers"), dict):
        return None
    return data


MAX_CADENCE_AGE_DAYS = 7


def compute_peer_review_cadence_velocity(
    cadence: dict, competitor: str, theme: str,
    reference_date: Optional[date] = None,
) -> Optional[ThemeVelocity]:
    """Velocity derived from how fast a peer is accumulating public reviews.

    This is a DIFFERENT SIGNAL from `compute_peer_theme_velocity` and says so
    in every `basis` it produces. It exists because the spec's social-post
    velocity is unobtainable for a self-service customer (social collection
    is human-paced per AGENTS.md rule 3), which pinned `competitive_support`
    to 0.0 and therefore every verdict to "low".

    Deliberately kept comparable to the spec version: identical 0-29 / 30-59
    windows, identical >= 3-per-window minimum, identical
    (recent - prior) / prior growth shape. Deliberately NOT the same: it
    counts reviews rather than taking a median engagement rate, and it is
    theme-agnostic -- it measures a peer's overall commercial momentum, not
    momentum on the focal theme. Returns None when it cannot be computed, so
    the caller can exclude the peer from the denominator per Spec section 10.
    """
    peer = cadence.get("peers", {}).get(competitor)
    if not isinstance(peer, dict):
        return None

    recent = peer.get("recent_0_29d")
    prior = peer.get("prior_30_59d")
    # bool is an int subclass, so exclude it explicitly or `true` passes as 1.
    if isinstance(recent, bool) or isinstance(prior, bool):
        return None
    if not isinstance(recent, int) or not isinstance(prior, int):
        return None

    platform = peer.get("platform", "unknown platform")

    # The counts were bucketed against the collector's reference date. If
    # that file is old, its "last 30 days" is not this analysis's last 30
    # days, and nothing else would ever notice -- the collector is opt-in
    # and never re-runs itself. Fail to "unavailable", the spec-correct
    # direction, rather than presenting historical windows as current.
    collected_on = cadence.get("reference_date")
    if isinstance(collected_on, str):
        try:
            collected = date.fromisoformat(collected_on)
        except ValueError:
            return None
        age = abs(((reference_date or date.today()) - collected).days)
        if age > MAX_CADENCE_AGE_DAYS:
            return ThemeVelocity(
                competitor=competitor,
                theme=theme,
                velocity=None,
                basis=(
                    f"review cadence file is stale (collected {collected_on}, "
                    f"{age} days before this analysis) -- re-run "
                    "scripts/collect_review_cadence.py"
                ),
            )
    if recent < MIN_POSTS_PER_WINDOW or prior < MIN_POSTS_PER_WINDOW:
        return ThemeVelocity(
            competitor=competitor,
            theme=theme,
            velocity=None,
            basis=(
                f"review cadence via {platform}: recent={recent}, prior={prior} "
                f"(minimum {MIN_POSTS_PER_WINDOW} per window not met) -- not social velocity"
            ),
        )

    vel = (recent - prior) / prior
    return ThemeVelocity(
        competitor=competitor,
        theme=theme,
        velocity=round(vel, 3),
        basis=(
            f"review cadence via {platform}: {recent} reviews in the last 30d vs "
            f"{prior} in the 30 before ({peer.get('reviews_sampled', '?')} sampled). "
            "Commercial momentum, NOT the spec's social-engagement velocity, and "
            "not specific to the focal theme."
        ),
    )


def evaluate_competitor_evidence(
    observations: list[CompetitorObservation],
    peer_names: list[str],
    theme: str,
    reference_date: Optional[date] = None,
    cadence_path: Optional[Path] = None,
) -> CompetitorEvidence:
    """Evaluate velocity across all peers and synthesize competitive support patterns.

    Social-post velocity is authoritative. Review cadence fills ONLY peers
    with no on-theme observations at all -- a peer that posted on-theme but
    stayed under the per-window minimum keeps its real, informative
    "insufficient observations" reading rather than having it replaced by a
    green cadence badge that would hide how little it posted.
    """
    cadence = load_review_cadence(cadence_path)
    velocities: list[ThemeVelocity] = []
    positive_count = 0
    cadence_used = 0
    cadence_positive = 0

    for peer in peer_names:
        tv = compute_peer_theme_velocity(observations, peer, theme, reference_date)
        from_cadence = False
        # Only peers with NO on-theme observations at all may fall back. A
        # peer that posted on-theme but stayed under the per-window minimum
        # has a real, informative measurement ("2 recent, 1 prior"), and
        # replacing that wholesale with a green cadence badge would hide the
        # fact that it has barely posted on the focal theme.
        has_on_theme = any(o.competitor == peer and o.theme == theme for o in observations)
        if tv.velocity is None and cadence is not None and not has_on_theme:
            fallback = compute_peer_review_cadence_velocity(
                cadence, peer, theme, reference_date=reference_date
            )
            if fallback is not None:
                tv = fallback
                from_cadence = True
                if tv.velocity is not None:
                    cadence_used += 1
        velocities.append(tv)
        if tv.velocity is not None and tv.velocity > 0:
            positive_count += 1
            if from_cadence:
                cadence_positive += 1

    # Positives measured on the focal theme, as opposed to positives inferred
    # from theme-agnostic review cadence. Conflating the two is how this
    # reported "N peers show positive acceleration on focal theme" for peers
    # that had zero focal-theme observations -- a claim the data never made.
    on_theme_positive = positive_count - cadence_positive

    patterns = []
    if positive_count == 0 and all(tv.velocity is None for tv in velocities):
        patterns.append("Category dormancy detected: all peers below 3-post minimum in 0-59 day window")
        patterns.append("Competitive support is zero; indicates uncontested messaging space or shifted acquisition channels")
    else:
        if on_theme_positive > 0:
            patterns.append(
                f"{on_theme_positive} of {len(peer_names)} peers show positive acceleration on focal theme"
            )
        if cadence_positive > 0:
            patterns.append(
                f"{cadence_positive} of {len(peer_names)} peers show positive REVIEW CADENCE "
                "(overall commercial momentum). This is not evidence of movement on the "
                "focal theme, which was not measured for these peers"
            )

    if cadence_used:
        # competitive_support is the share of COMPUTABLE peers, so peers that
        # could not be measured drop out of the denominator entirely. With
        # only one measurable peer that share is 1.0, which reads as total
        # competitive support off a single data point -- say so plainly
        # rather than letting the number speak for itself.
        computable = sum(1 for tv in velocities if tv.velocity is not None)
        patterns.append(
            f"{cadence_used} of {computable} computable peer(s) measured by REVIEW CADENCE "
            "(commercial momentum), not the spec's social-engagement velocity -- "
            "theme-agnostic, so it does not evidence movement on the focal theme"
        )
        if computable < len(peer_names):
            patterns.append(
                f"Only {computable} of {len(peer_names)} peers were measurable at all; "
                "the remainder are excluded from the competitive-support denominator "
                "per Spec section 10, so that share rests on a narrow base"
            )

    return CompetitorEvidence(
        peers_total=len(peer_names),
        peers_positive=positive_count,
        theme_velocity=velocities,
        patterns=patterns,
    )
