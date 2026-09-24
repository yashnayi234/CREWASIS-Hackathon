"""Tests for scripts/extraction_stability.py -- the inter-rater reliability
pass over LLM driver extraction.

WHY THIS MATTERS. Driver extraction is a single non-deterministic LLM call
with no seed, and its output feeds numbers a customer reads. This repo
watched `barrier_driver` counts drift 2 -> 2 -> 1 -> 1 -> 0 across runs and
attributed it to a data change; `summarise()` is the function that would have
shown how much of that was ordinary run-to-run variance instead. A wrong
stability number here is worse than no number: it would license exactly the
confident misattribution the module exists to prevent.

`summarise()` is a pure function over already-collected runs, so every test
below is pure. `run_once` is exercised once with `extract_drivers_live`
monkeypatched. NOTHING in this file shells out to the `claude` CLI, makes a
network call, or reads a real project's files -- the module's own network
path is never entered.
"""

import statistics

import pytest

import scripts.extraction_stability as es


def _driver(type_="demand_driver", evidence_ids=("ev-real-001",), **overrides):
    """One extracted driver, in the shape `summarise` reads. `evidence_ids`
    may be None to model a driver whose citations key is explicitly null."""
    ids = None if evidence_ids is None else list(evidence_ids)
    d = {
        "name": "Some Driver",
        "type": type_,
        "description": "some description",
        "evidence_count": len(ids or []),
        "weight": 0.8,
        "evidence_ids": ids,
    }
    d.update(overrides)
    return d


# ---------------------------------------------------------------------------
# 1. summarise -- stability is a fraction of RUNS, not a count of occurrences
# ---------------------------------------------------------------------------

def test_summarise_type_stability_counts_runs_not_occurrences():
    # Run 1 contains THREE barrier_drivers. If the tally counted occurrences
    # it would report barrier_driver at 3/4 = 0.75 -- "appeared in most runs"
    # -- when the truth is it appeared in exactly one run out of four. That
    # inversion turns the single least reliable finding into the most
    # reliable-looking one, which is the precise failure this module exists
    # to catch.
    runs = [
        [
            _driver("demand_driver", ["ev-real-001", "ev-real-002"]),
            _driver("barrier_driver", ["ev-real-001"]),
            _driver("barrier_driver", ["ev-real-003"]),
            _driver("barrier_driver", ["ev-real-001"]),
        ],
        [_driver("demand_driver", ["ev-real-002"])],
        [
            _driver("demand_driver", ["ev-real-001"]),
            _driver("category_headwind", ["ev-real-004"]),
        ],
        [],
    ]

    s = es.summarise(runs)

    assert s["runs"] == 4
    assert s["type_stability"] == {
        "demand_driver": 0.75,     # runs 1, 2, 3
        "barrier_driver": 0.25,    # run 1 only, despite three occurrences
        "category_headwind": 0.25,  # run 3 only
    }


def test_summarise_citation_stability_counts_runs_not_occurrences():
    # ev-real-001 is cited by two different drivers within run 1. One run
    # agreeing with itself is not corroboration; it must count once.
    runs = [
        [
            _driver("demand_driver", ["ev-real-001", "ev-real-002"]),
            _driver("barrier_driver", ["ev-real-001"]),
            _driver("barrier_driver", ["ev-real-003"]),
        ],
        [_driver("demand_driver", ["ev-real-002"])],
        [_driver("demand_driver", ["ev-real-001"])],
        [],
    ]

    s = es.summarise(runs)

    assert s["citation_stability"] == {
        "ev-real-001": 0.5,   # runs 1 and 3
        "ev-real-002": 0.5,   # runs 1 and 2
        "ev-real-003": 0.25,  # run 1 only
    }
    assert all(0.0 <= v <= 1.0 for v in s["citation_stability"].values())


def test_summarise_perfect_and_zero_stability_are_both_reachable():
    runs = [
        [_driver("demand_driver", ["ev-real-001"])],
        [_driver("demand_driver", ["ev-real-001"]), _driver("barrier_driver", ["ev-real-009"])],
    ]

    s = es.summarise(runs)

    assert s["type_stability"]["demand_driver"] == 1.0
    assert s["type_stability"]["barrier_driver"] == 0.5
    assert s["citation_stability"]["ev-real-001"] == 1.0
    assert s["citation_stability"]["ev-real-009"] == 0.5


# ---------------------------------------------------------------------------
# 2. summarise -- driver_count mean / stdev
# ---------------------------------------------------------------------------

def test_summarise_driver_count_mean_and_stdev():
    runs = [[_driver()] * n for n in (4, 1, 2, 0)]

    dc = es.summarise(runs)["driver_count"]

    assert dc["per_run"] == [4, 1, 2, 0]
    assert dc["mean"] == 1.75                       # 7 / 4
    assert dc["stdev"] == 1.71                      # sample sd of [4,1,2,0]
    # Cross-check against the library rather than only a hardcoded literal,
    # so the expectation is pinned to the sample (n-1) definition explicitly.
    assert dc["stdev"] == round(statistics.stdev([4, 1, 2, 0]), 2)


