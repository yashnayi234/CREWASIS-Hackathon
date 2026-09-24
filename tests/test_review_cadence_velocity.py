"""Tests for the review-cadence peer-velocity signal in intelligence/velocity.py
(`load_review_cadence`, `compute_peer_review_cadence_velocity`, and the
`cadence_path` integration inside `evaluate_competitor_evidence`).

WHY THIS FILE EXISTS
--------------------
`competitive_support` was 0.0 for every project, and Spec section 11's
verdict rule fails any analysis with a component below 35, so every verdict
was pinned to "low". Review cadence is the substitute momentum signal that
makes that number move for the first time. Because it is the first thing in
this repo that can raise the headline verdict, the tests here are weighted
towards the two ways it could do so dishonestly:

  1. **Laundering.** Review cadence is NOT the spec's social-engagement
     velocity -- it is theme-agnostic and counts reviews rather than taking
     a median engagement rate. Every `basis` string it produces must say so,
     on BOTH the computable and the non-computable branch.
     `_assert_review_cadence_disclaimer` is applied to every basis this file
     ever sees; that is the single most important assertion here.
  2. **Overwriting a real measurement.** Social velocity stays authoritative
     wherever it is computable. Collecting cadence must never replace,
     weaken, or "rescue" a peer whose real social measurement exists --
     including one that is negative. See
     `test_social_velocity_wins_even_when_cadence_would_rescue_a_declining_peer`.

Everything here is pure computation over in-memory dicts plus JSON files
written to `tmp_path`; nothing touches the network, and nothing writes
outside `tmp_path`.
"""

import json
import re
from datetime import date

from api.contracts import CompetitorObservation, RawEngagement
from api.intake import load_evidence, load_recommendation
from intelligence.simulation import calculate_simulation_inputs
from intelligence.velocity import (
    compute_peer_review_cadence_velocity,
    evaluate_competitor_evidence,
    load_review_cadence,
)

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

REF = date(2026, 9, 21)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _assert_review_cadence_disclaimer(basis: str) -> None:
    """Anti-laundering guard: a cadence-derived basis must name itself as
    review cadence AND explicitly deny being social velocity. Applied to both
    branches of `compute_peer_review_cadence_velocity`, because a basis that
    merely reads like the social one ("3 recent posts vs 2 prior") would let
    a theme-agnostic commercial-momentum number be presented as spec-grade
    on-theme social velocity."""
    low = basis.lower()
    assert "review cadence" in low, f"basis does not name the signal: {basis!r}"
    assert re.search(r"not[^.]*social", low), f"basis does not deny being social velocity: {basis!r}"


def _cadence(peers: dict, **extra) -> dict:
    """A cadence payload shaped like scripts/collect_review_cadence.py's output."""
    doc = {
        "project": "acme-widgets",
        "reference_date": REF.isoformat(),
        "window": {"recent_days": [0, 29], "prior_days": [30, 59], "min_per_window": 3},
        "signal": "review cadence (commercial momentum), NOT the spec's social-engagement velocity",
        "peers": peers,
    }
    doc.update(extra)
    return doc


def _peer(recent, prior, platform="stamped.io", sampled=None):
    entry = {
        "competitor": "peer",
        "platform": platform,
        "domain": "peer.com",
        "recent_0_29d": recent,
        "prior_30_59d": prior,
    }
    if sampled is not None:
        entry["reviews_sampled"] = sampled
    return entry


def _post(competitor: str, theme: str, days_ago: int, rate: float) -> CompetitorObservation:
    posted = date.fromordinal(REF.toordinal() - days_ago).isoformat()
    return CompetitorObservation(
        competitor=competitor,
        platform="tiktok",
        post_id=f"{competitor}-{days_ago}-{rate}",
        theme=theme,
        format="short_video",
        posted_at=posted,
        audience_size_observed_at_collection=1000,
        raw_engagement=RawEngagement(likes=0, comments=0, shares=0),
        engagement_rate=rate,
        collected_at=REF.isoformat(),
        source_type="public_post",
        source_url="https://example.invalid/post",
        collection_confidence=0.9,
    )


