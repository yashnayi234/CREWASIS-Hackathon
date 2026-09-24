"""Tests for the Stage 4 LLM-assisted / category-adaptive driver extraction
path in intelligence/drivers.py: load_extracted_drivers, save_extracted_drivers,
and get_causal_drivers (the preference-ordered entry point).

These lock in 4 bugs a code-reviewer subagent found and that were since fixed:
  1. an unguarded float() conversion on a non-numeric weight raising instead
     of returning None,
  2. evidence_count/weight silently accepting JSON booleans (bool is an int
     subclass in Python),
  3. unbounded weight values (999, -5) passing validation,
  4. weight silently defaulting to 0.5 when absent instead of being required.

Also locks in the cross-category guarantee: Hostage Tape (no drivers.json)
must keep going through the keyword-matching fallback untouched, while
Magic Spoon (has a genuinely-extracted drivers.json) must load its own
cereal-category drivers instead.
"""

import json
from pathlib import Path

import pytest

from api.intake import load_evidence
from intelligence.drivers import (
    NEGATIVE_DRIVER_TYPES,
    VALID_DRIVER_TYPES,
    extract_causal_drivers,
    get_causal_drivers,
    load_extracted_drivers,
    save_extracted_drivers,
)

ROOT = Path(__file__).resolve().parent.parent

VALID_DRIVER = {
    "name": "Nostalgic Taste & Texture Parity",
    "type": "demand_driver",
    "description": "Reviews report taste near-identical to nostalgic sugary cereal.",
    "evidence_count": 1,
    "weight": 0.85,
}


def _driver(**overrides):
    d = dict(VALID_DRIVER)
    d.update(overrides)
    return d


# ---------------------------------------------------------------------------
# load_extracted_drivers -- None-on-bad-input cases
# ---------------------------------------------------------------------------

def test_load_returns_none_when_file_missing(tmp_path):
    assert load_extracted_drivers(tmp_path / "does_not_exist.json") is None


def test_load_returns_none_for_none_path():
    assert load_extracted_drivers(None) is None


def test_load_returns_none_for_malformed_json(tmp_path):
    p = tmp_path / "drivers.json"
    p.write_text("{not valid json,,,")
    assert load_extracted_drivers(p) is None


def test_load_returns_none_for_empty_list(tmp_path):
    p = tmp_path / "drivers.json"
    p.write_text(json.dumps([]))
    assert load_extracted_drivers(p) is None


@pytest.mark.parametrize("missing_field", ["name", "type", "description", "evidence_count", "weight"])
def test_load_returns_none_when_required_field_missing(tmp_path, missing_field):
    d = _driver()
    del d[missing_field]
    p = tmp_path / "drivers.json"
    p.write_text(json.dumps([d]))
    assert load_extracted_drivers(p) is None


def test_load_returns_none_for_invalid_type_value(tmp_path):
    p = tmp_path / "drivers.json"
    p.write_text(json.dumps([_driver(type="not_a_real_type")]))
    assert load_extracted_drivers(p) is None


def test_load_returns_none_for_evidence_count_as_json_boolean(tmp_path):
    """bool is a subclass of int in Python -- isinstance(True, int) is True --
    so evidence_count=True must be explicitly rejected, not silently coerced
    to 1."""
    p = tmp_path / "drivers.json"
    p.write_text(json.dumps([_driver(evidence_count=True)]))
    assert load_extracted_drivers(p) is None


def test_load_returns_none_for_weight_as_json_boolean(tmp_path):
    p = tmp_path / "drivers.json"
    p.write_text(json.dumps([_driver(weight=True)]))
    assert load_extracted_drivers(p) is None


def test_load_returns_none_for_non_numeric_weight_string(tmp_path):
    """Regression test for the unguarded float() conversion bug: a
    non-numeric weight must degrade to None, not raise ValueError out of
    load_extracted_drivers and crash the live pipeline."""
    p = tmp_path / "drivers.json"
    p.write_text(json.dumps([_driver(weight="not-a-number")]))
    assert load_extracted_drivers(p) is None


@pytest.mark.parametrize("bad_weight", [999, -5])
def test_load_returns_none_for_weight_outside_bounds(tmp_path, bad_weight):
    p = tmp_path / "drivers.json"
    p.write_text(json.dumps([_driver(weight=bad_weight)]))
    assert load_extracted_drivers(p) is None


