"""Tests for intelligence/recommendations.py::score_action -- per-candidate
scoring against ONLY the evidence a candidate action cites.

WHY THIS FILE EXISTS AT ALL
---------------------------
Before this module, every candidate action a project produced was scored by
`run_decision_intelligence` over the project's WHOLE corpus, and nothing
anywhere read the action text. Ten candidates therefore received ten
identical verdicts and ten identical expected lifts, and the "ranking" shown
to the customer was presentation order wearing a number. `score_action`
narrows `evidence_list` and `drivers` to the candidate's own citations so
that the ranking means something.

That makes DISCRIMINATION the property under test, not shape. A regression
that quietly reverted to whole-corpus scoring would still return a
well-formed dict with a plausible verdict for every candidate -- it would
just return the SAME one for all of them. So the load-bearing assertions
here are the inequalities (`a != b`, `a > b`), not the presence of keys.

The frozen Spec section 10/11 formulas are deliberately NOT re-implemented
here: `calculate_simulation_inputs` / `run_monte_carlo_simulation` /
`synthesize_confidence` are called unchanged, so the numbers asserted below
are the spec's own arithmetic applied to the CITED subset, worked by hand in
the comments.

Nothing in this file touches the network, the `claude` CLI, SQLite, or any
path under `data/` -- `score_action` is a pure function over in-memory
contract objects.
"""

import pytest

import intelligence.recommendations as recommendations_module
from api.contracts import (
    CompetitorEvidence,
    Evidence,
    Recommendation,
    Signal,
    SimulationInputs,
    ThemeVelocity,
)
from intelligence.recommendations import _cited_drivers, score_action


# ---------------------------------------------------------------------------
# Fake-data helpers
# ---------------------------------------------------------------------------

def _evidence(evidence_id: str, relevance: float, content: str = "a plain consumer comment") -> Evidence:
    """Content is deliberately bland: `evaluate_durability` keys off the words
    'exploding' / '5-year' / 'structural' and off review-ish source names, so
    neutral text keeps D fixed at 0.45 across fixtures and lets the tests
    isolate the one term that is supposed to move (evidence_strength)."""
    return Evidence(
        evidence_id=evidence_id,
        source="reddit",
        type="consumer_discussion",
        content=content,
        observed_at="2026-08-14",
        relevance=relevance,
    )


def _recommendation(action: str = "the project's original hand-written action") -> Recommendation:
    return Recommendation(
        recommendation_id="rec-001",
        action=action,
        category="everyday carry / wallets (DTC)",
        brand="Acme Wallets",
        hazra_score=0.80,
        signal=Signal(topic="minimalist_wallets", trend_stage="accelerating"),
    )


def _no_peer_evidence() -> CompetitorEvidence:
    """No computable peers -> competitive_support C = 0.0 for every candidate,
    so C cannot be what makes two candidates differ."""
    return CompetitorEvidence(peers_total=0, peers_positive=0, theme_velocity=[])


def _split_peer_evidence() -> CompetitorEvidence:
    """Two computable peers, one positive -> C = 0.5. Used to prove the same
    market-level object reaches the scored inputs for every candidate."""
    return CompetitorEvidence(
        peers_total=2,
        peers_positive=1,
        theme_velocity=[
            ThemeVelocity(competitor="trayvax", theme="minimalist_wallets", velocity=0.40, basis="8 posts"),
            ThemeVelocity(competitor="dango", theme="minimalist_wallets", velocity=-0.20, basis="6 posts"),
        ],
    )


def _driver(name, dtype="demand_driver", weight=0.7, evidence_ids=("e1",)):
    d = {"name": name, "type": dtype, "weight": weight, "description": f"{name} description"}
    if evidence_ids is not None:
        d["evidence_ids"] = list(evidence_ids)
    return d


# ---------------------------------------------------------------------------
# 1. DISCRIMINATION -- the entire reason this module exists.
#
#    A regression to whole-corpus scoring returns identical numbers for both
#    candidates. The `!=` assertions are what catch that; the `>` assertions
#    pin the direction.
# ---------------------------------------------------------------------------