def _social_window(competitor: str, theme: str, recent_rate: float, prior_rate: float):
    """Three posts in each window at a fixed rate -- clears the >= 3 minimum,
    so `compute_peer_theme_velocity` yields (recent-prior)/prior exactly."""
    return (
        [_post(competitor, theme, d, recent_rate) for d in (5, 10, 15)]
        + [_post(competitor, theme, d, prior_rate) for d in (35, 40, 45)]
    )


def _write_cadence(tmp_path, peers: dict, name="peer_review_cadence.json"):
    path = tmp_path / name
    path.write_text(json.dumps(_cadence(peers)))
    return path


# ---------------------------------------------------------------------------
# 1. compute_peer_review_cadence_velocity -- the computable branch
# ---------------------------------------------------------------------------

def test_cadence_velocity_uses_growth_formula_on_real_measured_counts():
    # trayvax's live stamped.io numbers, the measurement this signal was
    # built from: (65 - 42) / 42 = 0.547619... -> 0.548 at 3dp. A mean/ratio
    # mix-up (65/42 = 1.548) or a 2dp round (0.55) both fail here.
    cadence = _cadence({"trayvax": _peer(65, 42, sampled=131)})

    tv = compute_peer_review_cadence_velocity(cadence, "trayvax", "durability")

    assert tv is not None
    assert tv.velocity == 0.548
    assert tv.competitor == "trayvax"
    assert tv.theme == "durability"
    _assert_review_cadence_disclaimer(tv.basis)
    # The basis carries its own inputs, so the number is auditable from the
    # sentence alone rather than only from the file it came from.
    assert "65" in tv.basis and "42" in tv.basis
    assert "131" in tv.basis  # reviews_sampled
    assert "stamped.io" in tv.basis


def test_cadence_velocity_can_be_negative_and_still_discloses_itself():
    cadence = _cadence({"peer_a": _peer(4, 8, platform="judge.me")})

    tv = compute_peer_review_cadence_velocity(cadence, "peer_a", "durability")

    assert tv.velocity == -0.5
    _assert_review_cadence_disclaimer(tv.basis)


def test_cadence_velocity_exactly_at_the_three_per_window_minimum_is_computable():
    # The >= 3 boundary is inclusive on both sides (kept identical to the
    # spec's social-post minimum so the two signals stay comparable).
    cadence = _cadence({"peer_a": _peer(3, 3)})

    tv = compute_peer_review_cadence_velocity(cadence, "peer_a", "durability")

    assert tv.velocity == 0.0
    _assert_review_cadence_disclaimer(tv.basis)


def test_cadence_velocity_basis_never_reads_as_social_velocity():
    # Explicit anti-laundering assertion on the exact wording, separate from
    # the regex helper: the words that would let a reader mistake this for
    # Spec section 10's on-theme social velocity must be negated, and the
    # theme-agnostic caveat must be present on the computable branch.
    cadence = _cadence({"peer_a": _peer(65, 42, sampled=131)})

    basis = compute_peer_review_cadence_velocity(cadence, "peer_a", "durability").basis

    assert "NOT the spec's social-engagement velocity" in basis
    assert "not specific to the focal theme" in basis
    assert "commercial momentum" in basis.lower()


# ---------------------------------------------------------------------------
# 2. compute_peer_review_cadence_velocity -- the not-computable branch.
#    Still a ThemeVelocity (the peer exists, it just cannot be measured),
#    with velocity=None per spec section 9's "unavailable is a feature".
# ---------------------------------------------------------------------------

def test_cadence_velocity_recent_below_minimum_is_unavailable_not_imputed():
    cadence = _cadence({"peer_a": _peer(2, 40)})

    tv = compute_peer_review_cadence_velocity(cadence, "peer_a", "durability")

    assert tv is not None  # a ThemeVelocity, NOT None -- the peer is present
    assert tv.velocity is None
    assert "recent=2" in tv.basis and "prior=40" in tv.basis
    _assert_review_cadence_disclaimer(tv.basis)


