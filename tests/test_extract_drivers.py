"""Tests for scripts/extract_drivers.py's extract_drivers_live() -- the Stage 4
live-LLM causal driver extraction call.

This is almost entirely a test of the anti-fabrication grounding logic
described in the module's own docstring (AGENTS.md rule 2, "no imputed
values"): the model may propose driver names/types/descriptions and a list
of supporting evidence_ids, but evidence_count and weight are NEVER taken
from the model -- they are computed here from which cited evidence_ids
actually exist in the project's real evidence_list, and from the real
`relevance` field on the surviving records. A driver with zero surviving
(non-hallucinated) citations must never be saved, and every hallucination
must show up in the rejected/logging output rather than vanishing silently.

No real Anthropic API call is made anywhere in this file: `client` is always
a hand-built stand-in exposing `.messages.create(**kwargs)` that returns an
object shaped like the real SDK's response (a `.content` list of blocks,
one of which has `.type == "tool_use"` and `.input == {"drivers": [...]}`).

This file also covers the `--backend cli` path added 2026-09-22, which
shells out to the locally-authenticated `claude` CLI instead of the
Anthropic SDK. No real subprocess is ever spawned here either:
`subprocess.run` is monkeypatched module-wide wherever `_call_cli_backend`
is exercised directly, and `_call_cli_backend` itself is monkeypatched for
the higher-level `_CliBackendClient` / `extract_drivers_live(backend="cli")`
tests so each layer is tested in isolation.
"""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import anthropic
import pytest

import scripts.extract_drivers as extract_drivers_module
from api.contracts import Evidence
from intelligence.drivers import load_extracted_drivers, save_extracted_drivers
from scripts.extract_drivers import (
    DEFAULT_MODEL_BY_BACKEND,
    _build_prompt,
    _call_cli_backend,
    _CliBackendClient,
    _parse_json_result_text,
    extract_drivers_live,
)


def _evidence(evidence_id: str, relevance: float, content: str = "some evidence content") -> Evidence:
    return Evidence(
        evidence_id=evidence_id,
        source="reddit",
        type="consumer_discussion",
        content=content,
        observed_at="2026-08-14",
        relevance=relevance,
    )


class FakeMessages:
    """Stand-in for the Anthropic SDK's `client.messages`. Records every call
    so tests can assert on call_count (used to prove the empty-evidence
    short-circuit never calls the network)."""

    def __init__(self, tool_input):
        self._tool_input = tool_input
        self.call_count = 0
        self.last_kwargs = None

    def create(self, **kwargs):
        self.call_count += 1
        self.last_kwargs = kwargs
        tool_use_block = SimpleNamespace(type="tool_use", input=self._tool_input)
        return SimpleNamespace(content=[tool_use_block])


class FakeClient:
    def __init__(self, tool_input):
        self.messages = FakeMessages(tool_input)


def _driver(**overrides):
    d = {
        "name": "Realistic Driver Name",
        "type": "demand_driver",
        "description": "A grounded description citing only the evidence below.",
        "supporting_evidence_ids": [],
    }
    d.update(overrides)
    return d


# ---------------------------------------------------------------------------
# 1. All-real citations kept, evidence_count/weight computed (not model-given)
# ---------------------------------------------------------------------------

def test_driver_with_all_real_citations_kept_with_computed_count_and_weight():
    evidence_list = [_evidence("e1", 0.9), _evidence("e2", 0.5), _evidence("e3", 0.3)]
    driver = _driver(supporting_evidence_ids=["e1", "e2"])
    client = FakeClient({"drivers": [driver]})

    validated, rejected = extract_drivers_live("Brand", "Category", "Action", evidence_list, client=client)

    assert rejected == []
    assert len(validated) == 1
    kept = validated[0]
    assert kept["name"] == "Realistic Driver Name"
    assert kept["type"] == "demand_driver"
    assert kept["description"] == "A grounded description citing only the evidence below."
    # evidence_count is the number of citations that actually exist -- 2, not
    # anything the model stated.
    assert kept["evidence_count"] == 2
    # weight is the mean relevance of exactly {e1, e2}'s real records: (0.9+0.5)/2.
    assert kept["weight"] == 0.7


# ---------------------------------------------------------------------------
# 2. Mixed real + hallucinated citations: kept, but only real ones count;
#    hallucination is recorded, not silently dropped.
# ---------------------------------------------------------------------------