def test_action_citing_four_records_outscores_action_citing_one():
    evidence_list = [
        _evidence("e1", 0.91),
        _evidence("e2", 0.88),
        _evidence("e3", 0.86),
        _evidence("e4", 0.90),
        # Corpus noise neither action cites. Under whole-corpus scoring these
        # would be credited to both candidates.
        _evidence("e5", 0.20),
        _evidence("e6", 0.15),
    ]
    rec = _recommendation()
    comp = _no_peer_evidence()

    well_cited = score_action(
        recommendation=rec,
        action="Lead with the lifetime-warranty claim on the product page",
        cited_evidence_ids=["e1", "e2", "e3", "e4"],
        evidence_list=evidence_list,
        drivers=[],
        competitor_evidence=comp,
    )
    thinly_cited = score_action(
        recommendation=rec,
        action="Add a second colourway",
        cited_evidence_ids=["e1"],
        evidence_list=evidence_list,
        drivers=[],
        competitor_evidence=comp,
    )

    assert well_cited["scorable"] is True
    assert thinly_cited["scorable"] is True

    # Only the cited records were scored -- not the whole 6-record corpus.
    assert well_cited["evidence_scored"] == ["e1", "e2", "e3", "e4"]
    assert thinly_cited["evidence_scored"] == ["e1"]

    strong_E = well_cited["inputs"].evidence_strength
    weak_E = thinly_cited["inputs"].evidence_strength
    # Spec section 10 over the CITED subset:
    #   4 records: 100 * ((0.91+0.88+0.86+0.90)/4) * min(1, 4/10)
    #            = 100 * 0.8875 * 0.4 = 35.5
    #   1 record : 100 * 0.91 * min(1, 1/10) = 9.1
    assert strong_E == 35.5
    assert weak_E == 9.1

    # THE regression guard: whole-corpus scoring makes these equal.
    assert strong_E != weak_E
    assert strong_E > weak_E

    strong_lift = well_cited["simulation"].expected
    weak_lift = thinly_cited["simulation"].expected
    assert strong_lift != weak_lift
    # Materially, not marginally, higher. dS = 0.35 * (0.355 - 0.091) = 0.0924
    # -> d(mu) = L * 2 * dS = 0.2 * 2 * 0.0924 = 0.037.
    assert strong_lift > weak_lift + 0.02

    # And the confidence breakdown moves with it, since Spec section 11's
    # evidence_strength component is the same narrowed number.
    assert well_cited["confidence"].evidence_strength > thinly_cited["confidence"].evidence_strength


def test_whole_corpus_evidence_strength_is_not_what_either_candidate_gets():
    """Belt-and-braces on the same regression, stated positively.

    If `score_action` ignored citations, BOTH candidates would land on the
    corpus-wide evidence_strength. Computing that value here and asserting
    neither candidate equals it fails loudly on a revert, even if someone
    also 'fixed' the two candidates to differ by some other means.
    """
    evidence_list = [_evidence(f"e{i}", 0.80) for i in range(1, 11)]  # n = 10
    # Whole corpus: 100 * 0.80 * min(1, 10/10) = 80.0
    rec = _recommendation()
    comp = _no_peer_evidence()

    a = score_action(rec, "action A", ["e1", "e2"], evidence_list, [], comp)
    b = score_action(rec, "action B", ["e1", "e2", "e3", "e4", "e5"], evidence_list, [], comp)

    assert a["inputs"].evidence_strength == 16.0   # 100 * 0.80 * 2/10
    assert b["inputs"].evidence_strength == 40.0   # 100 * 0.80 * 5/10
    assert 80.0 not in (a["inputs"].evidence_strength, b["inputs"].evidence_strength)


# ---------------------------------------------------------------------------
# 2. evidence_strength is the frozen Spec section 10 formula over the CITED
#    subset. Non-round relevance values so the arithmetic is really checked.
# ---------------------------------------------------------------------------