def test_cadence_velocity_prior_below_minimum_is_unavailable_not_imputed():
    cadence = _cadence({"peer_a": _peer(40, 2)})

    tv = compute_peer_review_cadence_velocity(cadence, "peer_a", "durability")

    assert tv.velocity is None
    assert "recent=40" in tv.basis and "prior=2" in tv.basis
    _assert_review_cadence_disclaimer(tv.basis)


def test_cadence_velocity_both_windows_below_minimum_is_unavailable():
    cadence = _cadence({"peer_a": _peer(0, 0)})

    tv = compute_peer_review_cadence_velocity(cadence, "peer_a", "durability")

    assert tv.velocity is None
    assert "recent=0" in tv.basis and "prior=0" in tv.basis
    _assert_review_cadence_disclaimer(tv.basis)


def test_cadence_velocity_zero_prior_cannot_divide_by_zero():
    # (recent - prior) / prior would raise ZeroDivisionError at prior == 0.
    # The >= 3-per-window minimum is what makes that unreachable; this pins
    # the guard so a future relaxation of the minimum cannot silently
    # reintroduce the crash (or, worse, an infinite growth rate).
    cadence = _cadence({"peer_a": _peer(10, 0)})

    tv = compute_peer_review_cadence_velocity(cadence, "peer_a", "durability")

    assert tv.velocity is None
    assert "prior=0" in tv.basis
    _assert_review_cadence_disclaimer(tv.basis)


# ---------------------------------------------------------------------------
# 3. compute_peer_review_cadence_velocity -- absent / malformed input.
#    `None` (not a ThemeVelocity) is the contract here: it tells
#    evaluate_competitor_evidence to keep whatever it already had.
# ---------------------------------------------------------------------------

def test_cadence_velocity_returns_none_for_competitor_absent_from_cadence():
    # The distinction matters: a ThemeVelocity with velocity=None would
    # REPLACE the peer's existing social basis (e.g. "dormant: 0 posts...")
    # with a cadence sentence about a peer that was never measured. None
    # makes the caller fall through cleanly instead.
    cadence = _cadence({"peer_a": _peer(65, 42)})

    assert compute_peer_review_cadence_velocity(cadence, "peer_b", "durability") is None


def test_cadence_velocity_returns_none_when_peers_key_is_missing_entirely():
    assert compute_peer_review_cadence_velocity({"project": "x"}, "peer_a", "durability") is None


def test_cadence_velocity_returns_none_for_non_dict_peer_entry():
    for bad in ("not a dict", 42, ["recent", "prior"], None):
        cadence = _cadence({"peer_a": bad})
        assert compute_peer_review_cadence_velocity(cadence, "peer_a", "durability") is None, bad


def test_cadence_velocity_returns_none_when_counts_are_missing_or_wrong_type():
    bad_entries = [
        {"platform": "stamped.io"},                                    # both counts missing
        {"recent_0_29d": 10},                                          # prior missing
        {"prior_30_59d": 10},                                          # recent missing
        {"recent_0_29d": "65", "prior_30_59d": "42"},                  # strings from a hand-edited file
        {"recent_0_29d": 65.0, "prior_30_59d": 42.0},                  # floats
        {"recent_0_29d": 65, "prior_30_59d": None},                    # explicit null
    ]
    for entry in bad_entries:
        cadence = _cadence({"peer_a": entry})
        assert compute_peer_review_cadence_velocity(cadence, "peer_a", "durability") is None, entry


def test_cadence_velocity_bool_counts_never_produce_a_number():
    # KNOWN GAP, documented rather than asserted-as-correct: `bool` is a
    # subclass of `int` in Python, so `isinstance(True, int)` is True and the
    # type guard in compute_peer_review_cadence_velocity does not reject a
    # boolean count. What this test pins is the property that actually
    # matters -- a boolean can never yield a fabricated velocity, because
    # True == 1 and False == 0 are both below the 3-per-window minimum. This
    # assertion holds whether or not the type guard is later tightened to
    # reject bools outright.
    for recent, prior in [(True, True), (True, 40), (40, True), (False, False)]:
        cadence = _cadence({"peer_a": {"recent_0_29d": recent, "prior_30_59d": prior}})
        tv = compute_peer_review_cadence_velocity(cadence, "peer_a", "durability")
        assert tv is None or tv.velocity is None, (recent, prior)
        if tv is not None:
            _assert_review_cadence_disclaimer(tv.basis)


