"""M6 arithmetic: the engagement_rate formula frozen in spec section 10.

Engineer 1's collection and Engineer 2's analysis (velocity, in M7) both
depend on this number agreeing bit-for-bit. Section 6 calls out that an
earlier draft had 0.084 in the contract, 0.087 in provenance, and raw
counts that actually computed to 0.0739 -- this test exists so that never
happens again.
"""

from api.collection import compute_engagement_rate, record_observation


def test_engagement_rate_worked_example():
    # (32400 + 1268 + 940) / 412000 = 0.084 exactly
    rate = compute_engagement_rate(likes=32400, comments=1268, shares=940, audience_size_observed_at_collection=412000)
    assert round(rate, 3) == 0.084


def test_record_observation_computes_matching_engagement_rate():
    obs = record_observation(
        competitor="competitor_a",
        platform="instagram",
        post_id="12345",
        theme="satiety",
        format="short_video",
        posted_at="2026-08-30",
        audience_size_observed_at_collection=412000,
        likes=32400,
        comments=1268,
        shares=940,
        collected_at="2026-09-22",
        source_url="https://www.instagram.com/p/<shortcode>/",
        collection_confidence=0.95,
    )
    assert round(obs.engagement_rate, 3) == 0.084