def test_evidence_strength_matches_spec_formula_over_cited_subset():
    evidence_list = [
        _evidence("e1", 0.91),
        _evidence("e2", 0.78),
        _evidence("e3", 0.64),
        _evidence("e4", 0.53),
        _evidence("e5", 0.99),  # high-relevance record deliberately NOT cited
    ]
    result = score_action(
        recommendation=_recommendation(),
        action="a specific, testable action",
        cited_evidence_ids=["e1", "e2", "e3", "e4"],
        evidence_list=evidence_list,
        drivers=[],
        competitor_evidence=_no_peer_evidence(),
    )

    # mean(0.91, 0.78, 0.64, 0.53) = 2.86 / 4 = 0.715
    # 100 * 0.715 * min(1, 4/10) = 100 * 0.715 * 0.4 = 28.6
    assert result["inputs"].evidence_strength == 28.6
    # e5 (0.99) would have pulled the mean up to 0.77 and n to 5 (38.5) if the
    # uncited record had leaked in.
    assert result["inputs"].evidence_strength != 38.5


def test_evidence_strength_min_term_caps_at_ten_cited_records():
    """min(1, n/10) saturates: 12 cited records score the same as 10."""
    evidence_list = [_evidence(f"e{i}", 0.60) for i in range(1, 13)]
    rec, comp = _recommendation(), _no_peer_evidence()

    ten = score_action(rec, "a", [f"e{i}" for i in range(1, 11)], evidence_list, [], comp)
    twelve = score_action(rec, "a", [f"e{i}" for i in range(1, 13)], evidence_list, [], comp)

    assert ten["inputs"].evidence_strength == 60.0
    assert twelve["inputs"].evidence_strength == 60.0


# ---------------------------------------------------------------------------
# 3. Unresolvable / empty citations: report it, NEVER fall back to the corpus.
# ---------------------------------------------------------------------------

def test_unresolvable_citations_are_unscorable_not_silently_corpus_scored():
    evidence_list = [_evidence("e1", 0.95), _evidence("e2", 0.95), _evidence("e3", 0.95)]

    result = score_action(
        recommendation=_recommendation(),
        action="an action whose citations point at records that no longer exist",
        cited_evidence_ids=["ev-deleted-001", "ev-hallucinated-002"],
        evidence_list=evidence_list,
        drivers=[_driver("Some Driver", evidence_ids=["e1"])],
        competitor_evidence=_no_peer_evidence(),
    )

    assert result["scorable"] is False
    assert "reason" in result and result["reason"]
    assert "cannot be scored against evidence" in result["reason"]

    # The failure mode this guards: silently widening the window so an
    # ungrounded action comes back looking as well-evidenced as a grounded
    # one. There must be NO simulation/confidence/inputs at all.
    for leaked in ("simulation", "confidence", "inputs", "evidence_scored"):
        assert leaked not in result, f"unscorable result leaked {leaked!r} -- corpus fallback?"

    # Drivers are not attributed to an action that could not be scored.
    assert result["supporting_drivers"] == []
    assert result["opposing_drivers"] == []


def test_empty_citation_list_is_unscorable():
    evidence_list = [_evidence("e1", 0.95), _evidence("e2", 0.95)]

    result = score_action(
        recommendation=_recommendation(),
        action="an action that cites nothing at all",
        cited_evidence_ids=[],
        evidence_list=evidence_list,
        drivers=[],
        competitor_evidence=_no_peer_evidence(),
    )

    assert result["scorable"] is False
    assert "simulation" not in result


def test_partially_resolvable_citations_score_on_the_surviving_subset_only():
    """One real id among several dead ones is scorable -- on the one real id."""
    evidence_list = [_evidence("e1", 0.70), _evidence("e2", 0.70), _evidence("e3", 0.70)]

    result = score_action(
        recommendation=_recommendation(),
        action="half-grounded action",
        cited_evidence_ids=["e1", "ev-gone-1", "ev-gone-2"],
        evidence_list=evidence_list,
        drivers=[],
        competitor_evidence=_no_peer_evidence(),
    )

    assert result["scorable"] is True
    assert result["evidence_scored"] == ["e1"]
    # 100 * 0.70 * min(1, 1/10) = 7.0 -- NOT 3 records' worth (21.0).
    assert result["inputs"].evidence_strength == 7.0


def test_empty_evidence_list_is_unscorable_rather_than_zero_scored():
    result = score_action(
        recommendation=_recommendation(),
        action="an action on a project with no evidence collected yet",
        cited_evidence_ids=["e1"],
        evidence_list=[],
        drivers=[],
        competitor_evidence=_no_peer_evidence(),
    )
    assert result["scorable"] is False