def test_summarise_single_run_reports_zero_stdev_instead_of_raising():
    # statistics.stdev() raises StatisticsError on a single data point, and
    # `--runs 1` is a perfectly ordinary smoke invocation. A crash here would
    # take out the whole measurement pass.
    s = es.summarise([[_driver(), _driver()]])

    assert s["runs"] == 1
    assert s["driver_count"]["per_run"] == [2]
    assert s["driver_count"]["mean"] == 2
    assert s["driver_count"]["stdev"] == 0.0
    assert s["type_stability"] == {"demand_driver": 1.0}


def test_summarise_identical_runs_report_zero_variance():
    runs = [[_driver("barrier_driver", ["ev-real-005"])] for _ in range(5)]

    s = es.summarise(runs)

    assert s["driver_count"]["mean"] == 1
    assert s["driver_count"]["stdev"] == 0.0
    assert s["type_stability"] == {"barrier_driver": 1.0}
    assert s["citation_stability"] == {"ev-real-005": 1.0}


# ---------------------------------------------------------------------------
# 3. summarise -- degenerate inputs must not crash
# ---------------------------------------------------------------------------

def test_summarise_no_runs_at_all_does_not_divide_by_zero():
    s = es.summarise([])

    assert s["runs"] == 0
    assert s["driver_count"]["per_run"] == []
    assert s["driver_count"]["mean"] == 0
    assert s["driver_count"]["stdev"] == 0.0
    assert s["type_stability"] == {}
    assert s["citation_stability"] == {}


def test_summarise_runs_that_all_returned_zero_drivers():
    # A real and important outcome: the extractor consistently finding
    # nothing is a stable result, not an error. It must report 0 drivers with
    # zero variance and no items, rather than crash and report nothing.
    s = es.summarise([[], [], []])

    assert s["runs"] == 3
    assert s["driver_count"]["per_run"] == [0, 0, 0]
    assert s["driver_count"]["mean"] == 0
    assert s["driver_count"]["stdev"] == 0.0
    assert s["type_stability"] == {}
    assert s["citation_stability"] == {}


def test_summarise_driver_without_evidence_ids_key_does_not_crash_the_citation_tally():
    # The keyword-matching fallback path and any pre-`evidence_ids` extraction
    # produce drivers with no `evidence_ids` key at all. Such a driver must
    # simply contribute no citations -- not raise, and not be counted as
    # citing something.
    uncited = {"name": "Uncited", "type": "barrier_driver", "description": "d",
               "evidence_count": 1, "weight": 0.5}
    runs = [
        [uncited, _driver("demand_driver", ["ev-real-001"])],
        [uncited],
    ]

    s = es.summarise(runs)

    assert s["citation_stability"] == {"ev-real-001": 0.5}
    assert s["type_stability"] == {"barrier_driver": 1.0, "demand_driver": 0.5}
    assert s["driver_count"]["per_run"] == [2, 1]


@pytest.mark.parametrize("empty_ids", [[], None], ids=["empty-list", "explicit-null"])
def test_summarise_driver_with_empty_or_null_evidence_ids_contributes_no_citations(empty_ids):
    runs = [[_driver("demand_driver", evidence_ids=empty_ids)]]

    s = es.summarise(runs)

    assert s["citation_stability"] == {}
    assert s["type_stability"] == {"demand_driver": 1.0}


# ---------------------------------------------------------------------------
# 4. run_once -- extract_drivers_live is ALWAYS monkeypatched here. No test
#    in this file may invoke the `claude` CLI or reach the network.
# ---------------------------------------------------------------------------

def test_run_once_uses_the_alternative_evidence_path_when_given_one(monkeypatch, tmp_path):
    """The `--compare-evidence` arm is the controlled A/B this repo needed:
    it only attributes an extraction difference to the evidence if the second
    arm genuinely reads the OTHER file. If `evidence_path` were ignored, both
    arms would read the same corpus and every difference would be reported as
    evidence-attributable when it was pure run-to-run variance."""
    default_evidence = tmp_path / "data" / "evidence.json"
    alt_evidence = tmp_path / "alt_evidence.json"
    loaded_from = []
    expected_drivers = [_driver("barrier_driver", ["ev-real-002"])]

    monkeypatch.setattr(es, "resolve_project_paths", lambda project, root_dir=None: {
        "input_file": tmp_path / "input.json",
        "evidence_file": default_evidence,
    })
    monkeypatch.setattr(es, "load_recommendation", lambda p: type(
        "Rec", (), {"brand": "Acme", "category": "widgets", "action": "reposition"}
    )())
    monkeypatch.setattr(es, "load_evidence", lambda p: loaded_from.append(p) or [])

    captured = {}

    def fake_extract(**kwargs):
        captured.update(kwargs)
        return expected_drivers, {"rejected": []}

    monkeypatch.setattr(es, "extract_drivers_live", fake_extract)

    # No override -> the project's own evidence file.
    assert es.run_once("acme", "api", "some-model") == expected_drivers
    assert loaded_from == [default_evidence]

    # Override -> the alternative file, not the project's own.
    assert es.run_once("acme", "api", "some-model", evidence_path=alt_evidence) == expected_drivers
    assert loaded_from == [default_evidence, alt_evidence]

    assert captured["brand"] == "Acme"
    assert captured["backend"] == "api"
    assert captured["model"] == "some-model"