def test_driver_with_mixed_real_and_hallucinated_citations_only_counts_real_ones():
    evidence_list = [_evidence("e1", 0.9), _evidence("e2", 0.5), _evidence("e3", 0.3)]
    driver = _driver(name="Mixed Citations Driver", supporting_evidence_ids=["e1", "e2", "fake-evidence-id"])
    client = FakeClient({"drivers": [driver]})

    validated, rejected = extract_drivers_live("Brand", "Category", "Action", evidence_list, client=client)

    assert len(validated) == 1
    kept = validated[0]
    assert kept["evidence_count"] == 2
    assert kept["weight"] == 0.7  # mean of e1, e2 only -- fake-evidence-id excluded

    # The hallucination must be traceable in the rejected/logging output, not
    # silently dropped.
    assert len(rejected) == 1
    note = rejected[0]
    assert note["name"] == "Mixed Citations Driver"
    assert note["hallucinated_citations"] == ["fake-evidence-id"]
    assert note["surviving_citations"] == ["e1", "e2"]


# ---------------------------------------------------------------------------
# 3. Only-hallucinated citations: driver dropped entirely, appears in
#    rejected with a reason.
# ---------------------------------------------------------------------------

def test_driver_with_only_hallucinated_citations_is_dropped_entirely():
    evidence_list = [_evidence("e1", 0.9), _evidence("e2", 0.5)]
    driver = _driver(name="Fully Fabricated Driver", supporting_evidence_ids=["fake-1", "fake-2"])
    client = FakeClient({"drivers": [driver]})

    validated, rejected = extract_drivers_live("Brand", "Category", "Action", evidence_list, client=client)

    assert validated == []
    assert len(rejected) == 1
    r = rejected[0]
    assert r["name"] == "Fully Fabricated Driver"
    assert r["hallucinated_citations"] == ["fake-1", "fake-2"]
    assert "no surviving citations after dropping hallucinated evidence_ids" in r["reasons"]


# ---------------------------------------------------------------------------
# 4. Invalid driver type rejected
# ---------------------------------------------------------------------------

def test_driver_with_invalid_type_is_rejected():
    evidence_list = [_evidence("e1", 0.9)]
    driver = _driver(type="not_a_real_type", supporting_evidence_ids=["e1"])
    client = FakeClient({"drivers": [driver]})

    validated, rejected = extract_drivers_live("Brand", "Category", "Action", evidence_list, client=client)

    assert validated == []
    assert len(rejected) == 1
    assert "invalid type 'not_a_real_type'" in rejected[0]["reasons"]


# ---------------------------------------------------------------------------
# 5. Empty/missing name or description rejected
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad_name", ["", "   "])
def test_driver_with_empty_name_is_rejected(bad_name):
    evidence_list = [_evidence("e1", 0.9)]
    driver = _driver(name=bad_name, supporting_evidence_ids=["e1"])
    client = FakeClient({"drivers": [driver]})

    validated, rejected = extract_drivers_live("Brand", "Category", "Action", evidence_list, client=client)

    assert validated == []
    assert len(rejected) == 1
    assert "empty/invalid name" in rejected[0]["reasons"]


def test_driver_with_missing_name_key_is_rejected():
    evidence_list = [_evidence("e1", 0.9)]
    driver = _driver(supporting_evidence_ids=["e1"])
    del driver["name"]
    client = FakeClient({"drivers": [driver]})

    validated, rejected = extract_drivers_live("Brand", "Category", "Action", evidence_list, client=client)

    assert validated == []
    assert len(rejected) == 1
    assert "empty/invalid name" in rejected[0]["reasons"]


@pytest.mark.parametrize("bad_description", ["", "   "])
def test_driver_with_empty_description_is_rejected(bad_description):
    evidence_list = [_evidence("e1", 0.9)]
    driver = _driver(description=bad_description, supporting_evidence_ids=["e1"])
    client = FakeClient({"drivers": [driver]})

    validated, rejected = extract_drivers_live("Brand", "Category", "Action", evidence_list, client=client)

    assert validated == []
    assert len(rejected) == 1
    assert "empty/invalid description" in rejected[0]["reasons"]


