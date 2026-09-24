"""Stage 4: live LLM-based causal driver extraction (Engineer 1).

Replaces the "an agent manually reads Evidence text and hand-writes
data/drivers.json" step with a real LLM call. Lives under scripts/, not
api/ or intelligence/, per AGENTS.md rule 3 (api/ and intelligence/ must
stay 100% offline at runtime; scripts/ is the only place network calls
belong -- same pattern as collect_shopify_signals.py and
collect_reviews.py). This script is never imported by api/main.py.

Two backends, toggled with --backend / EXTRACTION_BACKEND (2026-09-22):
  - `cli` (default): shells out to the locally-authenticated `claude` CLI
    (Claude Code). Uses whatever Claude subscription is already logged in
    on this machine -- no ANTHROPIC_API_KEY, no metered per-token API
    spend, subject to that subscription's own usage limits instead.
    Intended for proving the extraction pipeline out end-to-end at zero
    marginal API cost before committing real money.
  - `api`: calls the metered Anthropic Messages API directly with a real
    ANTHROPIC_API_KEY. This is the production path -- lower per-call
    latency, forced tool-use (a hard schema guarantee the `cli` backend
    can't give you, since it's just asking a chat session to reply with
    JSON), and no dependency on a developer's local Claude Code login.
  Both backends funnel through the exact same grounding/validation logic
  below (`extract_drivers_live`) -- the toggle only changes how the raw
  model response is obtained, never how it's validated against real
  evidence. Switching backends later is a flag, not a rewrite.

What this does NOT change: intelligence/drivers.py's get_causal_drivers()
still prefers a project's data/drivers.json over the keyword-matching
fallback, exactly as it did when drivers.json was hand-written by an
agent. This script is a new way to PRODUCE that file; the consumption
side (the live pipeline) is untouched and still never calls an LLM at
request time.

Anti-fabrication design (AGENTS.md rule 2, "no imputed values" -- the
single most important property of this script):
  The model is given the project's real Evidence records (id, source,
  type, content, relevance) and asked to propose drivers, each with a
  list of supporting evidence_ids -- never a made-up count or a made-up
  confidence number. This script then:
    1. Drops any cited evidence_id that doesn't actually exist in the
       project's real evidence.json. A hallucinated citation is
       discarded, not trusted, no matter how plausible it reads.
    2. Computes evidence_count as the number of citations that survived
       step 1 -- never a number the model stated directly.
    3. Computes weight as the mean `relevance` of the surviving cited
       Evidence records. `relevance` is a real field already present on
       every Evidence record from collection time; it is not a
       confidence score invented by this call.
    4. Drops any driver with zero surviving citations entirely -- a
       driver with no real evidence behind it is never saved.
  The model's actual contribution is confined to what it's good at and
  what arithmetic can't replace: naming a driver, classifying its type,
  and writing a description -- never a number that ends up unexamined on
  a customer's dashboard. Every rejection is logged with its reason, not
  silently dropped.

Usage:
    # Free/local proving mode -- uses your logged-in Claude Code session, no API key:
    python -m scripts.extract_drivers --project ridge-wallet                  # dry run, prints only
    python -m scripts.extract_drivers --project ridge-wallet --save           # writes data/drivers.json

    # Production mode -- real Anthropic API, requires a funded ANTHROPIC_API_KEY:
    export ANTHROPIC_API_KEY=...
    python -m scripts.extract_drivers --project ridge-wallet --backend api --save
"""

import argparse
import hashlib
from datetime import datetime, timezone
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from api.contracts import Evidence
from api.intake import load_evidence, load_recommendation
from api.projects import resolve_project_paths
from intelligence.drivers import VALID_DRIVER_TYPES, save_extracted_drivers

