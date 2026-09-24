"""Generate candidate growth recommendations FROM competitor evidence.

WHY THIS EXISTS
---------------
Until now the recommendation was an INPUT, not an output. A project's
`fixtures/mock_input.json` carried a hand-written `action` (ridge-wallet's
was typed by an agent), and the whole analysis pipeline existed to judge
whether the evidence supported that pre-supplied hypothesis. Worse, a
brand-new customer project was scaffolded with the placeholder
`"Evaluate growth opportunities for {brand}"` -- so the simulation,
confidence rules and provenance machinery all ran against a sentence that
is not a testable action at all.

That makes the product a hypothesis VALIDATOR: tell us your idea and we
will tell you whether the data backs it. What it needs to be is a
recommendation GENERATOR: look at what competitors are doing, find what is
working for them and where the client differs, and say what the client
should actually do.

This script is the missing step. It reads the project's real evidence and
its extracted drivers and proposes concrete, testable actions grounded in
specific competitor findings. It deliberately does NOT score them --
ranking and confidence come from running each candidate through the
existing simulation pipeline (see `/recommendations` in api/main.py), so a
generated action is held to exactly the same evidentiary standard as a
hand-written one.

ANTI-FABRICATION (AGENTS.md rule 2)
-----------------------------------
Identical grounding discipline to scripts/extract_drivers.py, because a
recommendation is a stronger claim than a driver and deserves at least as
much scepticism:
  1. Every candidate must cite evidence_id values that really exist in the
     project's evidence.json. Hallucinated citations are dropped.
  2. A candidate left with zero surviving citations is dropped entirely --
     never softened, never kept with a caveat.
  3. `evidence_count` and `confidence_basis` are computed here from the
     surviving citations' real `relevance` values. The model is never
     asked for, and never trusted with, a number.
  4. The model's contribution is confined to language: naming an action,
     explaining the mechanism, and pointing at which competitor behaviour
     motivates it.

Lives in scripts/ because it makes an LLM call. api/ and intelligence/
stay 100% offline at request time (AGENTS.md rule 3/4).

Usage:
    python -m scripts.generate_recommendations --project ridge-wallet
    python -m scripts.generate_recommendations --project ridge-wallet --save
"""

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from api.contracts import Evidence
from api.intake import load_evidence, load_recommendation
from api.peers import load_peer_config
from api.projects import resolve_project_paths
from scripts.extract_drivers import (
    DEFAULT_BACKEND,
    DEFAULT_MODEL_BY_BACKEND,
    _call_cli_backend,
)

MAX_RECOMMENDATIONS = 4

CLI_SYSTEM_PROMPT = (
    "You are a strict JSON-only data extraction engine. Respond with ONLY a single raw "
    "JSON object -- no markdown fences, no commentary. The JSON must have exactly this "
    'shape: {"recommendations": [{"action": "<string>", "rationale": "<string>", '
    '"competitor_basis": "<string>", "mechanism": "<string>", '
    '"supporting_evidence_ids": ["<string>", ...]}]}. '
    "Every supporting_evidence_ids value must be copied verbatim from the evidence_id "
    "values given in the user message -- never invent one. Never return a recommendation "
    'with an empty citation list. If the evidence supports none, return {"recommendations": []}.'
)


