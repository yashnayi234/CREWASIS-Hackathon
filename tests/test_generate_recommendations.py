"""Tests for scripts/generate_recommendations.py -- the Stage 6 live-LLM
candidate-action generator and, above all, its grounding gate `_ground`.

Deliberately shaped like tests/test_extract_drivers.py, because this is the
same anti-fabrication contract (AGENTS.md rule 2) applied to a STRONGER
claim. A driver says "this force appears to be present"; a recommendation
says "spend money on this". The model is allowed to contribute language only
-- an action, a rationale, a competitor basis, a mechanism, and a list of
evidence_ids it claims to be citing. Every NUMBER (`evidence_count`,
`confidence_basis`) is computed here from the real `relevance` field on the
records that actually exist, and is never read off the model's output even
when the model volunteers one.

No real Anthropic API call and no `claude` CLI invocation happens anywhere in
this file: `generate_recommendations_live` accepts an injectable `client=`
(the same contract `extract_drivers_live` uses), so every LLM-facing test
here hands it a hand-built stand-in exposing `.messages.create(**kwargs)`
that returns an SDK-shaped response. `_ground` itself is a pure function and
is called directly.
"""

from types import SimpleNamespace

import pytest

from api.contracts import Evidence
from scripts.generate_recommendations import (
    MAX_RECOMMENDATIONS,
    _build_prompt,
    _ground,
    generate_recommendations_live,
)


# ---------------------------------------------------------------------------
# Fake-data helpers
# ---------------------------------------------------------------------------

def _evidence(evidence_id: str, relevance: float, content: str = "some evidence content") -> Evidence:
    return Evidence(
        evidence_id=evidence_id,
        source="reddit",
        type="consumer_discussion",
        content=content,
        observed_at="2026-08-14",
        relevance=relevance,
    )


def _candidate(**overrides):
    c = {
        "action": "Lead with the lifetime-warranty claim on the product page",
        "rationale": "Peers foreground warranty; this brand buries it.",
        "competitor_basis": "Trayvax and Dango both put warranty above the fold.",
        "mechanism": "Removes a purchase objection at the decision point.",
        "supporting_evidence_ids": [],
    }
    c.update(overrides)
    return c


class FakeMessages:
    """Stand-in for the Anthropic SDK's `client.messages`, recording calls so a
    test can prove the empty-evidence short-circuit never reaches the network."""

    def __init__(self, tool_input):
        self._tool_input = tool_input
        self.call_count = 0
        self.last_kwargs = None

    def create(self, **kwargs):
        self.call_count += 1
        self.last_kwargs = kwargs
        return SimpleNamespace(content=[SimpleNamespace(type="tool_use", input=self._tool_input)])


class FakeClient:
    def __init__(self, tool_input):
        self.messages = FakeMessages(tool_input)


# ---------------------------------------------------------------------------
# 1. Happy path: all citations real, numbers computed here not taken from the
#    model.
# ---------------------------------------------------------------------------

def test_candidate_with_all_real_citations_is_kept_with_computed_numbers():
    evidence_list = [_evidence("e1", 0.90), _evidence("e2", 0.80), _evidence("e3", 0.50)]
    kept, rejected = _ground({"recommendations": [_candidate(supporting_evidence_ids=["e1", "e2"])]}, evidence_list)

    assert rejected == []
    assert len(kept) == 1
    r = kept[0]
    assert r["action"] == "Lead with the lifetime-warranty claim on the product page"
    assert r["rationale"] == "Peers foreground warranty; this brand buries it."
    assert r["competitor_basis"] == "Trayvax and Dango both put warranty above the fold."
    assert r["mechanism"] == "Removes a purchase objection at the decision point."
    assert r["evidence_ids"] == ["e1", "e2"]
    assert r["evidence_count"] == 2
    # mean relevance of exactly {e1, e2}: (0.90 + 0.80) / 2 = 0.85 -- and e3
    # (0.50), which was not cited, must not drag it to 0.733.
    assert r["confidence_basis"] == 0.85