# ---------------------------------------------------------------------------
# 4. load_review_cadence -- absence is normal, malformation is never guessed
# ---------------------------------------------------------------------------

def test_load_review_cadence_none_path():
    assert load_review_cadence(None) is None


def test_load_review_cadence_missing_file(tmp_path):
    assert load_review_cadence(tmp_path / "never_collected.json") is None


def test_load_review_cadence_malformed_json_returns_none_without_raising(tmp_path):
    path = tmp_path / "cadence.json"
    path.write_text("{ this is not json at all ")

    assert load_review_cadence(path) is None


def test_load_review_cadence_json_that_is_not_a_dict(tmp_path):
    for payload in ("[1, 2, 3]", '"a string"', "42", "null"):
        path = tmp_path / "cadence.json"
        path.write_text(payload)
        assert load_review_cadence(path) is None, payload


def test_load_review_cadence_peers_not_a_dict(tmp_path):
    for peers in ("[]", '"none"', "null", "3"):
        path = tmp_path / "cadence.json"
        path.write_text('{"project": "x", "peers": %s}' % peers)
        assert load_review_cadence(path) is None, peers


def test_load_review_cadence_peers_key_absent(tmp_path):
    path = tmp_path / "cadence.json"
    path.write_text('{"project": "x", "reference_date": "2026-09-21"}')

    assert load_review_cadence(path) is None


def test_load_review_cadence_unreadable_path_returns_none(tmp_path):
    # A directory exists() but cannot be read as text -- OSError, not a
    # crash. (An interrupted collector run leaving a directory where the
    # file should be is the realistic version of this.)
    directory = tmp_path / "peer_review_cadence.json"
    directory.mkdir()

    assert load_review_cadence(directory) is None


def test_load_review_cadence_well_formed_returns_parsed_dict(tmp_path):
    path = _write_cadence(tmp_path, {"peer_a": _peer(65, 42, sampled=131)})

    data = load_review_cadence(path)

    assert isinstance(data, dict)
    assert data["peers"]["peer_a"]["recent_0_29d"] == 65
    assert data["peers"]["peer_a"]["prior_30_59d"] == 42
    assert "NOT the spec's social-engagement velocity" in data["signal"]


def test_load_review_cadence_accepts_a_string_path(tmp_path):
    path = _write_cadence(tmp_path, {"peer_a": _peer(65, 42)})

    assert load_review_cadence(str(path)) is not None


# ---------------------------------------------------------------------------
# 5. evaluate_competitor_evidence -- social velocity stays authoritative.
#    THE load-bearing safety property of this whole feature.
# ---------------------------------------------------------------------------

def test_social_velocity_wins_even_when_cadence_would_rescue_a_declining_peer(tmp_path):
    # peer_a's real social measurement is NEGATIVE (-0.5): rates halved
    # between the prior and recent window. Its review cadence is strongly
    # POSITIVE (+0.548). If cadence were allowed to overwrite a computable
    # social velocity, this peer would flip from declining to accelerating
    # and competitive_support would rise off a signal that never measured
    # the focal theme. It must not.
    obs = _social_window("peer_a", "durability", recent_rate=0.05, prior_rate=0.10)
    cadence_path = _write_cadence(tmp_path, {"peer_a": _peer(65, 42, sampled=131)})

    ev = evaluate_competitor_evidence(obs, ["peer_a"], "durability", REF, cadence_path=cadence_path)

    (tv,) = ev.theme_velocity
    assert tv.velocity == -0.5                     # the SOCIAL number, not 0.548
    assert "3 recent posts vs 3 prior" == tv.basis  # the SOCIAL basis
    assert "review cadence" not in tv.basis.lower()
    assert ev.peers_positive == 0
    # No cadence was used, so no cadence disclosure is emitted either.
    assert not any("REVIEW CADENCE" in p for p in ev.patterns)