DEFAULT_MODEL_BY_BACKEND = {
    # Sonnet 5 for both backends. Live A/B on real evidence (2026-09-22,
    # ridge-wallet): Haiku 4.5 found only 1 of 3 real driver themes (missed
    # the support-quality and pricing drivers entirely, produced a redundant
    # pair instead); Sonnet 5 found all 3, with materially better reasoning
    # in each description. Under --backend cli there's no per-token cost
    # difference between the two (it's the same flat subscription either
    # way), so there's no reason to trade quality for a savings that isn't
    # real -- only pick --model claude-haiku-4-5-20251001 explicitly if you
    # want faster/cheaper at the cost of missing real drivers.
    "cli": "claude-sonnet-5",
    "api": "claude-sonnet-5",
}
DEFAULT_BACKEND = os.environ.get("EXTRACTION_BACKEND", "cli")

EXTRACTION_TOOL = {
    "name": "submit_drivers",
    "description": (
        "Submit the causal driver decomposition extracted from the evidence provided. "
        "Every driver must cite the evidence_id values (verbatim, from the list you were "
        "given) that actually support it -- never invent an evidence_id, and never submit "
        "a driver with no supporting evidence."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "drivers": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {
                            "type": "string",
                            "description": (
                                "Short, specific driver name grounded in this product's actual "
                                "evidence -- not a generic category copied from another product."
                            ),
                        },
                        "type": {
                            "type": "string",
                            "enum": sorted(VALID_DRIVER_TYPES),
                            "description": (
                                "Two of these count AGAINST the recommendation. "
                                "demand_driver: brand-level, FOR -- increases willingness to "
                                "buy or switch. barrier_driver: brand-level, AGAINST -- "
                                "friction, price resistance, quality doubt, unmet expectation. "
                                "category_tailward: macro, FOR -- a trend independent of this "
                                "brand that helps. category_headwind: macro, AGAINST -- a trend "
                                "independent of this brand that hurts."
                            ),
                        },
                        "description": {
                            "type": "string",
                            "description": (
                                "1-2 sentences explaining the driver, grounded only in the "
                                "content of the cited evidence -- do not add outside claims."
                            ),
                        },
                        "supporting_evidence_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": (
                                "evidence_id values, copied verbatim from the provided list, "
                                "that support this driver. Must not be empty."
                            ),
                        },
                    },
                    "required": ["name", "type", "description", "supporting_evidence_ids"],
                },
            }
        },
        "required": ["drivers"],
    },
}