def test_action_is_stripped_of_surrounding_whitespace():
    evidence_list = [_evidence("e1", 0.90)]
    kept, _ = _ground(
        {"recommendations": [_candidate(action="   Lead with warranty   ", supporting_evidence_ids=["e1"])]},
        evidence_list,
    )
    assert kept[0]["action"] == "Lead with warranty"


# ---------------------------------------------------------------------------
# 2. Hallucinated citations dropped; the hallucination is RECORDED, not
#    silently swallowed.
# ---------------------------------------------------------------------------

def test_hallucinated_citations_are_dropped_and_recorded():
    evidence_list = [_evidence("e1", 0.90), _evidence("e2", 0.70)]
    candidate = _candidate(supporting_evidence_ids=["e1", "ev-does-not-exist", "e2"])

    kept, rejected = _ground({"recommendations": [candidate]}, evidence_list)

    assert len(kept) == 1
    assert kept[0]["evidence_ids"] == ["e1", "e2"]
    assert kept[0]["evidence_count"] == 2
    # (0.90 + 0.70) / 2 -- the fabricated id contributes nothing, including to
    # the denominator.
    assert kept[0]["confidence_basis"] == 0.8

    assert len(rejected) == 1
    note = rejected[0]
    assert note["hallucinated_citations"] == ["ev-does-not-exist"]
    assert note["surviving_citations"] == ["e1", "e2"]
    assert "hallucinated" in note["note"]


def test_candidate_with_only_hallucinated_citations_is_dropped_entirely():
    """Dropped, not kept-with-a-caveat. A recommendation the evidence cannot
    support is worse than a short list -- the reader is spending money on it."""
    evidence_list = [_evidence("e1", 0.90), _evidence("e2", 0.70)]
    candidate = _candidate(action="Fully Fabricated Action", supporting_evidence_ids=["fake-1", "fake-2"])

    kept, rejected = _ground({"recommendations": [candidate]}, evidence_list)

    assert kept == []
    assert len(rejected) == 1
    r = rejected[0]
    assert r["action"] == "Fully Fabricated Action"
    assert r["proposed_citations"] == ["fake-1", "fake-2"]
    assert "no surviving citations after dropping hallucinated evidence_ids" in r["reasons"]
    # No softened version of it leaked through under another key.
    assert not any("Fully Fabricated Action" == k.get("action") for k in kept)


def test_a_dropped_candidate_does_not_take_a_valid_sibling_with_it():
    evidence_list = [_evidence("e1", 0.90)]
    raw = {"recommendations": [
        _candidate(action="Ungrounded", supporting_evidence_ids=["nope"]),
        _candidate(action="Grounded", supporting_evidence_ids=["e1"]),
    ]}

    kept, rejected = _ground(raw, evidence_list)

    assert [k["action"] for k in kept] == ["Grounded"]
    assert len(rejected) == 1


# ---------------------------------------------------------------------------
# 3. Duplicate citations are deduped.
#
#    A repeated evidence_id inflating evidence_count was a REAL bug in the
#    driver extractor: the model listing ["e1", "e1"] made a single-source
#    claim present as a two-source one, and the mean-relevance denominator
#    was wrong as well.
# ---------------------------------------------------------------------------

def test_duplicate_citations_are_deduped_in_ids_count_and_confidence_basis():
    evidence_list = [_evidence("e1", 0.90), _evidence("e2", 0.50)]
    candidate = _candidate(supporting_evidence_ids=["e1", "e1", "e1", "e2"])

    kept, _ = _ground({"recommendations": [candidate]}, evidence_list)

    r = kept[0]
    assert r["evidence_ids"] == ["e1", "e2"]
    assert r["evidence_count"] == 2          # not 4
    assert r["confidence_basis"] == 0.7      # (0.90 + 0.50) / 2, not (0.9*3 + 0.5)/4 = 0.8