# ---------------------------------------------------------------------------
# 4. _cited_drivers -- driver narrowing, including the no-`evidence_ids`
#    keyword-fallback path that must be EXCLUDED, not assumed relevant.
# ---------------------------------------------------------------------------

def test_cited_drivers_keeps_only_overlapping_drivers():
    drivers = [
        _driver("Overlaps", evidence_ids=["e1", "e9"]),
        _driver("Disjoint", evidence_ids=["e7", "e8"]),
    ]
    matched = _cited_drivers(drivers, {"e1", "e2"})
    assert [d["name"] for d in matched] == ["Overlaps"]


def test_cited_drivers_excludes_driver_with_no_evidence_ids_key():
    """The keyword-matching fallback (`extract_causal_drivers`) emits drivers
    with no `evidence_ids` at all. Those are untraceable to any specific
    action, so attributing them to one would be exactly the unsupported link
    this codebase keeps removing. Excluded, not assumed relevant."""
    fallback_driver = _driver("Keyword Fallback Driver", evidence_ids=None)
    assert "evidence_ids" not in fallback_driver

    assert _cited_drivers([fallback_driver], {"e1", "e2", "e3"}) == []


@pytest.mark.parametrize("bad_ids", [None, "e1", 42, {"e1": True}])
def test_cited_drivers_excludes_driver_with_non_list_evidence_ids(bad_ids):
    driver = {"name": "Malformed", "type": "demand_driver", "weight": 0.5, "evidence_ids": bad_ids}
    assert _cited_drivers([driver], {"e1"}) == []


def test_cited_drivers_tolerates_none_and_empty_driver_list():
    assert _cited_drivers(None, {"e1"}) == []
    assert _cited_drivers([], {"e1"}) == []


def test_only_cited_drivers_reach_the_scored_inputs():
    """audience_relevance is the mean weight of demand_drivers. A disjoint
    demand_driver must not move it."""
    evidence_list = [_evidence("e1", 0.60), _evidence("e2", 0.60), _evidence("e9", 0.60)]
    drivers = [
        _driver("Cited Demand", dtype="demand_driver", weight=0.90, evidence_ids=["e1"]),
        _driver("Uncited Demand", dtype="demand_driver", weight=0.10, evidence_ids=["e9"]),
    ]

    result = score_action(
        recommendation=_recommendation(),
        action="an action citing only e1",
        cited_evidence_ids=["e1"],
        evidence_list=evidence_list,
        drivers=drivers,
        competitor_evidence=_no_peer_evidence(),
    )

    # Mean of the CITED demand drivers only = 0.90.
    # Both drivers would give (0.90 + 0.10) / 2 = 0.50.
    assert result["inputs"].audience_relevance == 0.90
    assert result["inputs"].audience_relevance != 0.50
    assert [d["name"] for d in result["supporting_drivers"]] == ["Cited Demand"]


def test_no_cited_drivers_falls_back_to_neutral_audience_relevance_not_the_corpus():
    """With no overlapping drivers, `calculate_simulation_inputs` uses its
    documented neutral 0.65 -- it must not reach past the narrowing for the
    project's real (high-weight) drivers."""
    evidence_list = [_evidence("e1", 0.60), _evidence("e9", 0.60)]
    drivers = [_driver("Uncited Demand", dtype="demand_driver", weight=0.95, evidence_ids=["e9"])]

    result = score_action(
        recommendation=_recommendation(),
        action="an action citing only e1",
        cited_evidence_ids=["e1"],
        evidence_list=evidence_list,
        drivers=drivers,
        competitor_evidence=_no_peer_evidence(),
    )

    assert result["inputs"].audience_relevance == 0.65
    assert result["supporting_drivers"] == []


# ---------------------------------------------------------------------------
# 5. supporting vs opposing split on NEGATIVE_DRIVER_TYPES, including the
#    newly-added `category_headwind`.
# ---------------------------------------------------------------------------

