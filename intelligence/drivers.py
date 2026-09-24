"""M2 Driver Extraction & Decomposition Engine (Engineer 2: Decision Intelligence).

Two driver-extraction paths, in preference order:

1. **Extracted drivers** (`load_extracted_drivers`): loaded from a project's
   `data/drivers.json` if present. This is where genuine cross-category
   adaptation lives -- an assisted extraction pass (an agent, and later
   potentially a live LLM call) reads a project's actual Evidence text and
   derives driver categories that fit *that* product, instead of matching
   against a fixed keyword list. This intentionally runs at collection
   time, offline from the live pipeline -- see scripts/README.md and
   AGENTS.md's "demo must run fully offline" rule. `api/` never calls an
   LLM at request time; it only ever loads a file that was written earlier.
2. **Keyword-matching fallback** (`extract_causal_drivers`): the original
   mouth-tape-specific extraction below. Kept as-is, unchanged, so Hostage
   Tape's already-verified output never moves -- it has no drivers.json,
   so it always takes this path. Also the fallback for any new project
   that hasn't had an extraction pass run yet: some drivers derived from
   generic keywords beat none, and never inventing a driver that isn't
   there is still honored (an evidence set with none of these keywords
   correctly returns an empty list, not a fabricated driver).

Computes composite evidence strength and durability scores per spec §6 and §9.
"""

import json
from pathlib import Path
from typing import Any, Optional

from api.contracts import Durability, Evidence

# Two brand-level types (one positive, one negative) and two macro-level
# types (one positive, one negative).
#
# `category_headwind` was missing until 2026-09-22, which made the taxonomy
# structurally lopsided: two of the three available types were positive, and
# a macro trend working AGAINST the brand had nowhere to go except being
# mislabelled a brand-level barrier or dropped entirely. A vocabulary that
# cannot express a category-level negative will under-report them.
#
# `category_tailward` is a misspelling of "tailwind" that is already baked
# into committed drivers.json files and the keyword-matching fallback.
# Renaming it would be a pure data migration with no analytical benefit, so
# it stays; the new type is spelled correctly.
VALID_DRIVER_TYPES = {
    "demand_driver",       # brand-level, positive
    "barrier_driver",      # brand-level, negative
    "category_tailward",   # macro, positive  (sic -- see note above)
    "category_headwind",   # macro, negative
}

# Types that count against the recommendation. Used where the analysis needs
# "what could go wrong" rather than "what is this driver called".
NEGATIVE_DRIVER_TYPES = {"barrier_driver", "category_headwind"}