def test_deduping_preserves_first_seen_order():
    evidence_list = [_evidence("e1", 0.9), _evidence("e2", 0.8), _evidence("e3", 0.7)]
    candidate = _candidate(supporting_evidence_ids=["e3", "e1", "e3", "e2", "e1"])

    kept, _ = _ground({"recommendations": [candidate]}, evidence_list)
    assert kept[0]["evidence_ids"] == ["e3", "e1", "e2"]


def test_a_candidate_citing_the_same_id_repeatedly_is_not_treated_as_well_evidenced():
    """The consequence the dedupe exists to prevent, stated end-to-end: an
    action citing one record four times must not outrank one citing two
    distinct records."""
    evidence_list = [_evidence("e1", 0.90), _evidence("e2", 0.90), _evidence("e3", 0.90)]
    raw = {"recommendations": [
        _candidate(action="Repeats one source", supporting_evidence_ids=["e1", "e1", "e1", "e1"]),
        _candidate(action="Two real sources", supporting_evidence_ids=["e2", "e3"]),
    ]}

    kept, _ = _ground(raw, evidence_list)
    by_action = {k["action"]: k for k in kept}
    assert by_action["Repeats one source"]["evidence_count"] == 1
    assert by_action["Two real sources"]["evidence_count"] == 2


# ---------------------------------------------------------------------------
# 4. confidence_basis is computed from real relevance, and the model is never
#    trusted with it even when it supplies one.
# ---------------------------------------------------------------------------

def test_confidence_basis_is_the_mean_relevance_of_surviving_citations():
    # Non-round on purpose: 0.9 + 0.8 + 0.5 = 2.2, / 3 = 0.7333... -> 0.733
    evidence_list = [_evidence("e1", 0.9), _evidence("e2", 0.8), _evidence("e3", 0.5)]
    kept, _ = _ground(
        {"recommendations": [_candidate(supporting_evidence_ids=["e1", "e2", "e3"])]},
        evidence_list,
    )
    assert kept[0]["confidence_basis"] == 0.733


def test_model_supplied_confidence_basis_and_evidence_count_are_ignored():
    evidence_list = [_evidence("e1", 0.40), _evidence("e2", 0.20)]
    candidate = _candidate(
        supporting_evidence_ids=["e1"],
        confidence_basis=0.99,       # the model asserting its own confidence
        evidence_count=17,           # ...and its own sample size
    )

    kept, _ = _ground({"recommendations": [candidate]}, evidence_list)

    r = kept[0]
    assert r["confidence_basis"] == 0.4   # e1's real relevance, not 0.99
    assert r["evidence_count"] == 1       # not 17


def test_confidence_basis_of_a_single_citation_is_that_records_relevance():
    evidence_list = [_evidence("e1", 0.63), _evidence("e2", 0.99)]
    kept, _ = _ground({"recommendations": [_candidate(supporting_evidence_ids=["e1"])]}, evidence_list)
    assert kept[0]["confidence_basis"] == 0.63


# ---------------------------------------------------------------------------
# 5. Malformed / adversarial model output must degrade to a rejection, never
#    an exception that aborts the whole batch.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad_ids", ["e1", 42, {"e1": True}, None])
def test_supporting_evidence_ids_not_a_list_is_rejected_with_its_own_reason(bad_ids):
    evidence_list = [_evidence("e1", 0.90)]
    kept, rejected = _ground(
        {"recommendations": [_candidate(supporting_evidence_ids=bad_ids)]}, evidence_list
    )

    assert kept == []
    assert len(rejected) == 1
    # Its own specific reason, not the generic "no surviving citations" --
    # otherwise the log cannot distinguish a malformed field from a model that
    # genuinely cited nothing.
    assert any("supporting_evidence_ids was not a list" in r for r in rejected[0]["reasons"])
    assert not any("no surviving citations" in r for r in rejected[0]["reasons"])