def test_load_returns_none_for_evidence_count_less_than_one(tmp_path):
    p = tmp_path / "drivers.json"
    p.write_text(json.dumps([_driver(evidence_count=0)]))
    assert load_extracted_drivers(p) is None


def test_load_returns_none_for_unhashable_type_instead_of_crashing(tmp_path):
    # `d["type"] not in VALID_DRIVER_TYPES` hashes `d["type"]` since
    # VALID_DRIVER_TYPES is a set -- a list there used to raise TypeError
    # instead of returning None like every other malformed-shape case (a
    # code-reviewer pass found the same bug shape in scripts/extract_drivers.py
    # and traced it back here, since a hand-edited or LLM-produced
    # drivers.json could plausibly contain a JSON array for "type").
    p = tmp_path / "drivers.json"
    p.write_text(json.dumps([_driver(type=["demand_driver"])]))
    assert load_extracted_drivers(p) is None


# ---------------------------------------------------------------------------
# load_extracted_drivers -- well-formed input
# ---------------------------------------------------------------------------

def test_load_returns_validated_shape_for_well_formed_input(tmp_path):
    p = tmp_path / "drivers.json"
    p.write_text(json.dumps([_driver()]))
    result = load_extracted_drivers(p)
    assert result == [
        {
            "name": "Nostalgic Taste & Texture Parity",
            "type": "demand_driver",
            "weight": 0.85,
            "description": "Reviews report taste near-identical to nostalgic sugary cereal.",
            "evidence_count": 1,
        }
    ]


def test_load_weight_is_coerced_to_float(tmp_path):
    """An integer weight (0 or 1) is legal JSON input and must still come
    back as a float, per the validated dict's contract."""
    p = tmp_path / "drivers.json"
    p.write_text(json.dumps([_driver(weight=1)]))
    result = load_extracted_drivers(p)
    assert result[0]["weight"] == 1.0
    assert isinstance(result[0]["weight"], float)


# ---------------------------------------------------------------------------
# save_extracted_drivers
# ---------------------------------------------------------------------------

def test_save_then_load_round_trips_valid_drivers(tmp_path):
    drivers = [
        _driver(),
        _driver(name="Second Driver", type="barrier_driver", evidence_count=2, weight=0.4),
    ]
    p = tmp_path / "sub" / "drivers.json"
    save_extracted_drivers(drivers, p)
    assert p.exists()

    loaded = load_extracted_drivers(p)
    assert loaded == [
        {
            "name": d["name"],
            "type": d["type"],
            "weight": float(d["weight"]),
            "description": d["description"],
            "evidence_count": d["evidence_count"],
        }
        for d in drivers
    ]


def test_save_raises_value_error_for_invalid_drivers_and_leaves_no_tmp_file(tmp_path):
    p = tmp_path / "drivers.json"
    bad_drivers = [_driver(weight=999)]

    with pytest.raises(ValueError):
        save_extracted_drivers(bad_drivers, p)

    assert not p.exists()
    assert list(tmp_path.glob("*.tmp")) == []


# ---------------------------------------------------------------------------
# The balanced driver taxonomy.
#
# `category_headwind` was added because the vocabulary was structurally
# lopsided: two of the three available types were positive, so a macro trend
# working AGAINST the brand had nowhere to go except being mislabelled a
# brand-level barrier or dropped entirely. A vocabulary that cannot express a
# category-level negative will under-report them -- and the under-reporting
# looks like good news, which is the dangerous direction.
# ---------------------------------------------------------------------------

def test_valid_driver_types_still_contains_the_three_original_values():
    # REGRESSION LOCK, not a tautology: committed drivers.json files across
    # projects use these exact strings, and `load_extracted_drivers` rejects
    # (returns None for) any type not in this set. Renaming one -- including
    # "fixing" the `category_tailward` misspelling -- silently invalidates
    # every committed extraction and drops those projects to zero drivers.
    assert {"demand_driver", "barrier_driver", "category_tailward"} <= VALID_DRIVER_TYPES


def test_valid_driver_types_is_exactly_the_four_expected_values():
    assert VALID_DRIVER_TYPES == {
        "demand_driver",
        "barrier_driver",
        "category_tailward",
        "category_headwind",
    }


