"""M6 data-entry CLI (Engineer 1).

A human reads a public post and types in what they see; this tool computes
engagement_rate with the frozen formula, validates the record against the
contract, and appends it to the dataset. It never fetches anything itself
-- no network calls, no scraping. That's deliberate: see AGENTS.md rule 3.

Usage:
    python -m api.cli --dataset fixtures/mock_competitors.json
"""

import argparse
from pathlib import Path

from pydantic import ValidationError

from api.collection import append_to_dataset, record_observation


def prompt(label: str, cast=str, default: str | None = None):
    suffix = f" [{default}]" if default is not None else ""
    while True:
        raw = input(f"{label}{suffix}: ").strip()
        if not raw and default is not None:
            raw = default
        if not raw:
            print("  required, try again")
            continue
        try:
            return cast(raw)
        except ValueError:
            print(f"  couldn't parse as {cast.__name__}, try again")


def collect_one(last_competitor: str | None, last_platform: str | None, last_theme: str | None):
    """Prompt for one post's fields and return a validated CompetitorObservation.

    Raises ValidationError (caught by the caller) if the assembled record
    doesn't match the frozen contract.
    """
    competitor = prompt("competitor", default=last_competitor)
    platform = prompt("platform (instagram/tiktok/youtube/...)", default=last_platform)
    post_id = prompt("post_id (from the URL, e.g. shortcode)")
    theme = prompt("theme", default=last_theme)
    format_ = prompt("format (short_video/carousel/static_image/...)")
    posted_at = prompt("posted_at (YYYY-MM-DD)")
    audience_size = prompt("audience size observed right now", cast=int)
    likes = prompt("likes", cast=int)
    comments = prompt("comments", cast=int)
    shares = prompt("shares (incl. retweets/reposts)", cast=int)
    collected_at = prompt("collected_at (YYYY-MM-DD)")
    source_url = prompt("source_url (the public post URL)")
    confidence = prompt("collection_confidence (0-1, how sure are you in these numbers)", cast=float, default="0.9")

    obs = record_observation(
        competitor=competitor, platform=platform, post_id=post_id, theme=theme,
        format=format_, posted_at=posted_at, audience_size_observed_at_collection=audience_size,
        likes=likes, comments=comments, shares=shares, collected_at=collected_at,
        source_url=source_url, collection_confidence=confidence,
    )
    return obs, competitor, platform, theme


def main():
    parser = argparse.ArgumentParser(description="M6 manual data-entry CLI")
    parser.add_argument("--dataset", default="fixtures/mock_competitors.json",
                         help="JSON dataset to append validated records to")
    args = parser.parse_args()
    dataset_path = Path(args.dataset)

    print(f"Appending to {dataset_path}. Ctrl+C or blank competitor name to stop.\n")
    last_competitor = last_platform = last_theme = None
    count = 0
    while True:
        try:
            obs, last_competitor, last_platform, last_theme = collect_one(
                last_competitor, last_platform, last_theme
            )
        except ValidationError as e:
            print(f"  record failed contract validation, not saved:\n{e}\n")
            continue
        except KeyboardInterrupt:
            break

        print(f"\n  engagement_rate = {obs.engagement_rate:.4f}")
        confirm = input("  save this record? [Y/n]: ").strip().lower()
        if confirm in ("", "y", "yes"):
            append_to_dataset(obs, dataset_path)
            count += 1
            print(f"  saved. ({count} this session)\n")
        else:
            print("  discarded.\n")

    print(f"\nDone. {count} record(s) saved to {dataset_path}.")


if __name__ == "__main__":
    main()