def test_driver_with_missing_description_key_is_rejected():
    evidence_list = [_evidence("e1", 0.9)]
    driver = _driver(supporting_evidence_ids=["e1"])
    del driver["description"]
    client = FakeClient({"drivers": [driver]})

    validated, rejected = extract_drivers_live("Brand", "Category", "Action", evidence_list, client=client)

    assert validated == []
    assert len(rejected) == 1
    assert "empty/invalid description" in rejected[0]["reasons"]


# ---------------------------------------------------------------------------
# 6. Malformed / adversarial model output must never crash the function
# ---------------------------------------------------------------------------

def test_driver_entry_that_is_not_a_dict_does_not_crash():
    evidence_list = [_evidence("e1", 0.9)]
    client = FakeClient({"drivers": ["this-is-a-string-not-an-object"]})

    validated, rejected = extract_drivers_live("Brand", "Category", "Action", evidence_list, client=client)

    assert validated == []
    assert len(rejected) == 1
    assert rejected[0]["reasons"] == ["driver entry was not an object"]
    assert rejected[0]["raw"] == "this-is-a-string-not-an-object"


def test_supporting_evidence_ids_not_a_list_does_not_crash():
    evidence_list = [_evidence("e1", 0.9)]
    driver = _driver(supporting_evidence_ids="e1")  # a string, not a list
    client = FakeClient({"drivers": [driver]})

    validated, rejected = extract_drivers_live("Brand", "Category", "Action", evidence_list, client=client)

    assert validated == []
    assert len(rejected) == 1
    # Non-list supporting_evidence_ids now gets its own specific reason (added
    # after code-reviewer flagged that silently coercing it to [] made this
    # indistinguishable from "model cited nothing" in the log) rather than the
    # generic "no surviving citations" message.
    assert any("supporting_evidence_ids was not a list" in reason for reason in rejected[0]["reasons"])


def test_driver_missing_all_keys_does_not_crash():
    evidence_list = [_evidence("e1", 0.9)]
    client = FakeClient({"drivers": [{}]})

    validated, rejected = extract_drivers_live("Brand", "Category", "Action", evidence_list, client=client)

    assert validated == []
    assert len(rejected) == 1
    reasons = rejected[0]["reasons"]
    assert "empty/invalid name" in reasons
    assert "empty/invalid description" in reasons
    assert "no surviving citations after dropping hallucinated evidence_ids" in reasons


def test_empty_drivers_list_in_tool_input_does_not_crash():
    evidence_list = [_evidence("e1", 0.9)]
    client = FakeClient({"drivers": []})

    validated, rejected = extract_drivers_live("Brand", "Category", "Action", evidence_list, client=client)

    assert validated == []
    assert rejected == []


@pytest.mark.parametrize("bad_input", [None, ["not", "a", "dict"], "also not a dict"])
def test_tool_use_input_that_is_not_a_dict_does_not_crash(bad_input):
    evidence_list = [_evidence("e1", 0.9)]
    client = FakeClient(bad_input)

    validated, rejected = extract_drivers_live("Brand", "Category", "Action", evidence_list, client=client)

    assert validated == []
    assert rejected == []


def test_response_with_no_tool_use_block_does_not_crash():
    evidence_list = [_evidence("e1", 0.9)]

    class NoToolUseMessages:
        def create(self, **kwargs):
            return SimpleNamespace(content=[SimpleNamespace(type="text", text="I decline to use tools.")])

    client = SimpleNamespace(messages=NoToolUseMessages())

    validated, rejected = extract_drivers_live("Brand", "Category", "Action", evidence_list, client=client)

    assert validated == []
    assert len(rejected) == 1
    assert "model response contained no tool_use block" in rejected[0]["reasons"]


# ---------------------------------------------------------------------------
# 7. Empty evidence_list short-circuits WITHOUT calling the client at all
# ---------------------------------------------------------------------------

def test_empty_evidence_list_never_calls_the_client():
    client = FakeClient({"drivers": [_driver(supporting_evidence_ids=["e1"])]})

    validated, rejected = extract_drivers_live("Brand", "Category", "Action", [], client=client)

    assert (validated, rejected) == ([], [])
    assert client.messages.call_count == 0


# ---------------------------------------------------------------------------
# 8. Realistic multi-driver output round-trips through intelligence.drivers
# ---------------------------------------------------------------------------