def test_negative_driver_types_is_exactly_the_two_negative_types():
    # Both brand-level and macro-level negatives. If this set ever loses
    # `category_headwind`, every "what could go wrong" consumer of it goes
    # blind to an entire class of risk while still reporting a verdict.
    assert NEGATIVE_DRIVER_TYPES == {"barrier_driver", "category_headwind"}
    assert NEGATIVE_DRIVER_TYPES <= VALID_DRIVER_TYPES


def test_load_accepts_category_headwind_driver(tmp_path):
    p = tmp_path / "drivers.json"
    p.write_text(json.dumps([_driver(
        name="Cereal Category Volume Decline",
        type="category_headwind",
        description="Ready-to-eat cereal category volumes are in multi-year decline.",
    )]))

    loaded = load_extracted_drivers(p)

    assert loaded is not None, "category_headwind must be an accepted driver type"
    assert loaded[0]["type"] == "category_headwind"


def test_category_headwind_round_trips_through_save_and_load(tmp_path):
    # save_extracted_drivers validates through load_extracted_drivers before
    # writing, so a type the loader rejects cannot be saved at all -- an
    # extraction pass that correctly identified a headwind would raise
    # ValueError and lose the whole batch.
    drivers = [
        _driver(name="Nostalgia Demand", type="demand_driver", weight=0.85, evidence_count=1),
        _driver(
            name="Cereal Category Volume Decline",
            type="category_headwind",
            description="Ready-to-eat cereal category volumes are in multi-year decline.",
            weight=0.72,
            evidence_count=2,
        ),
    ]
    p = tmp_path / "drivers.json"

    save_extracted_drivers(drivers, p)
    loaded = load_extracted_drivers(p)

    assert [d["type"] for d in loaded] == ["demand_driver", "category_headwind"]
    assert loaded[1]["name"] == "Cereal Category Volume Decline"
    assert loaded[1]["weight"] == 0.72
    assert loaded[1]["evidence_count"] == 2


# ---------------------------------------------------------------------------
# get_causal_drivers -- preference order
# ---------------------------------------------------------------------------

def test_get_causal_drivers_prefers_valid_extracted_file_over_keyword_matching(tmp_path):
    ev = load_evidence(ROOT / "data" / "evidence.json")

    extracted = [_driver(name="Extracted-Only Driver Name")]
    p = tmp_path / "drivers.json"
    save_extracted_drivers(extracted, p)

    result = get_causal_drivers(ev, drivers_path=p)
    assert [d["name"] for d in result] == ["Extracted-Only Driver Name"]
    # Confirm it did NOT fall through to keyword matching, whose names would
    # include this one for this evidence set.
    keyword_names = [d["name"] for d in extract_causal_drivers(ev)]
    assert "Physiological Morning Relief" in keyword_names
    assert "Physiological Morning Relief" not in [d["name"] for d in result]


def test_get_causal_drivers_falls_back_when_drivers_path_is_none():
    ev = load_evidence(ROOT / "data" / "evidence.json")
    result = get_causal_drivers(ev, drivers_path=None)
    assert result == extract_causal_drivers(ev)


def test_get_causal_drivers_falls_back_when_drivers_path_missing(tmp_path):
    ev = load_evidence(ROOT / "data" / "evidence.json")
    result = get_causal_drivers(ev, drivers_path=tmp_path / "no_such_file.json")
    assert result == extract_causal_drivers(ev)


def test_get_causal_drivers_returns_nothing_when_the_drivers_file_is_malformed(tmp_path):
    """A present-but-rejected drivers.json must yield NO drivers.

    This test previously asserted the opposite -- that it fell back to
    `extract_causal_drivers` -- which was a confirmed AGENTS.md rule 2
    fabrication: that fallback is hardcoded Hostage Tape mouth-tape
    analysis, so one malformed field rendered "DTC Pricing Resistance
    ($1.00/strip vs generic kinesiology tape)" onto whatever brand owned the
    broken file, weighted from that brand's own real evidence so it looked
    sourced. Returning nothing is the honest outcome; the dashboard already
    renders that as "No driver records loaded".
    """
    ev = load_evidence(ROOT / "data" / "evidence.json")
    p = tmp_path / "drivers.json"
    p.write_text("not valid json")

    result = get_causal_drivers(ev, drivers_path=p)

    assert result == []
    # Specifically: none of the hardcoded mouth-tape drivers leaked in.
    fallback_names = {d["name"] for d in extract_causal_drivers(ev)}
    assert not fallback_names & {d["name"] for d in result}