def _build_prompt(brand: str, category: str, action: str, evidence_list: list[Evidence]) -> str:
    lines = [
        f"Brand: {brand}",
        f"Category: {category}",
        f"Recommendation being evaluated: {action}",
        "",
        "Real, already-collected evidence records for this product "
        "(evidence_id | source | type | relevance | content):",
    ]
    for e in evidence_list:
        content = " ".join(e.content.split())
        lines.append(f"- {e.evidence_id} | {e.source} | {e.type} | relevance={e.relevance:.2f} | {content}")
    lines.append("")
    lines.append(
        "Read all of the evidence above and decompose it into causal drivers bearing on "
        "whether this recommendation would work for THIS product specifically -- not generic "
        "category advice. Every driver must be traceable to specific evidence_id values from "
        "the list above."
    )
    lines.append("")
    lines.append(
        "Driver types, two of which count AGAINST the recommendation:\n"
        "  demand_driver     - brand-level, FOR: increases willingness to buy or switch.\n"
        "  barrier_driver    - brand-level, AGAINST: friction, price resistance, quality\n"
        "                      doubt, unmet expectation, anything that would blunt the change.\n"
        "  category_tailward - macro, FOR: a trend independent of this brand that helps.\n"
        "  category_headwind - macro, AGAINST: a trend independent of this brand that hurts."
    )
    lines.append("")
    lines.append(
        "Before you decide, work the disconfirming side explicitly: what in this evidence "
        "suggests the recommendation would FAIL, underperform, or be the wrong priority? "
        "Complaints, mixed sentiment, unresolved friction and unfavourable comparisons are "
        "findings in their own right, not noise to be smoothed over -- a decomposition that "
        "reports only supportive drivers is less useful than one that names the risks, "
        "because the reader is deciding whether to spend money on this."
    )
    lines.append("")
    lines.append(
        "How to read the SAMPLING FRAME / PUBLISHED-REVIEW DISTRIBUTION / SAMPLE RETURNED "
        "lines on a record. These state only how the data was gathered and what it "
        "numerically contains; the judgements below are yours to apply, and are NOT "
        "claims made by the evidence:\n"
        "  - A sample whose returned reviews are ALL top-rated came from a feed that is\n"
        "    filtered or curated. Absence of criticism in it is not evidence that\n"
        "    customers have none, and must not be cited as support for a demand_driver.\n"
        "  - A published-review distribution counts REVIEWS, not customers. Only a small,\n"
        "    self-selected minority of buyers review anything and merchants can unpublish\n"
        "    reviews, so 'x% of published reviews are 3-star or below' does not mean 'x% of\n"
        "    customers are dissatisfied'. Do not restate it that way.\n"
        "  - Where no distribution is published, the direction of any selection bias is\n"
        "    unknown; treat that record as non-representative rather than assuming it is\n"
        "    balanced.\n"
        "  - A most-recent-first frame under-samples failures that only appear after long\n"
        "    ownership (durability, wear) and over-weights the current product revision."
    )
    lines.append("")
    lines.append(
        "Ground every driver in what the evidence actually says. If the evidence doesn't "
        "clearly support a driver, don't invent one to fill out the list -- fewer "
        "well-grounded drivers beat more speculative ones, in either direction."
    )
    return "\n".join(lines)


CLI_SYSTEM_PROMPT = (
    "You are a strict JSON-only data extraction engine. Respond with ONLY a single raw JSON "
    "object -- no markdown code fences, no commentary, nothing before or after it. The JSON "
    'must have exactly this shape: {"drivers": [{"name": "<string>", "type": "<one of '
    f"{sorted(VALID_DRIVER_TYPES)}>\", "
    '"description": "<string>", "supporting_evidence_ids": ["<string>", ...]}]}. '
    "Every supporting_evidence_ids value must be copied verbatim from the evidence_id values "
    "given in the user message -- never invent one. Never submit a driver with an empty "
    "citation list. If nothing in the evidence clearly supports a driver, return {\"drivers\": []}."
)