def test_realistic_multi_driver_output_round_trips_through_save_and_load(tmp_path):
    evidence_list = [
        _evidence("e1", 0.9),
        _evidence("e2", 0.7),
        _evidence("e3", 0.5),
        _evidence("e4", 0.6),
        _evidence("e5", 0.8),
    ]
    drivers_input = [
        {
            "name": "Premium Materials Demand",
            "type": "demand_driver",
            "description": "Reviews cite the leather quality as the primary switch trigger.",
            "supporting_evidence_ids": ["e1", "e2"],
        },
        {
            "name": "Bulkiness Complaint Barrier",
            "type": "barrier_driver",
            "description": "Multiple reviewers note the wallet is thicker than expected.",
            "supporting_evidence_ids": ["e3", "e4", "e5"],
        },
        {
            "name": "Minimalist Wallet Macro Trend",
            "type": "category_tailward",
            "description": "Category-wide shift toward slim wallets independent of this brand.",
            # includes one hallucinated id mixed in with real ones
            "supporting_evidence_ids": ["e1", "e5", "fake-evidence-999"],
        },
    ]
    client = FakeClient({"drivers": drivers_input})

    validated, rejected = extract_drivers_live("Brand", "Category", "Action", evidence_list, client=client)

    # Sanity: all 3 drivers survived (each had at least one real citation),
    # and the hallucination in driver 3 shows up in rejected without
    # blocking driver 3 from being kept.
    assert len(validated) == 3
    assert len(rejected) == 1
    assert rejected[0]["hallucinated_citations"] == ["fake-evidence-999"]

    drivers_path = tmp_path / "drivers.json"
    save_extracted_drivers(validated, drivers_path)
    assert drivers_path.exists()

    loaded = load_extracted_drivers(drivers_path)
    assert loaded == validated


# ---------------------------------------------------------------------------
# Regression tests for two crash bugs a code-reviewer pass found: adversarial
# model output where a field has an unexpected TYPE (not just an unexpected
# VALUE) must degrade to a rejected candidate, never an uncaught exception
# that would abort the whole extraction batch (losing every driver already
# validated earlier in the same loop).
# ---------------------------------------------------------------------------

def test_driver_type_as_unhashable_value_does_not_crash():
    # `dtype not in VALID_DRIVER_TYPES` hashes `dtype` since VALID_DRIVER_TYPES
    # is a set -- a list is unhashable and used to raise TypeError here before
    # the isinstance(dtype, str) guard was added.
    evidence_list = [_evidence("e1", 0.9)]
    driver = _driver(type=["demand_driver"], supporting_evidence_ids=["e1"])
    client = FakeClient({"drivers": [driver]})

    validated, rejected = extract_drivers_live("Brand", "Category", "Action", evidence_list, client=client)

    assert validated == []
    assert len(rejected) == 1
    assert any("invalid type" in reason for reason in rejected[0]["reasons"])


def test_tool_input_drivers_key_not_a_list_does_not_crash():
    # tool_use.input == {"drivers": None} (or any non-list) used to raise
    # TypeError on `for d in raw_drivers` before the isinstance(raw_drivers,
    # list) guard was added.
    evidence_list = [_evidence("e1", 0.9)]
    client = FakeClient(None)  # tool_input itself is None, not even a dict

    validated, rejected = extract_drivers_live("Brand", "Category", "Action", evidence_list, client=client)
    assert validated == []
    assert rejected == []

    client2 = FakeClient({"drivers": "not-a-list"})
    validated2, rejected2 = extract_drivers_live("Brand", "Category", "Action", evidence_list, client=client2)
    assert validated2 == []
    assert rejected2 == []


# ---------------------------------------------------------------------------
# 9. _parse_json_result_text -- pure function, no fencing / ```json fencing /
#    bare ``` fencing / surrounding whitespace / genuinely non-JSON text.
# ---------------------------------------------------------------------------

def test_parse_json_result_text_plain_no_fence():
    assert _parse_json_result_text('{"drivers": []}') == {"drivers": []}


def test_parse_json_result_text_strips_json_language_fence():
    text = '```json\n{"drivers": [{"name": "x"}]}\n```'
    assert _parse_json_result_text(text) == {"drivers": [{"name": "x"}]}


def test_parse_json_result_text_strips_bare_fence():
    text = '```\n{"drivers": [{"name": "x"}]}\n```'
    assert _parse_json_result_text(text) == {"drivers": [{"name": "x"}]}