def test_get_causal_drivers_still_falls_back_when_there_is_no_drivers_file(tmp_path):
    """"No file" is a different state from "file present but rejected", and
    only the former may use the keyword path -- that is how Hostage Tape,
    which has no drivers.json, keeps working."""
    ev = load_evidence(ROOT / "data" / "evidence.json")
    missing = tmp_path / "does_not_exist.json"

    assert get_causal_drivers(ev, drivers_path=missing) == extract_causal_drivers(ev)
    assert get_causal_drivers(ev, drivers_path=None) == extract_causal_drivers(ev)


# ---------------------------------------------------------------------------
# Regression test: Hostage Tape unaffected, Magic Spoon genuinely adaptive
# ---------------------------------------------------------------------------

def test_hostage_tape_unaffected_and_magic_spoon_gets_its_own_drivers():
    """The load-bearing guarantee for this whole feature: Hostage Tape has no
    drivers.json of its own (its data/ dir holds no such file), so it must
    keep going through the untouched keyword-matching fallback and produce
    exactly its 4 known mouth-tape driver names. Magic Spoon has a real
    extraction pass on disk and must load genuinely its OWN cereal-category
    drivers instead -- never a mix, and never the mouth-tape names bleeding
    into an unrelated category.

    Magic Spoon's drivers.json is (as of 2026-09-22) produced by a live LLM
    call (scripts/extract_drivers.py), which is legitimately non-deterministic
    -- re-running extraction can change exact names/wording between runs even
    against the same evidence. This test therefore checks invariants that
    must hold regardless of which extraction run produced the file, not one
    run's specific string output (a prior version of this test asserted an
    exact hardcoded name set from one particular hand-written pass, which
    would spuriously fail on every legitimate re-extraction)."""
    hostage_ev = load_evidence(ROOT / "data" / "evidence.json")
    hostage_drivers_path = ROOT / "data" / "drivers.json"  # deliberately does not exist
    assert not hostage_drivers_path.exists()

    hostage_result = get_causal_drivers(hostage_ev, drivers_path=hostage_drivers_path)
    hostage_names = {d["name"] for d in hostage_result}
    assert hostage_names == {
        "Physiological Morning Relief",
        "Adhesive Friction & Skin Sensitivity",
        "DTC Pricing Resistance ($1/strip)",
        "Sleepmaxing & Biohacking Macro Tailwinds",
    }

    magic_spoon_drivers_path = ROOT / "projects" / "magic-spoon" / "data" / "drivers.json"
    assert magic_spoon_drivers_path.exists()

    # drivers_path takes precedence regardless of the evidence passed in --
    # use Hostage Tape's evidence to prove the extracted file, not the
    # evidence content, is what determines the result.
    magic_spoon_result = get_causal_drivers(hostage_ev, drivers_path=magic_spoon_drivers_path)
    assert magic_spoon_result  # extraction actually produced something, not an empty/fallback list
    magic_spoon_names = {d["name"] for d in magic_spoon_result}

    # Never the mouth-tape names bleeding into an unrelated category.
    assert hostage_names.isdisjoint(magic_spoon_names)

    # Never mouth-tape VOCABULARY either -- a stronger check than exact-name
    # disjointness, since it would catch e.g. a generic "Physiological Relief"
    # rename that technically isn't in hostage_names but is still clearly
    # copy-pasted from the wrong category.
    mouth_tape_terms = {"mouth", "tape", "cpap", "snoring", "nasal"}
    for name in magic_spoon_names:
        assert not any(term in name.lower() for term in mouth_tape_terms), (
            f"Magic Spoon driver name {name!r} contains mouth-tape vocabulary -- category bleed"
        )

    # Every driver's own internal shape guarantee still holds (this is
    # already enforced by load_extracted_drivers on the way in, but assert it
    # here too since it's the property this test exists to protect).
    for d in magic_spoon_result:
        assert d["type"] in {"demand_driver", "barrier_driver", "category_tailward"}
        assert d["evidence_count"] >= 1
        assert 0.0 <= d["weight"] <= 1.0