def test_missing_supporting_evidence_ids_key_is_rejected():
    evidence_list = [_evidence("e1", 0.90)]
    candidate = _candidate()
    del candidate["supporting_evidence_ids"]

    kept, rejected = _ground({"recommendations": [candidate]}, evidence_list)

    assert kept == []
    assert "no surviving citations after dropping hallucinated evidence_ids" in rejected[0]["reasons"]


@pytest.mark.parametrize("bad_action", ["", "   ", None, 42, ["an action"]])
def test_missing_or_empty_action_is_rejected(bad_action):
    evidence_list = [_evidence("e1", 0.90)]
    kept, rejected = _ground(
        {"recommendations": [_candidate(action=bad_action, supporting_evidence_ids=["e1"])]},
        evidence_list,
    )

    assert kept == []
    assert len(rejected) == 1
    assert "missing or empty action" in rejected[0]["reasons"]


def test_missing_action_key_is_rejected():
    evidence_list = [_evidence("e1", 0.90)]
    candidate = _candidate(supporting_evidence_ids=["e1"])
    del candidate["action"]

    kept, rejected = _ground({"recommendations": [candidate]}, evidence_list)

    assert kept == []
    assert "missing or empty action" in rejected[0]["reasons"]


@pytest.mark.parametrize("bad_entry", ["a bare string", 42, None, ["nested", "list"]])
def test_non_dict_candidate_is_rejected_without_crashing(bad_entry):
    evidence_list = [_evidence("e1", 0.90)]
    kept, rejected = _ground({"recommendations": [bad_entry]}, evidence_list)

    assert kept == []
    assert len(rejected) == 1
    assert rejected[0]["reasons"] == ["not a JSON object"]
    assert rejected[0]["raw"] == bad_entry


def test_candidate_missing_every_key_collects_all_reasons():
    evidence_list = [_evidence("e1", 0.90)]
    kept, rejected = _ground({"recommendations": [{}]}, evidence_list)

    assert kept == []
    reasons = rejected[0]["reasons"]
    assert "missing or empty action" in reasons
    assert "no surviving citations after dropping hallucinated evidence_ids" in reasons


def test_non_string_citation_entries_are_dropped_not_crashed_on():
    evidence_list = [_evidence("e1", 0.90)]
    candidate = _candidate(supporting_evidence_ids=["e1", 7, None, {"id": "e1"}])

    kept, _ = _ground({"recommendations": [candidate]}, evidence_list)
    assert kept[0]["evidence_ids"] == ["e1"]


@pytest.mark.parametrize("raw", [None, "a string", ["a", "list"], 42, {}, {"recommendations": None},
                                 {"recommendations": "not-a-list"}])
def test_malformed_top_level_payload_yields_nothing_without_crashing(raw):
    evidence_list = [_evidence("e1", 0.90)]
    kept, rejected = _ground(raw, evidence_list)
    assert kept == []
    assert rejected == []


def test_empty_recommendations_array_is_a_clean_empty_result():
    evidence_list = [_evidence("e1", 0.90)]
    assert _ground({"recommendations": []}, evidence_list) == ([], [])


def test_non_string_rationale_fields_are_coerced_not_crashed_on():
    evidence_list = [_evidence("e1", 0.90)]
    candidate = _candidate(supporting_evidence_ids=["e1"], rationale=None, mechanism=42, competitor_basis=["x"])

    kept, _ = _ground({"recommendations": [candidate]}, evidence_list)
    r = kept[0]
    assert isinstance(r["rationale"], str)
    assert isinstance(r["mechanism"], str)
    assert isinstance(r["competitor_basis"], str)


# ---------------------------------------------------------------------------
# 6. MAX_RECOMMENDATIONS cap.
# ---------------------------------------------------------------------------