def test_parse_json_result_text_tolerates_surrounding_whitespace():
    text = '   \n\n```json\n{"drivers": []}\n```\n\n   '
    assert _parse_json_result_text(text) == {"drivers": []}


def test_parse_json_result_text_returns_none_for_non_json():
    assert _parse_json_result_text("sorry, I can't help with that") is None


# ---------------------------------------------------------------------------
# 10. _call_cli_backend -- subprocess.run is ALWAYS monkeypatched here; no
#     real `claude` CLI invocation ever happens in this test file.
# ---------------------------------------------------------------------------

def _fake_proc(returncode=0, stdout="", stderr=""):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def test_call_cli_backend_happy_path(monkeypatch):
    envelope = json.dumps({"is_error": False, "result": json.dumps({"drivers": []})})

    def fake_run(argv, **kwargs):
        return _fake_proc(returncode=0, stdout=envelope, stderr="")

    monkeypatch.setattr(extract_drivers_module.subprocess, "run", fake_run)

    result = _call_cli_backend("some prompt", "claude-sonnet-5")

    assert result.content[0].type == "tool_use"
    assert result.content[0].input == {"drivers": []}


def test_call_cli_backend_nonzero_returncode_raises_runtime_error(monkeypatch):
    def fake_run(argv, **kwargs):
        return _fake_proc(returncode=1, stdout="", stderr="boom")

    monkeypatch.setattr(extract_drivers_module.subprocess, "run", fake_run)

    with pytest.raises(RuntimeError, match="exited 1"):
        _call_cli_backend("some prompt", "claude-sonnet-5")


def test_call_cli_backend_is_error_envelope_raises_runtime_error(monkeypatch):
    envelope = json.dumps({"is_error": True, "result": "something went wrong"})

    def fake_run(argv, **kwargs):
        return _fake_proc(returncode=0, stdout=envelope, stderr="")

    monkeypatch.setattr(extract_drivers_module.subprocess, "run", fake_run)

    with pytest.raises(RuntimeError, match="reported an error"):
        _call_cli_backend("some prompt", "claude-sonnet-5")


def test_call_cli_backend_malformed_envelope_json_raises_runtime_error(monkeypatch):
    def fake_run(argv, **kwargs):
        return _fake_proc(returncode=0, stdout="not valid json at all {{{", stderr="")

    monkeypatch.setattr(extract_drivers_module.subprocess, "run", fake_run)

    # Must degrade to a clear RuntimeError, never an unhandled JSONDecodeError.
    with pytest.raises(RuntimeError, match="non-JSON envelope"):
        _call_cli_backend("some prompt", "claude-sonnet-5")


def test_call_cli_backend_unparseable_result_raises_runtime_error_not_empty_result(monkeypatch):
    # The envelope itself is valid JSON, and is_error is false, but `result`
    # is a chat reply that isn't JSON even after fence-stripping. This must
    # raise -- silently returning an empty driver list here would mislead an
    # operator into thinking "the model legitimately found nothing" when
    # actually parsing failed.
    envelope = json.dumps({"is_error": False, "result": "I don't understand the task"})

    def fake_run(argv, **kwargs):
        return _fake_proc(returncode=0, stdout=envelope, stderr="")

    monkeypatch.setattr(extract_drivers_module.subprocess, "run", fake_run)

    with pytest.raises(RuntimeError, match="wasn't parseable JSON"):
        _call_cli_backend("some prompt", "claude-sonnet-5")


def test_call_cli_backend_file_not_found_raises_clear_runtime_error(monkeypatch):
    def fake_run(argv, **kwargs):
        raise FileNotFoundError()

    monkeypatch.setattr(extract_drivers_module.subprocess, "run", fake_run)

    with pytest.raises(RuntimeError, match="not found on PATH"):
        _call_cli_backend("some prompt", "claude-sonnet-5")


def test_call_cli_backend_timeout_raises_clear_runtime_error(monkeypatch):
    def fake_run(argv, **kwargs):
        raise subprocess.TimeoutExpired(cmd="claude", timeout=180)

    monkeypatch.setattr(extract_drivers_module.subprocess, "run", fake_run)

    with pytest.raises(RuntimeError, match="timed out"):
        _call_cli_backend("some prompt", "claude-sonnet-5", timeout=180)