def test_supporting_and_opposing_drivers_split_on_negative_types():
    evidence_list = [_evidence("e1", 0.70), _evidence("e2", 0.70)]
    drivers = [
        _driver("Premium Materials Demand", dtype="demand_driver", weight=0.80, evidence_ids=["e1"]),
        _driver("Minimalist Macro Trend", dtype="category_tailward", weight=0.72, evidence_ids=["e1"]),
        _driver("Bulkiness Complaints", dtype="barrier_driver", weight=0.55, evidence_ids=["e2"]),
        _driver("Category Price Deflation", dtype="category_headwind", weight=0.61, evidence_ids=["e2"]),
    ]

    result = score_action(
        recommendation=_recommendation(),
        action="an action citing both e1 and e2",
        cited_evidence_ids=["e1", "e2"],
        evidence_list=evidence_list,
        drivers=drivers,
        competitor_evidence=_no_peer_evidence(),
    )

    assert {d["name"] for d in result["supporting_drivers"]} == {
        "Premium Materials Demand",
        "Minimalist Macro Trend",
    }
    # Both negative types must land on the opposing side. `category_headwind`
    # is the newly-added one: if the split only knew about `barrier_driver`,
    # a category-level reason the action could fail would be shown to the
    # customer as a reason it will WORK.
    assert {d["name"] for d in result["opposing_drivers"]} == {
        "Bulkiness Complaints",
        "Category Price Deflation",
    }


def test_category_headwind_alone_produces_an_opposing_driver_and_no_supporting_ones():
    evidence_list = [_evidence("e1", 0.70)]
    drivers = [_driver("Category Price Deflation", dtype="category_headwind", weight=0.61, evidence_ids=["e1"])]

    result = score_action(
        recommendation=_recommendation(),
        action="an action the category is working against",
        cited_evidence_ids=["e1"],
        evidence_list=evidence_list,
        drivers=drivers,
        competitor_evidence=_no_peer_evidence(),
    )

    assert result["supporting_drivers"] == []
    assert result["opposing_drivers"] == [
        {"name": "Category Price Deflation", "type": "category_headwind", "weight": 0.61}
    ]


def test_driver_entries_are_projected_to_name_type_weight_only():
    evidence_list = [_evidence("e1", 0.70)]
    drivers = [_driver("Premium Materials Demand", weight=0.80, evidence_ids=["e1"])]

    result = score_action(
        recommendation=_recommendation(),
        action="a",
        cited_evidence_ids=["e1"],
        evidence_list=evidence_list,
        drivers=drivers,
        competitor_evidence=_no_peer_evidence(),
    )

    assert result["supporting_drivers"] == [
        {"name": "Premium Materials Demand", "type": "demand_driver", "weight": 0.80}
    ]


# ---------------------------------------------------------------------------
# 6. competitor_evidence is passed through UNNARROWED -- peer velocity is a
#    property of the market, not of the action.
# ---------------------------------------------------------------------------

def test_competitor_evidence_is_identical_across_candidates_citing_different_evidence():
    """Behavioural half: C is derived from competitor_evidence alone, so two
    candidates citing disjoint evidence must still land on the same C."""
    evidence_list = [_evidence("e1", 0.90), _evidence("e2", 0.40)]
    comp = _split_peer_evidence()
    rec = _recommendation()

    a = score_action(rec, "action A", ["e1"], evidence_list, [], comp)
    b = score_action(rec, "action B", ["e2"], evidence_list, [], comp)

    # 1 of 2 computable peers positive -> 0.5, for both.
    assert a["inputs"].competitive_support == 0.5
    assert b["inputs"].competitive_support == 0.5
    # ...while the per-action term genuinely differs, proving C's equality is
    # pass-through and not an artefact of the two candidates being identical.
    assert a["inputs"].evidence_strength != b["inputs"].evidence_strength


def test_the_same_competitor_evidence_object_reaches_calculate_simulation_inputs(monkeypatch):
    """Identity half: spy on the frozen entry point and assert the EXACT
    object was handed through, not a filtered copy. A future 'narrow the
    peers to the ones this action mentions' change fails here."""
    evidence_list = [_evidence("e1", 0.90), _evidence("e2", 0.40)]
    comp = _split_peer_evidence()
    rec = _recommendation()

    real_calculate = recommendations_module.calculate_simulation_inputs
    seen = []

    def spy(**kwargs):
        seen.append(kwargs)
        return real_calculate(**kwargs)

    monkeypatch.setattr(recommendations_module, "calculate_simulation_inputs", spy)

    score_action(rec, "action A", ["e1"], evidence_list, [], comp)
    score_action(rec, "action B", ["e2"], evidence_list, [], comp)

    assert len(seen) == 2
    for call in seen:
        assert call["competitor_evidence"] is comp
    # Meanwhile evidence_list WAS narrowed, differently, for each call.
    assert [e.evidence_id for e in seen[0]["evidence_list"]] == ["e1"]
    assert [e.evidence_id for e in seen[1]["evidence_list"]] == ["e2"]