def _parse_json_result_text(text: str) -> Any:
    """Best-effort JSON parse of a chat-style model reply. Unlike the `api`
    backend's forced tool-use, a plain chat response has no hard schema
    guarantee -- models sometimes wrap JSON in a markdown fence despite being
    told not to, so strip one defensively before giving up."""
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def _call_cli_backend(prompt: str, model: str, timeout: int = 180,
                      system_prompt: Optional[str] = None) -> Any:
    """Shells out to the locally-authenticated `claude` CLI instead of the
    metered API. Returns an object shaped like an Anthropic SDK response
    (`.content` = list of blocks with `.type`/`.input`) so it can flow
    through the exact same parsing code in extract_drivers_live() as a real
    API response -- the grounding/validation logic never needs to know
    which backend produced it."""
    if model.startswith("-"):
        # `model` is operator-controlled today (a CLI flag, an env var, or a
        # hardcoded default) -- never end-user input -- but it lands in argv
        # right after a --model flag. A value starting with "-" could be
        # parsed by the claude CLI's own arg parser as a flag instead of a
        # plain value (e.g. model="--dangerously-skip-permissions"). Reject
        # it outright rather than relying on that always staying true.
        raise ValueError(f"model {model!r} looks like a CLI flag, not a model name -- refusing to pass it through")
    # Injectable so a sibling generator with a different output schema can
    # reuse this backend rather than duplicating the subprocess handling,
    # argv hardening and error paths. Defaults to the driver-extraction
    # prompt, so every existing caller is unaffected.
    system_prompt = system_prompt or CLI_SYSTEM_PROMPT
    try:
        proc = subprocess.run(
            [
                "claude", "-p", prompt,
                "--system-prompt", system_prompt,
                "--output-format", "json",
                "--model", model,
            ],
            capture_output=True, text=True, timeout=timeout, check=False,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(
            "the 'claude' CLI was not found on PATH -- --backend cli requires Claude Code to be "
            "installed and logged in on this machine (use --backend api with ANTHROPIC_API_KEY "
            "instead if that's not available here)"
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"claude CLI call timed out after {timeout}s") from exc

    if proc.returncode != 0:
        raise RuntimeError(f"claude CLI exited {proc.returncode}: {(proc.stderr or proc.stdout).strip()[:2000]}")

    try:
        envelope = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"claude CLI returned non-JSON envelope: {proc.stdout[:500]!r}") from exc

    if envelope.get("is_error"):
        raise RuntimeError(f"claude CLI reported an error: {envelope.get('result')!r}")

    parsed = _parse_json_result_text(envelope.get("result") or "")
    if parsed is None:
        raise RuntimeError(
            f"claude CLI's response wasn't parseable JSON, even after stripping markdown "
            f"fences: {(envelope.get('result') or '')[:500]!r}"
        )

    tool_use_block = SimpleNamespace(type="tool_use", input=parsed if isinstance(parsed, dict) else {})
    return SimpleNamespace(content=[tool_use_block])


class _CliBackendClient:
    """Stand-in for the Anthropic SDK client's `.messages.create(...)`
    interface, backed by the `claude` CLI instead of a direct API call. See
    _call_cli_backend for what actually happens."""

    class _Messages:
        def create(self, *, model: str, messages: list[dict[str, Any]], **_ignored: Any) -> Any:
            prompt = messages[0]["content"]
            return _call_cli_backend(prompt, model)

    @property
    def messages(self) -> "_CliBackendClient._Messages":
        return self._Messages()