def test_max_recommendations_cap_is_enforced():
    assert MAX_RECOMMENDATIONS == 4
    evidence_list = [_evidence(f"e{i}", 0.80) for i in range(1, 8)]
    raw = {"recommendations": [
        _candidate(action=f"Action {i}", supporting_evidence_ids=[f"e{i}"]) for i in range(1, 8)
    ]}

    kept, _ = _ground(raw, evidence_list)

    assert len(kept) == MAX_RECOMMENDATIONS
    # The cap is a head-truncation, so it is the first N that survive.
    assert [k["action"] for k in kept] == ["Action 1", "Action 2", "Action 3", "Action 4"]


def test_cap_counts_only_grounded_candidates_not_rejected_ones():
    """Four ungrounded candidates ahead of four grounded ones must not eat the
    cap -- otherwise a hallucinating model silently suppresses every real
    recommendation it also produced."""
    evidence_list = [_evidence(f"e{i}", 0.80) for i in range(1, 5)]
    raw = {"recommendations":
        [_candidate(action=f"Bogus {i}", supporting_evidence_ids=["nope"]) for i in range(1, 5)]
        + [_candidate(action=f"Real {i}", supporting_evidence_ids=[f"e{i}"]) for i in range(1, 5)]
    }

    kept, rejected = _ground(raw, evidence_list)

    assert [k["action"] for k in kept] == ["Real 1", "Real 2", "Real 3", "Real 4"]
    assert len(rejected) == 4


# ---------------------------------------------------------------------------
# 7. generate_recommendations_live -- injectable fake client only. No network,
#    no subprocess, no `claude` CLI.
# ---------------------------------------------------------------------------

def test_live_generation_with_injected_client_grounds_the_model_output():
    evidence_list = [_evidence("e1", 0.90), _evidence("e2", 0.60)]
    client = FakeClient({"recommendations": [
        _candidate(action="Grounded action", supporting_evidence_ids=["e1", "e2", "ev-fake"]),
    ]})

    kept, rejected = generate_recommendations_live(
        brand="Acme Wallets", category="wallets", evidence_list=evidence_list,
        drivers=[], peers=["trayvax"], client=client,
    )

    assert client.messages.call_count == 1
    assert len(kept) == 1
    assert kept[0]["action"] == "Grounded action"
    assert kept[0]["evidence_ids"] == ["e1", "e2"]
    assert kept[0]["confidence_basis"] == 0.75
    assert rejected[0]["hallucinated_citations"] == ["ev-fake"]


def test_live_generation_sends_the_real_evidence_ids_in_the_prompt():
    evidence_list = [_evidence("e1", 0.90, content="reviewers praise the warranty")]
    client = FakeClient({"recommendations": []})

    generate_recommendations_live(
        brand="Acme Wallets", category="wallets", evidence_list=evidence_list,
        drivers=[], peers=["trayvax", "dango"], client=client,
    )

    prompt = client.messages.last_kwargs["messages"][0]["content"]
    assert "e1" in prompt
    assert "reviewers praise the warranty" in prompt
    assert "Acme Wallets" in prompt
    assert "trayvax, dango" in prompt


def test_live_generation_with_empty_evidence_never_calls_the_client():
    client = FakeClient({"recommendations": [_candidate(supporting_evidence_ids=["e1"])]})

    kept, rejected = generate_recommendations_live(
        brand="Acme", category="wallets", evidence_list=[], drivers=[], peers=[], client=client,
    )

    assert kept == []
    assert rejected == [{"reasons": ["no evidence records for this project"]}]
    assert client.messages.call_count == 0


def test_live_generation_with_no_structured_block_is_reported_not_crashed():
    evidence_list = [_evidence("e1", 0.90)]

    class TextOnlyMessages:
        def create(self, **kwargs):
            return SimpleNamespace(content=[SimpleNamespace(type="text", text="I'd rather not.")])

    client = SimpleNamespace(messages=TextOnlyMessages())

    kept, rejected = generate_recommendations_live(
        brand="Acme", category="wallets", evidence_list=evidence_list, drivers=[], peers=[], client=client,
    )

    assert kept == []
    assert "model response contained no structured JSON block" in rejected[0]["reasons"]