def test_action_text_is_what_varies_on_the_scored_recommendation(monkeypatch):
    """The candidate's action replaces the project's; everything else on the
    Recommendation (brand/category/hazra_score/signal) carries through."""
    evidence_list = [_evidence("e1", 0.90)]
    rec = _recommendation(action="the original hand-written hypothesis")
    seen = []

    real_calculate = recommendations_module.calculate_simulation_inputs

    def spy(**kwargs):
        seen.append(kwargs["recommendation"])
        return real_calculate(**kwargs)

    monkeypatch.setattr(recommendations_module, "calculate_simulation_inputs", spy)

    score_action(rec, "the generated candidate action", ["e1"], evidence_list, [], _no_peer_evidence())

    scoped = seen[0]
    assert scoped.action == "the generated candidate action"
    assert scoped.brand == rec.brand
    assert scoped.category == rec.category
    assert scoped.hazra_score == rec.hazra_score
    assert scoped.signal == rec.signal
    # The caller's own Recommendation must not have been mutated -- the same
    # object is reused for every candidate in the endpoint's loop.
    assert rec.action == "the original hand-written hypothesis"


# ---------------------------------------------------------------------------
# 7. Determinism -- seed is fixed at 42, so the same inputs give the same
#    numbers on every call and every run.
# ---------------------------------------------------------------------------

def test_scoring_is_deterministic_across_repeated_calls():
    evidence_list = [_evidence("e1", 0.91), _evidence("e2", 0.78), _evidence("e3", 0.64)]
    drivers = [_driver("Premium Materials Demand", weight=0.80, evidence_ids=["e1"])]
    rec, comp = _recommendation(), _split_peer_evidence()

    first = score_action(rec, "an action", ["e1", "e2"], evidence_list, drivers, comp)
    second = score_action(rec, "an action", ["e1", "e2"], evidence_list, drivers, comp)

    assert first["simulation"] == second["simulation"]
    assert first["confidence"] == second["confidence"]
    assert first["inputs"] == second["inputs"]
    assert first["supporting_drivers"] == second["supporting_drivers"]
    assert first["opposing_drivers"] == second["opposing_drivers"]


def test_default_seed_is_42_and_a_different_seed_changes_the_draw():
    """Pins the default rather than just 'it's stable' -- a silent change of
    the default seed would move every published number in the product."""
    evidence_list = [_evidence(f"e{i}", 0.80) for i in range(1, 6)]
    rec, comp = _recommendation(), _no_peer_evidence()

    default = score_action(rec, "a", ["e1", "e2", "e3"], evidence_list, [], comp)
    explicit_42 = score_action(rec, "a", ["e1", "e2", "e3"], evidence_list, [], comp, seed=42)
    other_seed = score_action(rec, "a", ["e1", "e2", "e3"], evidence_list, [], comp, seed=7)

    assert default["simulation"] == explicit_42["simulation"]
    # The simulation really is stochastic (so the equality above is a
    # statement about seeding, not about the function being constant).
    assert other_seed["simulation"].range_80 != default["simulation"].range_80
    # ...but the deterministic inputs are seed-independent.
    assert other_seed["inputs"] == default["inputs"]


# ---------------------------------------------------------------------------
# 8. Honesty flags on a narrowed score: `evidence_missing` and
#    `imputed_inputs`.
#
#    Both exist because action-scoped scoring makes two previously-rare
#    situations routine, and both are the kind of thing that silently
#    inflates a customer's read of a number:
#      * a citation that no longer resolves leaves `evidence_count` from
#        generation time looking traceable beside a score that excluded it;
#      * `calculate_simulation_inputs` substitutes a neutral
#        audience_relevance of 0.65 when there is no demand_driver in scope,
#        which can flip the SIGN of the headline lift.
#    A number resting on either must be labelled as such.
# ---------------------------------------------------------------------------