def extract_drivers_live(
    brand: str,
    category: str,
    action: str,
    evidence_list: list[Evidence],
    model: Optional[str] = None,
    client: Optional[Any] = None,
    backend: str = DEFAULT_BACKEND,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Calls a live LLM (via `backend`) and returns (validated_drivers, rejected_candidates).

    validated_drivers is ready to hand to intelligence.drivers.save_extracted_drivers()
    unchanged. rejected_candidates records anything the model proposed that couldn't be
    grounded -- returned for logging/transparency, never silently discarded without a trace.

    `client` is injectable (an object exposing `.messages.create(...)` matching the
    Anthropic SDK's shape) so this function is testable without a real API key, real
    network access, or a real `claude` CLI install -- tests pass a stand-in client instead.
    When `client` is None, `backend` picks which real backend to construct: "cli" (default)
    shells out to the local `claude` CLI, "api" calls the metered Anthropic API and requires
    ANTHROPIC_API_KEY. `model` defaults per-backend (see DEFAULT_MODEL_BY_BACKEND) if not given.
    """
    if not evidence_list:
        return [], []

    if model is None:
        model = DEFAULT_MODEL_BY_BACKEND.get(backend, DEFAULT_MODEL_BY_BACKEND["api"])

    if client is None:
        if backend == "cli":
            client = _CliBackendClient()
        elif backend == "api":
            import anthropic
            client = anthropic.Anthropic()
        else:
            raise ValueError(f"unknown backend {backend!r} -- expected 'cli' or 'api'")

    real_ids = {e.evidence_id for e in evidence_list}
    relevance_by_id = {e.evidence_id: e.relevance for e in evidence_list}

    prompt = _build_prompt(brand, category, action, evidence_list)

    response = client.messages.create(
        model=model,
        max_tokens=4096,
        tools=[EXTRACTION_TOOL],
        tool_choice={"type": "tool", "name": "submit_drivers"},
        messages=[{"role": "user", "content": prompt}],
    )

    tool_use = next((b for b in response.content if getattr(b, "type", None) == "tool_use"), None)
    if tool_use is None:
        return [], [{"reasons": ["model response contained no tool_use block"]}]

    raw_drivers = tool_use.input.get("drivers") if isinstance(tool_use.input, dict) else None
    if not isinstance(raw_drivers, list):
        raw_drivers = []

    validated: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []

    for d in raw_drivers:
        if not isinstance(d, dict):
            rejected.append({"reasons": ["driver entry was not an object"], "raw": d})
            continue

        name = d.get("name", "")
        dtype = d.get("type", "")
        description = d.get("description", "")
        cited_raw = d.get("supporting_evidence_ids", [])
        cited = cited_raw if isinstance(cited_raw, list) else []

        # dict.fromkeys dedupes while preserving order: a model that cites the
        # same record twice would otherwise inflate evidence_count to 2 and
        # render "Evidence: 2 Signals" backed by one record -- and weight, as
        # the mean of one value repeated, would look untouched.
        valid_cited = list(dict.fromkeys(
            eid for eid in cited if isinstance(eid, str) and eid in real_ids
        ))
        hallucinated = [eid for eid in cited if eid not in valid_cited]

        reasons = []
        if not isinstance(name, str) or not name.strip():
            reasons.append("empty/invalid name")
        if not isinstance(dtype, str) or dtype not in VALID_DRIVER_TYPES:
            reasons.append(f"invalid type {dtype!r}")
        if not isinstance(description, str) or not description.strip():
            reasons.append("empty/invalid description")
        if not isinstance(cited_raw, list):
            reasons.append(f"supporting_evidence_ids was not a list (got {type(cited_raw).__name__}: {cited_raw!r})")
        elif not valid_cited:
            reasons.append("no surviving citations after dropping hallucinated evidence_ids")

        if reasons:
            rejected.append({
                "name": name,
                "type": dtype,
                "proposed_citations": cited,
                "hallucinated_citations": hallucinated,
                "reasons": reasons,
            })
            continue

        weight = round(sum(relevance_by_id[eid] for eid in valid_cited) / len(valid_cited), 3)
        validated.append({
            "name": name.strip(),
            "type": dtype,
            "description": description.strip(),
            # The surviving ids themselves, not just how many. Without these,
            # the dashboard's "Evidence: N Signals" is a number no one can
            # trace back to a source -- which is the bar AGENTS.md rule 2 and
            # spec Gate 5 actually set. evidence_count stays as the
            # already-frozen field name the pipeline reads.
            "evidence_ids": valid_cited,
            "evidence_count": len(valid_cited),
            "weight": weight,
        })
        if hallucinated:
            rejected.append({
                "name": name,
                "note": "driver kept, but some cited evidence_ids were hallucinated and dropped",
                "hallucinated_citations": hallucinated,
                "surviving_citations": valid_cited,
            })

    return validated, rejected


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project", required=True, help="project slug, e.g. ridge-wallet")
    parser.add_argument(
        "--backend", choices=["cli", "api"], default=DEFAULT_BACKEND,
        help=(
            "'cli' (default): free, uses your logged-in Claude Code session, no API key. "
            "'api': the metered Anthropic API, requires a funded ANTHROPIC_API_KEY. "
            f"Override the default via the EXTRACTION_BACKEND env var (currently {DEFAULT_BACKEND!r})."
        ),
    )
    parser.add_argument(
        "--model", default=os.environ.get("EXTRACTION_MODEL"),
        help="defaults per-backend if omitted (see DEFAULT_MODEL_BY_BACKEND)",
    )
    parser.add_argument("--save", action="store_true", help="write data/drivers.json (default: dry run, print only)")
    args = parser.parse_args()

    model = args.model or DEFAULT_MODEL_BY_BACKEND[args.backend]

    if args.backend == "api" and not os.environ.get("ANTHROPIC_API_KEY"):
        print(
            "ERROR: --backend api requires ANTHROPIC_API_KEY, which is not set. This makes a "
            "real metered API call and will not run without real credentials -- there is no "
            "offline/fake fallback by design (see AGENTS.md rule 2, no imputed values). Use "
            "--backend cli instead to run for free against your logged-in Claude Code session.",
            file=sys.stderr,
        )
        sys.exit(1)

    paths = resolve_project_paths(args.project, root_dir=ROOT)
    if not paths["evidence_file"].exists():
        print(f"ERROR: no evidence file at {paths['evidence_file']} for project {args.project!r}", file=sys.stderr)
        sys.exit(1)

    evidence_list = load_evidence(paths["evidence_file"])
    if not evidence_list:
        print(f"No evidence collected yet for project {args.project!r} -- nothing to extract.")
        return

    brand, category, action = args.project, "", ""
    if paths["input_file"].exists():
        rec = load_recommendation(paths["input_file"])
        brand, category, action = rec.brand, rec.category, rec.action

    print(
        f"Extracting drivers for {args.project!r} ({brand}, {category}) from "
        f"{len(evidence_list)} evidence records using {model} via --backend {args.backend}..."
    )

    try:
        validated, rejected = extract_drivers_live(
            brand, category, action, evidence_list, model=model, backend=args.backend,
        )
    except Exception as exc:  # anthropic.APIError, claude CLI failure, auth failures, etc.
        print(f"ERROR: live extraction call failed: {exc}", file=sys.stderr)
        sys.exit(1)

    print(f"\n{len(validated)} driver(s) grounded and kept:")
    for d in validated:
        print(f"  - [{d['type']}] {d['name']} (evidence_count={d['evidence_count']}, weight={d['weight']})")
        print(f"    {d['description']}")

    if rejected:
        print(f"\n{len(rejected)} candidate(s) flagged during grounding:")
        for r in rejected:
            print(f"  - {r}")

    log_path = paths["data_dir"] / "drivers_extraction_log.json"
    # Fingerprint WHICH evidence this extraction saw, not just how much.
    # Without it nothing can detect that drivers.json is stale relative to
    # evidence.json -- which already happened: an extraction was shipped
    # that predated the evidence it claimed to describe, and the only way
    # anyone noticed was comparing file mtimes by hand.
    evidence_fingerprint = hashlib.sha256(
        "\n".join(f"{e.evidence_id}:{hashlib.sha256(e.content.encode()).hexdigest()}"
                  for e in sorted(evidence_list, key=lambda e: e.evidence_id)).encode()
    ).hexdigest()

    log_entry = {
        "project": args.project,
        "extracted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "backend": args.backend,
        "model": model,
        "evidence_considered": len(evidence_list),
        "evidence_ids": sorted(e.evidence_id for e in evidence_list),
        "evidence_fingerprint": evidence_fingerprint,
        "drivers_kept": validated,
        "candidates_rejected_or_adjusted": rejected,
    }

    if not args.save:
        print("\nDry run -- not saving. Pass --save to write data/drivers.json and the extraction log.")
        return

    paths["data_dir"].mkdir(parents=True, exist_ok=True)
    log_tmp = log_path.with_suffix(".tmp")
    log_tmp.write_text(json.dumps(log_entry, indent=2))
    log_tmp.replace(log_path)

    if not validated:
        print(
            "\nNo groundable drivers -- data/drivers.json NOT written. The pipeline will fall "
            "back to keyword matching, which is the correct behavior for a project with no "
            "drivers.json."
        )
        return

    save_extracted_drivers(validated, paths["drivers_file"])
    print(f"\nSaved {len(validated)} driver(s) to {paths['drivers_file']}")
    print(f"Extraction log written to {log_path}")


if __name__ == "__main__":
    main()