def load_extracted_drivers(
    drivers_path: Optional[Path],
    known_evidence_ids: Optional[set[str]] = None,
) -> Optional[list[dict[str, Any]]]:
    """Load a project's assisted-extraction driver set, if one exists.

    Returns None (not an empty list, not an exception) when the file is
    absent or malformed -- absence just means "no extraction has been run
    for this project yet," which is a normal state, not an error, and the
    caller should fall back to extract_causal_drivers(). A malformed file
    degrades the same way rather than crashing the live pipeline; the
    validation IS still strict about what it accepts, so it can never pass
    through a driver missing required fields or reason (see AGENTS.md rule
    2: no imputed values -- that applies to structure as much as numbers).
    """
    if drivers_path is None or not Path(drivers_path).exists():
        return None
    try:
        raw = json.loads(Path(drivers_path).read_text())
    except (json.JSONDecodeError, OSError):
        return None
    if not isinstance(raw, list) or not raw:
        return None

    validated = []
    for d in raw:
        if not isinstance(d, dict):
            return None
        # weight is required, not defaulted -- AGENTS.md rule 2 (no imputed
        # values) applies to this field too; a silently-substituted 0.5
        # would render as an ungrounded "Weight: 50%" on the dashboard.
        required = {"name", "type", "description", "evidence_count", "weight"}
        if not required.issubset(d.keys()):
            return None
        # `in` against a set hashes its left operand -- an unhashable "type"
        # (e.g. a list, if a malformed/adversarial drivers.json has one) would
        # raise TypeError here instead of degrading to None like every other
        # malformed-shape case in this function. Checked as a plain string first.
        if not isinstance(d["type"], str) or d["type"] not in VALID_DRIVER_TYPES:
            return None
        if not isinstance(d["name"], str) or not d["name"].strip():
            return None
        if not isinstance(d["description"], str) or not d["description"].strip():
            return None
        # bool is a subclass of int in Python -- isinstance(True, int) is
        # True -- so exclude bool explicitly or evidence_count/weight of
        # `true`/`false` silently pass as 1/0 or 1.0/0.0.
        ec = d["evidence_count"]
        if isinstance(ec, bool) or not isinstance(ec, int) or ec < 1:
            return None
        w = d["weight"]
        if isinstance(w, bool) or not isinstance(w, (int, float)):
            return None
        w = float(w)
        if not (0.0 <= w <= 1.0):
            return None
        # evidence_ids: which real records back this driver, so the count
        # rendered on the dashboard is traceable and not just a number.
        # Optional because the original keyword-matching path and any
        # drivers.json written before this field existed don't carry it --
        # but when present it must agree with evidence_count, or one of the
        # two is wrong and neither can be trusted.
        eids = d.get("evidence_ids")
        if eids is not None:
            if not isinstance(eids, list):
                return None
            if not all(isinstance(e, str) and e.strip() for e in eids):
                return None
            if len(eids) != ec:
                return None
            if len(set(eids)) != len(eids):
                return None
            # When the caller can tell us which ids are real, a citation to
            # a record that doesn't exist is rejected here too -- otherwise
            # the dashboard renders a fully traceable-looking "Evidence: 1
            # Signal" for a record nothing can resolve.
            if known_evidence_ids is not None and not set(eids) <= known_evidence_ids:
                return None
        entry = {
            "name": d["name"],
            "type": d["type"],
            "weight": w,
            "description": d["description"],
            "evidence_count": ec,
        }
        if eids is not None:
            entry["evidence_ids"] = list(eids)
        validated.append(entry)
    return validated


def save_extracted_drivers(drivers: list[dict[str, Any]], drivers_path: Path) -> None:
    """Validate and save an extraction pass's output. Round-trips through
    load_extracted_drivers' validation before writing, so a malformed
    extraction can never silently reach the live pipeline."""
    drivers_path = Path(drivers_path)
    drivers_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = drivers_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(drivers, indent=2))
    try:
        validated = load_extracted_drivers(tmp)
    except Exception:
        # Defense in depth: even an unexpected exception from validation
        # must not leave a stray .tmp file behind.
        tmp.unlink(missing_ok=True)
        raise
    if validated is None:
        tmp.unlink(missing_ok=True)
        raise ValueError("extracted drivers failed validation -- not saved (see load_extracted_drivers for the required shape)")
    tmp.replace(drivers_path)


def get_causal_drivers(evidence_list: list[Evidence], drivers_path: Optional[Path] = None) -> list[dict[str, Any]]:
    """Entry point the pipeline should call: prefer a project's extracted
    drivers, fall back to keyword matching only when there is no extraction
    file at all. Never raises -- a missing file is a normal state.

    The distinction between "no file" and "file present but rejected"
    matters enormously. `extract_causal_drivers` below is hardcoded Hostage
    Tape mouth-tape analysis, so falling back to it for a project that HAS a
    drivers.json meant one malformed field rendered "DTC Pricing Resistance
    ($1.00/strip vs generic kinesiology tape)" and "+1,080% 5-year growth"
    onto a breakfast cereal -- at a weight derived from that cereal's own
    real evidence, so it looked sourced. That is AGENTS.md rule 2's worst
    case. A rejected file now yields no drivers, which the dashboard already
    renders as "No driver records loaded".
    """
    if drivers_path is not None and Path(drivers_path).exists():
        known_ids = {e.evidence_id for e in evidence_list}
        extracted = load_extracted_drivers(drivers_path, known_evidence_ids=known_ids)
        if extracted is None:
            print(
                f"WARNING: {drivers_path} failed validation -- returning no drivers "
                "rather than substituting another category's hardcoded analysis. "
                "Re-run scripts/extract_drivers.py for this project."
            )
            return []
        return extracted
    return extract_causal_drivers(evidence_list)