def test_evidence_missing_lists_the_citations_that_no_longer_resolve():
    evidence_list = [_evidence("e1", 0.80), _evidence("e2", 0.80)]

    result = score_action(
        recommendation=_recommendation(),
        action="an action with several stale citations",
        # Five missing ids, interleaved and out of order. `evidence_missing`
        # is a set difference, and Python randomises string hashing per
        # process -- so an implementation that skipped the sort would emit a
        # different order on every run, and asserting the exact sorted list
        # over five ids is what makes that visible rather than a two-element
        # case that would coincidentally match.
        cited_evidence_ids=["zz-gone", "e1", "ev-deleted-9", "aa-gone", "e2", "ev-deleted-1", "mm-gone"],
        evidence_list=evidence_list,
        drivers=[],
        competitor_evidence=_no_peer_evidence(),
    )

    assert result["scorable"] is True
    assert result["evidence_scored"] == ["e1", "e2"]
    assert result["evidence_missing"] == [
        "aa-gone", "ev-deleted-1", "ev-deleted-9", "mm-gone", "zz-gone",
    ]


def test_evidence_missing_is_empty_when_every_citation_resolves():
    evidence_list = [_evidence("e1", 0.80), _evidence("e2", 0.80)]
    result = score_action(
        _recommendation(), "a", ["e1", "e2"], evidence_list, [], _no_peer_evidence()
    )
    assert result["evidence_missing"] == []


def test_imputed_inputs_flags_audience_relevance_when_no_demand_driver_is_in_scope():
    """With no demand_driver among the cited drivers, audience_relevance is
    the neutral 0.65 default -- not something this evidence produced."""
    evidence_list = [_evidence("e1", 0.80)]
    drivers = [_driver("Bulkiness Complaints", dtype="barrier_driver", weight=0.55, evidence_ids=["e1"])]

    result = score_action(
        _recommendation(), "a", ["e1"], evidence_list, drivers, _no_peer_evidence()
    )

    assert result["inputs"].audience_relevance == 0.65
    assert result["imputed_inputs"] == ["audience_relevance"]


def test_imputed_inputs_is_empty_when_a_cited_demand_driver_supplies_the_value():
    evidence_list = [_evidence("e1", 0.80)]
    drivers = [_driver("Premium Materials Demand", dtype="demand_driver", weight=0.82, evidence_ids=["e1"])]

    result = score_action(
        _recommendation(), "a", ["e1"], evidence_list, drivers, _no_peer_evidence()
    )

    assert result["inputs"].audience_relevance == 0.82
    assert result["imputed_inputs"] == []


def test_an_uncited_demand_driver_does_not_clear_the_imputed_flag():
    """The flag must track what was actually IN SCOPE, not what the project
    happens to own -- otherwise the one case it exists to label is the case
    it misses."""
    evidence_list = [_evidence("e1", 0.80), _evidence("e9", 0.80)]
    drivers = [_driver("Uncited Demand", dtype="demand_driver", weight=0.82, evidence_ids=["e9"])]

    result = score_action(
        _recommendation(), "a", ["e1"], evidence_list, drivers, _no_peer_evidence()
    )

    assert result["imputed_inputs"] == ["audience_relevance"]


# ---------------------------------------------------------------------------
# 9. Return shape / typing, so the endpoint's `.model_dump()` calls hold.
# ---------------------------------------------------------------------------

def test_scorable_result_returns_contract_objects_not_dicts():
    evidence_list = [_evidence("e1", 0.90), _evidence("e2", 0.70)]
    result = score_action(
        _recommendation(), "a", ["e1", "e2"], evidence_list, [], _no_peer_evidence()
    )

    assert isinstance(result["inputs"], SimulationInputs)
    assert result["confidence"].verdict in {"low", "moderate", "moderate_high", "high"}
    assert isinstance(result["simulation"].range_80, tuple)
    assert result["simulation"].range_80[0] <= result["simulation"].expected <= result["simulation"].range_80[1]