def test_positive_social_velocity_is_not_weakened_by_a_flat_cadence(tmp_path):
    # The mirror case: a real, positive social measurement must survive a
    # cadence entry that would have dragged it down.
    obs = _social_window("peer_a", "durability", recent_rate=0.10, prior_rate=0.05)
    cadence_path = _write_cadence(tmp_path, {"peer_a": _peer(3, 30)})  # cadence = -0.9

    ev = evaluate_competitor_evidence(obs, ["peer_a"], "durability", REF, cadence_path=cadence_path)

    (tv,) = ev.theme_velocity
    assert tv.velocity == 1.0
    assert "review cadence" not in tv.basis.lower()
    assert ev.peers_positive == 1


def test_peer_with_on_theme_posts_below_the_minimum_is_not_filled_by_cadence(tmp_path):
    # peer_a DID post on the focal theme, just not enough of it (2 recent, 1
    # prior). "It has barely posted on this theme" is a real, informative
    # measurement; replacing it with a green cadence number would hide the
    # very thing the analysis is about. Only peers with NO on-theme
    # observations at all are eligible for the fallback.
    obs = [_post("peer_a", "durability", d, 0.08) for d in (5, 10, 35)]
    cadence_path = _write_cadence(tmp_path, {"peer_a": _peer(65, 42, sampled=131)})

    ev = evaluate_competitor_evidence(obs, ["peer_a"], "durability", REF, cadence_path=cadence_path)

    (tv,) = ev.theme_velocity
    assert tv.velocity is None
    assert "insufficient observations: recent=2, prior=1" in tv.basis
    assert "review cadence" not in tv.basis.lower()
    assert ev.peers_positive == 0
    assert not any("REVIEW CADENCE" in p for p in ev.patterns)


def test_peer_with_only_off_theme_posts_is_still_eligible_for_cadence(tmp_path):
    # The gate is on-theme observations specifically. A peer that posts
    # constantly about something else has told us nothing about the focal
    # theme, so cadence may still stand in for it.
    obs = [_post("peer_a", "a_different_theme", d, 0.08) for d in (5, 10, 15, 35, 40, 45)]
    cadence_path = _write_cadence(tmp_path, {"peer_a": _peer(65, 42, sampled=131)})

    ev = evaluate_competitor_evidence(obs, ["peer_a"], "durability", REF, cadence_path=cadence_path)

    (tv,) = ev.theme_velocity
    assert tv.velocity == 0.548
    _assert_review_cadence_disclaimer(tv.basis)


def test_on_theme_and_cadence_positives_are_counted_and_reported_separately(tmp_path):
    # Conflating the two is how this once reported "N peers show positive
    # acceleration on focal theme" for peers with zero focal-theme
    # observations -- a claim the data never made. The two sentences must
    # stay distinct, and the focal-theme one must count only peer_a.
    obs = _social_window("peer_a", "durability", recent_rate=0.10, prior_rate=0.05)
    cadence_path = _write_cadence(tmp_path, {"peer_b": _peer(65, 42, sampled=131)})

    ev = evaluate_competitor_evidence(obs, ["peer_a", "peer_b"], "durability", REF, cadence_path=cadence_path)

    assert ev.peers_positive == 2
    assert any("1 of 2 peers show positive acceleration on focal theme" in p for p in ev.patterns), ev.patterns
    assert any(
        "1 of 2 peers show positive REVIEW CADENCE" in p
        and "not evidence of movement on the focal theme" in p
        for p in ev.patterns
    ), ev.patterns
    # The focal-theme sentence must NOT have absorbed the cadence peer.
    assert not any("2 of 2 peers show positive acceleration on focal theme" in p for p in ev.patterns)