def test_call_cli_backend_invokes_claude_with_expected_argv(monkeypatch):
    envelope = json.dumps({"is_error": False, "result": json.dumps({"drivers": []})})
    captured = {}

    def fake_run(argv, **kwargs):
        captured["argv"] = argv
        captured["kwargs"] = kwargs
        return _fake_proc(returncode=0, stdout=envelope, stderr="")

    monkeypatch.setattr(extract_drivers_module.subprocess, "run", fake_run)

    _call_cli_backend("my exact prompt text", "claude-sonnet-5")

    argv = captured["argv"]
    assert "-p" in argv
    assert "my exact prompt text" in argv
    assert "--output-format" in argv
    assert "json" in argv
    assert "--model" in argv
    assert "claude-sonnet-5" in argv
    # capture_output/text so .stdout/.stderr are decoded strings, matching
    # what the happy-path/error-path parsing above assumes.
    assert captured["kwargs"].get("capture_output") is True
    assert captured["kwargs"].get("text") is True


# ---------------------------------------------------------------------------
# 11. _CliBackendClient -- shim wiring only. _call_cli_backend itself is
#     monkeypatched here so this isolates "does the shim extract the prompt
#     from messages[0]['content'] and pass it through" from the
#     subprocess-calling logic already tested above.
# ---------------------------------------------------------------------------

def test_cli_backend_client_extracts_prompt_and_ignores_extra_kwargs(monkeypatch):
    captured = {}

    def fake_call_cli_backend(prompt, model, timeout=180):
        captured["prompt"] = prompt
        captured["model"] = model
        return SimpleNamespace(content=[SimpleNamespace(type="tool_use", input={"drivers": []})])

    monkeypatch.setattr(extract_drivers_module, "_call_cli_backend", fake_call_cli_backend)

    client = _CliBackendClient()
    # max_tokens/tools/tool_choice mirror the real Anthropic SDK call shape
    # used by extract_drivers_live() -- must be silently accepted, not
    # required, since the CLI backend has no use for them.
    result = client.messages.create(
        model="claude-sonnet-5",
        messages=[{"role": "user", "content": "some prompt"}],
        max_tokens=4096,
        tools=[{"name": "submit_drivers"}],
        tool_choice={"type": "tool", "name": "submit_drivers"},
    )

    assert captured["prompt"] == "some prompt"
    assert captured["model"] == "claude-sonnet-5"
    assert result.content[0].type == "tool_use"
    assert result.content[0].input == {"drivers": []}


# ---------------------------------------------------------------------------
# 12. extract_drivers_live() backend selection when client=None.
# ---------------------------------------------------------------------------

def test_extract_drivers_live_cli_backend_end_to_end(monkeypatch):
    # No real subprocess is spawned: _call_cli_backend is monkeypatched at
    # module level, so extract_drivers_live(backend="cli") exercises the real
    # _CliBackendClient construction/wiring but a fake underlying CLI call.
    evidence_list = [_evidence("e1", 0.8), _evidence("e2", 0.4)]
    driver = _driver(name="CLI Backend Driver", supporting_evidence_ids=["e1", "not-real"])

    def fake_call_cli_backend(prompt, model, timeout=180):
        return SimpleNamespace(
            content=[SimpleNamespace(type="tool_use", input={"drivers": [driver]})]
        )

    monkeypatch.setattr(extract_drivers_module, "_call_cli_backend", fake_call_cli_backend)

    validated, rejected = extract_drivers_live(
        "Brand", "Category", "Action", evidence_list, client=None, backend="cli",
    )

    assert len(validated) == 1
    kept = validated[0]
    assert kept["name"] == "CLI Backend Driver"
    # Grounding still applies exactly as with the api backend: only the real
    # citation (e1) counts, and the hallucinated one is logged, not trusted.
    assert kept["evidence_count"] == 1
    assert kept["weight"] == 0.8
    assert len(rejected) == 1
    assert rejected[0]["hallucinated_citations"] == ["not-real"]


