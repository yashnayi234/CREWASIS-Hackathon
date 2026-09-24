"""Inter-rater reliability for LLM driver extraction.

WHY THIS EXISTS
---------------
Driver extraction is a single non-deterministic LLM pass with no seed and no
temperature control, and its output feeds numbers a customer reads. A single
run therefore tells you what the model said ONCE, not what the evidence
supports -- and the difference is not academic. This repo watched
`barrier_driver` counts drift 2 -> 2 -> 1 -> 1 -> 0 across successive runs
and initially attributed it to a data change, when re-running the same input
would have shown how much of that was ordinary run-to-run variance. That
attribution error is exactly what this script exists to prevent.

The standard research move is to treat each run as an independent rater and
measure agreement. Perfect agreement is not the goal: an extraction that
varies wildly on fixed input is reporting noise, while one that reproduces
its main findings is reporting something the evidence actually carries.

WHAT IS MEASURED
----------------
Driver NAMES are free text and will never match exactly across runs, so
string equality would understate agreement badly. Two things that do compare
meaningfully:

  1. Evidence-citation stability. Which evidence_ids get cited, and how
     often across runs. Same evidence cited every time means the runs are
     finding the same thing in the corpus even when they word it
     differently.
  2. Type-composition stability. How often each driver type appears. This
     is the measure that would have caught the barrier drift directly.

Both are reported per run and aggregated, with a stability score per item
(runs containing it / total runs). Items below `--flag-below` are called out
as unreliable.

This never writes drivers.json -- it is a measurement pass, not a
collection pass.

Usage:
    python -m scripts.extraction_stability --project ridge-wallet --runs 5
    python -m scripts.extraction_stability --project ridge-wallet --runs 5 \
        --compare-evidence path/to/old_evidence.json
"""

import argparse
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from api.intake import load_evidence, load_recommendation
from api.projects import resolve_project_paths
from scripts.extract_drivers import DEFAULT_BACKEND, DEFAULT_MODEL_BY_BACKEND, extract_drivers_live


def run_once(project: str, backend: str, model: str, evidence_path: Path | None = None) -> list[dict]:
    paths = resolve_project_paths(project, root_dir=ROOT)
    rec = load_recommendation(paths["input_file"])
    evidence = load_evidence(evidence_path or paths["evidence_file"])
    drivers, _ = extract_drivers_live(
        brand=rec.brand,
        category=rec.category,
        action=rec.action,
        evidence_list=evidence,
        backend=backend,
        model=model,
    )
    return drivers


def summarise(runs: list[list[dict]]) -> dict:
    n = len(runs)
    type_runs = Counter()
    cite_runs = Counter()
    for drivers in runs:
        for t in {d.get("type") for d in drivers}:
            type_runs[t] += 1
        for eid in {e for d in drivers for e in (d.get("evidence_ids") or [])}:
            cite_runs[eid] += 1

    counts = [len(d) for d in runs]
    return {
        "runs": n,
        "driver_count": {
            "per_run": counts,
            "mean": round(statistics.mean(counts), 2) if counts else 0,
            "stdev": round(statistics.stdev(counts), 2) if len(counts) > 1 else 0.0,
        },
        "type_stability": {t: round(c / n, 2) for t, c in sorted(type_runs.items())},
        "citation_stability": {e: round(c / n, 2) for e, c in sorted(cite_runs.items())},
    }


def _print_summary(label: str, s: dict, flag_below: float) -> None:
    dc = s["driver_count"]
    print(f"\n{label}")
    print(f"  driver count per run : {dc['per_run']}  (mean {dc['mean']}, sd {dc['stdev']})")
    print("  type appears in:")
    for t, frac in s["type_stability"].items():
        mark = "  <-- UNSTABLE" if frac < flag_below else ""
        print(f"    {frac:>5.0%}  {t}{mark}")
    print("  evidence cited in:")
    for e, frac in s["citation_stability"].items():
        mark = "  <-- UNSTABLE" if frac < flag_below else ""
        print(f"    {frac:>5.0%}  {e}{mark}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project", required=True)
    parser.add_argument("--runs", type=int, default=5, help="independent extraction passes (default 5)")
    parser.add_argument("--backend", choices=["cli", "api"], default=DEFAULT_BACKEND)
    parser.add_argument("--model", default=None)
    parser.add_argument(
        "--flag-below", type=float, default=0.6,
        help="stability fraction under which an item is reported unreliable (default 0.6)",
    )
    parser.add_argument(
        "--compare-evidence", default=None,
        help=(
            "path to an ALTERNATIVE evidence.json. Runs the same number of passes against "
            "it as well, so a change in extraction output can be attributed to the evidence "
            "rather than to run-to-run variance -- the controlled A/B this repo needed and "
            "did not have."
        ),
    )
    parser.add_argument("--save", action="store_true", help="write data/extraction_stability.json")
    args = parser.parse_args()

    model = args.model or DEFAULT_MODEL_BY_BACKEND[args.backend]
    print(f"Measuring extraction stability for {args.project!r}: "
          f"{args.runs} runs via --backend {args.backend} ({model})")

    current = []
    for i in range(args.runs):
        drivers = run_once(args.project, args.backend, model)
        types = Counter(d.get("type") for d in drivers)
        print(f"  run {i + 1}/{args.runs}: {len(drivers)} drivers {dict(types)}")
        current.append(drivers)

    report = {"project": args.project, "backend": args.backend, "model": model,
              "current_evidence": summarise(current)}
    _print_summary("CURRENT EVIDENCE", report["current_evidence"], args.flag_below)

    if args.compare_evidence:
        alt_path = Path(args.compare_evidence)
        print(f"\nComparison arm: {alt_path}")
        alt = []
        for i in range(args.runs):
            drivers = run_once(args.project, args.backend, model, evidence_path=alt_path)
            types = Counter(d.get("type") for d in drivers)
            print(f"  run {i + 1}/{args.runs}: {len(drivers)} drivers {dict(types)}")
            alt.append(drivers)
        report["comparison_evidence"] = {"path": str(alt_path), **summarise(alt)}
        _print_summary("COMPARISON EVIDENCE", report["comparison_evidence"], args.flag_below)

        a = report["current_evidence"]["type_stability"]
        b = report["comparison_evidence"]["type_stability"]
        print("\nATTRIBUTION (how often each type appeared, current vs comparison):")
        for t in sorted(set(a) | set(b)):
            print(f"    {t:<18} {a.get(t, 0.0):>5.0%}  vs  {b.get(t, 0.0):>5.0%}")
        print("  A difference here is attributable to the evidence; a difference WITHIN "
              "either arm across runs is variance, not signal.")

    if args.save:
        paths = resolve_project_paths(args.project, root_dir=ROOT)
        paths["data_dir"].mkdir(parents=True, exist_ok=True)
        out = paths["data_dir"] / "extraction_stability.json"
        out.write_text(json.dumps(report, indent=2))
        print(f"\nSaved {out}")


if __name__ == "__main__":
    main()