def _build_prompt(
    brand: str,
    category: str,
    evidence_list: list[Evidence],
    drivers: list[dict],
    peers: list[str],
) -> str:
    lines = [
        f"Client brand: {brand}",
        f"Category: {category}",
        f"Confirmed competitors: {', '.join(peers) if peers else 'none confirmed yet'}",
        "",
        "Real collected evidence (evidence_id | source | relevance | content):",
    ]
    for e in evidence_list:
        lines.append(
            f"- {e.evidence_id} | {e.source} | relevance={e.relevance:.2f} | "
            f"{' '.join(e.content.split())}"
        )

    if drivers:
        lines.append("")
        lines.append("Causal drivers already extracted from that evidence:")
        for d in drivers:
            lines.append(
                f"- [{d.get('type')}] {d.get('name')} (weight {d.get('weight')}, "
                f"cites {', '.join(d.get('evidence_ids') or []) or 'n/a'}): {d.get('description')}"
            )

    lines += [
        "",
        f"Propose up to {MAX_RECOMMENDATIONS} SPECIFIC, TESTABLE actions {brand} could take to grow, "
        "each derived from what this evidence shows about the competitive field.",
        "",
        "What makes a usable recommendation here:",
        "  - It names something the CLIENT should do, concretely enough to start next week.",
        "    'Improve messaging' is useless. 'Lead with the lifetime-warranty claim on the",
        "    product page, the way Trayvax and Dango already do' is usable.",
        "  - It is motivated by an observed COMPETITOR behaviour or an observed gap between",
        "    the client and its peers -- what peers are doing that the client is not, where",
        "    peers are priced differently, what peers' customers praise that the client's do",
        "    not mention. Put that observation in `competitor_basis`.",
        "  - `mechanism` says HOW it is supposed to drive growth, in one sentence.",
        "  - Every claim traces to cited evidence_ids. Do not import outside knowledge about",
        "    these brands, the category, or general marketing practice.",
        "",
        "Read the SAMPLING FRAME / PUBLISHED-REVIEW DISTRIBUTION / SAMPLE RETURNED lines on a",
        "record before relying on it. They state only how data was gathered and what it",
        "numerically contains; the judgements are yours:",
        "  - A sample whose returned reviews are ALL top-rated came from a curated or filtered",
        "    feed. Absence of criticism in it is not evidence that customers have none.",
        "  - A published-review distribution counts REVIEWS, not customers. Only a small,",
        "    self-selected minority of buyers review anything, so 'x% of published reviews are",
        "    3-star or below' does not mean 'x% of customers are dissatisfied'.",
        "",
        "Do NOT pad the list. A recommendation the evidence cannot support is worse than a",
        "short list -- the reader is deciding where to spend money. If the evidence only",
        "supports one action, return one.",
    ]
    return "\n".join(lines)


def _ground(raw: Any, evidence_list: list[Evidence]) -> tuple[list[dict], list[dict]]:
    """Keep only recommendations whose citations are real. Same contract as
    extract_drivers' grounding: numbers are computed here, never taken from
    the model."""
    real_ids = {e.evidence_id for e in evidence_list}
    relevance_by_id = {e.evidence_id: e.relevance for e in evidence_list}

    candidates = raw.get("recommendations", []) if isinstance(raw, dict) else []
    kept, rejected = [], []

    for c in candidates if isinstance(candidates, list) else []:
        if not isinstance(c, dict):
            rejected.append({"raw": c, "reasons": ["not a JSON object"]})
            continue

        action = c.get("action")
        reasons = []
        if not isinstance(action, str) or not action.strip():
            reasons.append("missing or empty action")

        cited_raw = c.get("supporting_evidence_ids", [])
        cited = cited_raw if isinstance(cited_raw, list) else []
        valid = list(dict.fromkeys(e for e in cited if isinstance(e, str) and e in real_ids))
        hallucinated = [e for e in cited if e not in valid]

        if not isinstance(cited_raw, list):
            reasons.append(f"supporting_evidence_ids was not a list ({type(cited_raw).__name__})")
        elif not valid:
            reasons.append("no surviving citations after dropping hallucinated evidence_ids")

        if reasons:
            rejected.append({
                "action": action,
                "proposed_citations": cited,
                "reasons": reasons,
            })
            continue

        kept.append({
            "action": action.strip(),
            "rationale": str(c.get("rationale", "")).strip(),
            "competitor_basis": str(c.get("competitor_basis", "")).strip(),
            "mechanism": str(c.get("mechanism", "")).strip(),
            "evidence_ids": valid,
            "evidence_count": len(valid),
            # Mean relevance of the records actually cited -- a real field
            # from collection time, not a confidence the model asserted.
            "confidence_basis": round(sum(relevance_by_id[e] for e in valid) / len(valid), 3),
        })
        if hallucinated:
            rejected.append({
                "action": action,
                "note": "recommendation kept, but some cited evidence_ids were hallucinated and dropped",
                "hallucinated_citations": hallucinated,
                "surviving_citations": valid,
            })

    return kept[:MAX_RECOMMENDATIONS], rejected