def test_no_focal_theme_sentence_when_every_positive_came_from_cadence(tmp_path):
    cadence_path = _write_cadence(tmp_path, {"peer_a": _peer(65, 42, sampled=131)})

    ev = evaluate_competitor_evidence([], ["peer_a", "peer_b"], "durability", REF, cadence_path=cadence_path)

    assert ev.peers_positive == 1
    # Nothing was measured on the focal theme, so nothing may be claimed
    # about it.
    assert not any("positive acceleration on focal theme" in p for p in ev.patterns), ev.patterns
    assert any("1 of 2 peers show positive REVIEW CADENCE" in p for p in ev.patterns)


def test_cadence_fills_only_the_peers_social_velocity_cannot_reach(tmp_path):
    obs = _social_window("peer_a", "durability", recent_rate=0.10, prior_rate=0.05)
    # peer_b has no observations at all -> social velocity None -> cadence fills it.
    cadence_path = _write_cadence(tmp_path, {
        "peer_a": _peer(3, 30),                       # would be -0.9 if (wrongly) used
        "peer_b": _peer(65, 42, sampled=131),         # +0.548
    })

    ev = evaluate_competitor_evidence(obs, ["peer_a", "peer_b"], "durability", REF, cadence_path=cadence_path)

    by_peer = {tv.competitor: tv for tv in ev.theme_velocity}
    assert by_peer["peer_a"].velocity == 1.0
    assert "review cadence" not in by_peer["peer_a"].basis.lower()
    assert by_peer["peer_b"].velocity == 0.548
    _assert_review_cadence_disclaimer(by_peer["peer_b"].basis)
    assert ev.peers_positive == 2
    # Exactly ONE peer was measured by cadence, and the disclosure says so.
    assert any("1 of 2 computable peer(s) measured by REVIEW CADENCE" in p for p in ev.patterns)


# ---------------------------------------------------------------------------
# 6. evaluate_competitor_evidence -- regression lock on the pre-cadence path
# ---------------------------------------------------------------------------

def test_cadence_path_none_reproduces_pre_cadence_behaviour_exactly():
    obs = _social_window("peer_a", "durability", recent_rate=0.10, prior_rate=0.05)
    peers = ["peer_a", "dormant_peer"]

    without_kwarg = evaluate_competitor_evidence(obs, peers, "durability", REF)
    with_none = evaluate_competitor_evidence(obs, peers, "durability", REF, cadence_path=None)

    assert with_none == without_kwarg
    assert with_none.theme_velocity[1].velocity is None
    assert "dormant" in with_none.theme_velocity[1].basis
    assert not any("REVIEW CADENCE" in p for p in with_none.patterns)


def test_nonexistent_cadence_file_reproduces_pre_cadence_behaviour_exactly(tmp_path):
    obs = _social_window("peer_a", "durability", recent_rate=0.10, prior_rate=0.05)
    peers = ["peer_a", "dormant_peer"]

    baseline = evaluate_competitor_evidence(obs, peers, "durability", REF)
    missing = evaluate_competitor_evidence(
        obs, peers, "durability", REF, cadence_path=tmp_path / "never_collected.json"
    )

    assert missing == baseline


def test_malformed_cadence_file_reproduces_pre_cadence_behaviour_exactly(tmp_path):
    obs = _social_window("peer_a", "durability", recent_rate=0.10, prior_rate=0.05)
    peers = ["peer_a", "dormant_peer"]
    bad = tmp_path / "cadence.json"
    bad.write_text("{{{ not json")

    baseline = evaluate_competitor_evidence(obs, peers, "durability", REF)
    result = evaluate_competitor_evidence(obs, peers, "durability", REF, cadence_path=bad)

    assert result == baseline


def test_all_peers_dormant_with_no_usable_cadence_still_reports_dormancy(tmp_path):
    # Cadence present but every peer below the minimum: the analysis must
    # stay at "category dormancy", NOT quietly acquire competitive support.
    cadence_path = _write_cadence(tmp_path, {"peer_a": _peer(1, 1), "peer_b": _peer(0, 2)})

    ev = evaluate_competitor_evidence([], ["peer_a", "peer_b"], "durability", REF, cadence_path=cadence_path)

    assert ev.peers_positive == 0
    assert all(tv.velocity is None for tv in ev.theme_velocity)
    assert any("dormancy detected" in p.lower() for p in ev.patterns)
    # No cadence number was usable, so no cadence-usage disclosure is claimed.
    assert not any("REVIEW CADENCE" in p for p in ev.patterns)
    # ...but the per-peer basis is still honest about where it looked.
    for tv in ev.theme_velocity:
        _assert_review_cadence_disclaimer(tv.basis)