def test_extract_drivers_live_api_backend_does_not_construct_cli_client(monkeypatch):
    evidence_list = [_evidence("e1", 0.9)]

    class FakeAnthropicClient:
        def __init__(self):
            self.messages = FakeMessages({"drivers": []})

    anthropic_calls = {"count": 0}

    def fake_anthropic_ctor():
        anthropic_calls["count"] += 1
        return FakeAnthropicClient()

    monkeypatch.setattr(anthropic, "Anthropic", fake_anthropic_ctor)

    def cli_client_should_not_be_built(*args, **kwargs):
        raise AssertionError("_CliBackendClient should not be constructed for backend='api'")

    monkeypatch.setattr(extract_drivers_module, "_CliBackendClient", cli_client_should_not_be_built)

    validated, rejected = extract_drivers_live(
        "Brand", "Category", "Action", evidence_list, client=None, backend="api",
    )

    assert (validated, rejected) == ([], [])
    assert anthropic_calls["count"] == 1


def test_extract_drivers_live_unknown_backend_raises_value_error():
    evidence_list = [_evidence("e1", 0.9)]

    with pytest.raises(ValueError, match="unknown backend"):
        extract_drivers_live(
            "Brand", "Category", "Action", evidence_list, client=None, backend="nonsense",
        )


# ---------------------------------------------------------------------------
# 13. Regression: default model must stay Sonnet 5 for BOTH backends. This
#     pins a deliberate choice from a live A/B test (2026-09-22) where Haiku
#     4.5 missed real drivers Sonnet 5 found -- guards against a silent
#     revert back to a cheaper/weaker default.
# ---------------------------------------------------------------------------

def test_default_model_is_sonnet_5_for_both_backends():
    assert DEFAULT_MODEL_BY_BACKEND["cli"] == "claude-sonnet-5"
    assert DEFAULT_MODEL_BY_BACKEND["api"] == "claude-sonnet-5"


# ---------------------------------------------------------------------------
# 14. The prompt is now load-bearing for sampling honesty.
#
#     `_sampling_disclosure` in scripts/collect_reviews.py used to write its
#     own interpretation into Evidence.content ("curated marketing surface",
#     "x% OF PUBLISHED REVIEWS ... NOT of customers", "treat as
#     non-representative"). That was removed so a driver could not cite the
#     collector's opinion of itself as evidence -- and the judgements were
#     moved HERE instead, where they guide reasoning without being quotable.
#     The two changes are only safe as a pair: if the prompt loses these
#     rules, the extractor is reading bare percentages with nothing telling
#     it what they are percentages of, and the exact restatement the original
#     qualifier existed to block ("x% of customers are dissatisfied") becomes
#     available again. This test is the other half of that pair.
# ---------------------------------------------------------------------------

def test_prompt_carries_the_sampling_interpretation_rules():
    prompt = _build_prompt("Acme", "widgets", "reposition", [_evidence("e1", 0.9)])

    # It has to name the three disclosure lines it is teaching the model to read.
    assert "SAMPLING FRAME" in prompt
    assert "PUBLISHED-REVIEW DISTRIBUTION" in prompt
    assert "SAMPLE RETURNED" in prompt

    # An all-top-rated feed is curated, and its silence is not evidence.
    assert "ALL top-rated" in prompt
    assert "Absence of criticism in it is not evidence that" in prompt

    # THE qualifier that used to live in the evidence text: a distribution
    # counts reviews, not customers, and must not be restated as customers.
    assert "counts REVIEWS, not customers" in prompt
    assert "does not mean 'x% of" in prompt
    assert "customers are dissatisfied'. Do not restate it that way." in prompt
    assert "self-selected minority of buyers review anything" in prompt

    # No distribution -> direction of bias unknown, not "balanced".
    assert "the direction of any selection bias is" in prompt
    assert "non-representative" in prompt

    # Most-recent ordering under-samples long-ownership failures.
    assert "most-recent-first frame under-samples failures" in prompt
    assert "durability, wear" in prompt

    # And it says these are the reader's judgements, not claims the evidence makes.
    assert "the judgements below are yours to apply, and are NOT" in prompt
    assert "claims made by the evidence" in prompt


def test_prompt_names_all_four_driver_types_including_category_headwind():
    # The model cannot emit a type it was never told about, and
    # load_extracted_drivers rejects anything outside VALID_DRIVER_TYPES --
    # so the prompt and the validator have to list the same four.
    prompt = _build_prompt("Acme", "widgets", "reposition", [_evidence("e1", 0.9)])

    for driver_type in ("demand_driver", "barrier_driver", "category_tailward", "category_headwind"):
        assert driver_type in prompt
    # Both negatives are explicitly flagged as counting AGAINST.
    assert "two of which count AGAINST the recommendation" in prompt