def generate_recommendations_live(
    brand: str,
    category: str,
    evidence_list: list[Evidence],
    drivers: list[dict],
    peers: list[str],
    model: Optional[str] = None,
    client: Any = None,
    backend: str = DEFAULT_BACKEND,
) -> tuple[list[dict], list[dict]]:
    if not evidence_list:
        return [], [{"reasons": ["no evidence records for this project"]}]

    backend_model = model or DEFAULT_MODEL_BY_BACKEND[backend]
    prompt = _build_prompt(brand, category, evidence_list, drivers, peers)

    if client is not None:
        # Injectable for tests: anything exposing .messages.create(...) and
        # returning an SDK-shaped response works, same contract the driver
        # extractor uses.
        response = client.messages.create(
            model=backend_model, messages=[{"role": "user", "content": prompt}]
        )
    elif backend == "cli":
        response = _call_cli_backend(prompt, backend_model, system_prompt=CLI_SYSTEM_PROMPT)
    else:
        raise ValueError(
            f"backend {backend!r}: pass an injectable client, or use --backend cli"
        )

    blocks = [b for b in getattr(response, "content", []) if getattr(b, "type", None) == "tool_use"]
    if not blocks:
        return [], [{"reasons": ["model response contained no structured JSON block"]}]
    return _ground(blocks[0].input, evidence_list)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project", required=True)
    parser.add_argument("--backend", choices=["cli", "api"], default=DEFAULT_BACKEND)
    parser.add_argument("--model", default=None)
    parser.add_argument("--save", action="store_true", help="write data/recommendations.json")
    args = parser.parse_args()

    paths = resolve_project_paths(args.project, root_dir=ROOT)
    rec = load_recommendation(paths["input_file"])
    evidence = load_evidence(paths["evidence_file"])

    drivers_path = paths["drivers_file"]
    drivers = json.loads(drivers_path.read_text()) if drivers_path.exists() else []

    peer_path = paths["fixtures_dir"] / "peer_config.json"
    peers = [p.competitor for p in load_peer_config(peer_path).peers] if peer_path.exists() else []

    model = args.model or DEFAULT_MODEL_BY_BACKEND[args.backend]
    print(
        f"Generating recommendations for {args.project!r} ({rec.brand}, {rec.category}) "
        f"from {len(evidence)} evidence records and {len(drivers)} drivers "
        f"using {model} via --backend {args.backend}..."
    )

    kept, rejected = generate_recommendations_live(
        brand=rec.brand,
        category=rec.category,
        evidence_list=evidence,
        drivers=drivers,
        peers=peers,
        backend=args.backend,
        model=model,
    )

    print(f"\n{len(kept)} recommendation(s) grounded and kept:")
    for r in kept:
        print(f"  - {r['action']}")
        print(f"      basis      : {r['competitor_basis'][:150]}")
        print(f"      mechanism  : {r['mechanism'][:150]}")
        print(f"      cites      : {r['evidence_ids']} (confidence_basis={r['confidence_basis']})")
    if rejected:
        print(f"\n{len(rejected)} rejected/adjusted:")
        for r in rejected:
            print(f"  - {r}")

    if not args.save:
        print("\nDry run -- not saving. Pass --save to write data/recommendations.json.")
        return

    fingerprint = hashlib.sha256(
        "\n".join(
            f"{e.evidence_id}:{hashlib.sha256(e.content.encode()).hexdigest()}"
            for e in sorted(evidence, key=lambda e: e.evidence_id)
        ).encode()
    ).hexdigest()

    payload = {
        "project": args.project,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "backend": args.backend,
        "model": model,
        "evidence_considered": len(evidence),
        "evidence_fingerprint": fingerprint,
        "recommendations": kept,
        "rejected_or_adjusted": rejected,
    }
    paths["data_dir"].mkdir(parents=True, exist_ok=True)
    out = paths["data_dir"] / "recommendations.json"
    out.write_text(json.dumps(payload, indent=2))
    print(f"\nSaved {len(kept)} recommendation(s) to {out}")


if __name__ == "__main__":
    main()