# ---------------------------------------------------------------------------
# 7. Disclosure strings -- the user-facing honesty mechanism
# ---------------------------------------------------------------------------

def _one_of_three_measurable(tmp_path):
    """3 peers, none with social posts, only ONE with a computable cadence."""
    cadence_path = _write_cadence(tmp_path, {
        "peer_a": _peer(65, 42, sampled=131),   # computable, positive
        "peer_b": _peer(2, 1),                  # below minimum
        # peer_c absent from the cadence file entirely
    })
    return evaluate_competitor_evidence(
        [], ["peer_a", "peer_b", "peer_c"], "durability", REF, cadence_path=cadence_path
    )


def test_cadence_usage_and_narrow_base_are_both_disclosed(tmp_path):
    ev = _one_of_three_measurable(tmp_path)

    assert any(
        "1 of 1 computable peer(s) measured by REVIEW CADENCE" in p
        and "not the spec's social-engagement velocity" in p
        and "theme-agnostic" in p
        for p in ev.patterns
    ), ev.patterns
    assert any(
        "Only 1 of 3 peers were measurable at all" in p and "narrow base" in p
        for p in ev.patterns
    ), ev.patterns


def test_narrow_base_warning_is_absent_when_every_peer_was_measurable(tmp_path):
    # The warning must be conditional, not boilerplate -- otherwise it stops
    # carrying information.
    cadence_path = _write_cadence(tmp_path, {
        "peer_a": _peer(65, 42),
        "peer_b": _peer(10, 5),
    })

    ev = evaluate_competitor_evidence([], ["peer_a", "peer_b"], "durability", REF, cadence_path=cadence_path)

    assert any("2 of 2 computable peer(s) measured by REVIEW CADENCE" in p for p in ev.patterns)
    assert not any("narrow base" in p for p in ev.patterns)


# ---------------------------------------------------------------------------
# 8. Downstream arithmetic: Spec section 10 excludes null-velocity peers from
#    the competitive_support denominator, so a single measurable positive
#    peer produces 1.0. That is the rule as specified -- tested, not changed.
# ---------------------------------------------------------------------------

def test_competitive_support_is_one_off_a_single_measurable_peer_and_says_so(tmp_path):
    ev = _one_of_three_measurable(tmp_path)

    rec = load_recommendation(ROOT / "fixtures" / "mock_input.json")
    evidence = load_evidence(ROOT / "data" / "evidence.json")
    inputs = calculate_simulation_inputs(rec, evidence, ev)

    # 1 positive / 1 computable = 1.0. peer_b and peer_c have velocity None
    # and drop out of the denominator per Spec section 10 -- they are NOT
    # counted as zeros, which would have given 0.33.
    assert ev.peers_total == 3
    assert ev.peers_positive == 1
    assert inputs.competitive_support == 1.0
    # A 1.0 off one data point is only defensible if the narrow base is
    # stated alongside it, so the number and the caveat are asserted together.
    assert any("Only 1 of 3 peers were measurable at all" in p for p in ev.patterns)


def test_competitive_support_stays_zero_when_cadence_yields_nothing(tmp_path):
    # Regression lock on the pre-cadence status quo: an uncollected or
    # unusable cadence must not move the number at all.
    cadence_path = _write_cadence(tmp_path, {"peer_a": _peer(1, 1)})
    ev = evaluate_competitor_evidence([], ["peer_a", "peer_b"], "durability", REF, cadence_path=cadence_path)

    rec = load_recommendation(ROOT / "fixtures" / "mock_input.json")
    evidence = load_evidence(ROOT / "data" / "evidence.json")

    assert calculate_simulation_inputs(rec, evidence, ev).competitive_support == 0.0