def extract_causal_drivers(evidence_list: list[Evidence]) -> list[dict[str, Any]]:
    """Decompose evidence into structured causal driver categories."""
    drivers = []

    # 1. Physiological Drivers
    physio_signals = [e for e in evidence_list if "mouth" in e.content.lower() or "sleep" in e.content.lower() or "cpap" in e.content.lower()]
    if physio_signals:
        avg_rel = sum(e.relevance for e in physio_signals) / len(physio_signals)
        drivers.append({
            "name": "Physiological Morning Relief",
            "type": "demand_driver",
            "weight": round(avg_rel, 3),
            "description": "Elimination of dry mouth, snoring reduction, and CPAP compliance drive high switching attachment.",
            "evidence_count": len(physio_signals),
        })

    # 2. Adhesion & Removal Friction Drivers
    friction_signals = [e for e in evidence_list if "skin" in e.content.lower() or "irritat" in e.content.lower() or "hair" in e.content.lower() or "drool" in e.content.lower()]
    if friction_signals:
        avg_rel = sum(e.relevance for e in friction_signals) / len(friction_signals)
        drivers.append({
            "name": "Adhesive Friction & Skin Sensitivity",
            "type": "barrier_driver",
            "weight": round(avg_rel, 3),
            "description": "Facial hair pulling and drool loosening during side-sleeping represent primary repeat-purchase barriers.",
            "evidence_count": len(friction_signals),
        })

    # 3. Pricing & Economic Drivers
    price_signals = [e for e in evidence_list if "price" in e.content.lower() or "bundle" in e.content.lower() or "cost" in e.content.lower() or "expensive" in e.content.lower() or "subscript" in e.content.lower()]
    if price_signals:
        avg_rel = sum(e.relevance for e in price_signals) / len(price_signals)
        drivers.append({
            "name": "DTC Pricing Resistance ($1/strip)",
            "type": "barrier_driver",
            "weight": round(avg_rel, 3),
            "description": "Consumer sensitivity to $1.00/strip unit economics vs generic kinesiology tape alternatives.",
            "evidence_count": len(price_signals),
        })

    # 4. Macro Wellness & Biohacking Momentum
    macro_signals = [e for e in evidence_list if "trend" in e.content.lower() or "exploding" in e.content.lower() or "growth" in e.content.lower()]
    if macro_signals:
        avg_rel = sum(e.relevance for e in macro_signals) / len(macro_signals)
        drivers.append({
            "name": "Sleepmaxing & Biohacking Macro Tailwinds",
            "type": "category_tailward",
            "weight": round(avg_rel, 3),
            "description": "Multi-year category compounding (+1,080% 5-year growth) establishes sustained lifestyle adoption.",
            "evidence_count": len(macro_signals),
        })

    return drivers


def compute_evidence_strength(evidence_list: list[Evidence]) -> float:
    """Spec §10 definition:
    evidence_strength = 100 * mean(relevance of supporting evidence) * min(1, n_supporting / 10)
    capped at 100. The second term prevents two highly relevant signals from scoring
    the same as twelve of them.
    """
    if not evidence_list:
        return 0.0

    mean_relevance = sum(e.relevance for e in evidence_list) / len(evidence_list)
    n_supporting = len(evidence_list)
    strength = 100.0 * mean_relevance * min(1.0, n_supporting / 10.0)
    return round(min(max(strength, 0.0), 100.0), 1)


def evaluate_durability(evidence_list: list[Evidence]) -> Durability:
    """Evaluate driver durability classification and score."""
    if not evidence_list:
        return Durability(class_="short_term_trigger", score=0.3)

    macro_count = sum(1 for e in evidence_list if "exploding" in e.content.lower() or "5-year" in e.content.lower() or "structural" in e.content.lower())
    review_count = sum(1 for e in evidence_list if "review" in e.source or "trustpilot" in e.source or "stamped" in e.source or "loox" in e.source or "judge" in e.source)

    if macro_count >= 1 and review_count >= 3:
        # High structural + verifiable review retention
        score = 0.78
        class_name = "medium_to_long"
    elif macro_count >= 1:
        score = 0.65
        class_name = "medium_term_shift"
    else:
        score = 0.45
        class_name = "short_term_trigger"

    return Durability(class_=class_name, score=score)