def test_live_generation_without_a_client_on_the_api_backend_raises_rather_than_dialling_out():
    """No injected client + backend='api' must raise a clear ValueError. It
    must NOT construct a real Anthropic client and reach the network."""
    evidence_list = [_evidence("e1", 0.90)]

    with pytest.raises(ValueError, match="injectable client"):
        generate_recommendations_live(
            brand="Acme", category="wallets", evidence_list=evidence_list,
            drivers=[], peers=[], client=None, backend="api",
        )


def test_live_generation_cli_backend_uses_the_monkeypatched_call_not_a_subprocess(monkeypatch):
    """Exercises the real backend-selection wiring while `_call_cli_backend`
    is replaced -- so the `claude` CLI is never actually spawned."""
    import scripts.generate_recommendations as gen_module

    evidence_list = [_evidence("e1", 0.90)]
    captured = {}

    def fake_call_cli_backend(prompt, model, system_prompt=None):
        captured["prompt"] = prompt
        captured["model"] = model
        captured["system_prompt"] = system_prompt
        return SimpleNamespace(content=[SimpleNamespace(
            type="tool_use",
            input={"recommendations": [_candidate(action="From CLI", supporting_evidence_ids=["e1"])]},
        )])

    monkeypatch.setattr(gen_module, "_call_cli_backend", fake_call_cli_backend)

    kept, rejected = generate_recommendations_live(
        brand="Acme", category="wallets", evidence_list=evidence_list,
        drivers=[], peers=[], client=None, backend="cli",
    )

    assert [k["action"] for k in kept] == ["From CLI"]
    assert captured["model"] == "claude-sonnet-5"
    assert "JSON-only" in captured["system_prompt"]


# ---------------------------------------------------------------------------
# 8. The prompt is load-bearing: it is the only place the model is told the
#    citation rule and the sampling-honesty rules (the same pairing tested in
#    tests/test_extract_drivers.py).
# ---------------------------------------------------------------------------

def test_prompt_carries_the_citation_and_sampling_rules():
    prompt = _build_prompt("Acme", "wallets", [_evidence("e1", 0.90)], [], ["trayvax"])

    assert "Every claim traces to cited evidence_ids" in prompt
    assert "Do not import outside knowledge" in prompt
    # The three disclosure lines a collector writes onto Evidence.content.
    assert "SAMPLING FRAME" in prompt
    assert "PUBLISHED-REVIEW DISTRIBUTION" in prompt
    assert "SAMPLE RETURNED" in prompt
    assert "counts REVIEWS, not customers" in prompt
    assert "Absence of criticism in it is not evidence" in prompt
    # And it must ask for competitor-motivated, concrete actions rather than
    # a padded list.
    assert "Do NOT pad the list" in prompt
    assert "competitor_basis" in prompt
    assert "mechanism" in prompt


def test_prompt_includes_extracted_drivers_and_their_citations_when_present():
    drivers = [{
        "name": "Premium Materials Demand", "type": "demand_driver", "weight": 0.82,
        "description": "Reviews cite leather quality.", "evidence_ids": ["e1"],
    }]
    prompt = _build_prompt("Acme", "wallets", [_evidence("e1", 0.90)], drivers, [])

    assert "Premium Materials Demand" in prompt
    assert "demand_driver" in prompt
    assert "cites e1" in prompt


def test_prompt_says_no_confirmed_competitors_rather_than_inventing_some():
    prompt = _build_prompt("Acme", "wallets", [_evidence("e1", 0.90)], [], [])
    assert "none confirmed yet" in prompt


def test_system_prompt_forbids_invented_ids_and_empty_citation_lists():
    from scripts.generate_recommendations import CLI_SYSTEM_PROMPT

    assert "copied verbatim" in CLI_SYSTEM_PROMPT
    assert "never invent one" in CLI_SYSTEM_PROMPT
    assert "Never return a recommendation with an empty citation list" in CLI_SYSTEM_PROMPT
