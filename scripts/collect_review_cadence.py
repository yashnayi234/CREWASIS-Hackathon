"""Peer review-cadence collector (Stage 4+: reviving competitive_support).

WHY THIS EXISTS
---------------
`competitive_support` was 0.0 for every project in this repo, including the
fully-researched Hostage Tape dataset. Because Spec section 11's verdict rule
fails any analysis with a component below 35, a zero there pins EVERY
customer's verdict to "low" no matter how much evidence is collected --
verified directly: holding all other inputs fixed and moving
competitive_support 0.0 -> 0.35 flips the verdict low -> moderate.

The spec derives competitive_support from peer social-post velocity, but
social collection is deliberately human-paced (AGENTS.md rule 3), so a
self-service customer never has it. Review cadence is the honest,
automatable substitute: the review-platform APIs this repo already calls
return DATED reviews, so "is this peer accumulating reviews faster or slower
than it was a month ago" is a real, publicly-observable commercial-momentum
signal that needs no scraping of any logged-in platform.

WHAT THIS IS NOT
----------------
This is NOT the spec's social-engagement velocity, and it must never be
presented as though it were. Two honest differences, both recorded in every
`basis` string this produces, in the `patterns` this feeds, and on the
dashboard itself (the peer share is rendered with its denominator, and
cadence-derived positives are never labelled as focal-theme velocity):

  1. It is theme-AGNOSTIC. Spec velocity measures momentum on the focal
     theme; review cadence measures overall commercial momentum. A peer
     accelerating on an unrelated product line still counts.
  2. It counts reviews per window rather than taking a median engagement
     rate, because reviews carry no engagement metrics.

The window boundaries (0-29 recent, 30-59 prior) and the >= 3-per-window
minimum are kept identical to `compute_peer_theme_velocity` so the two
signals stay comparable, and the growth formula keeps the same shape:
(recent - prior) / prior.

Platform coverage, measured live rather than assumed:
  - Stamped.io: store-wide, chronological, paginated. Strong signal
    (trayvax returned 65 recent / 42 prior across 5 pages).
  - Judge.me:   per-PRODUCT widget; needs `sort_by` to return chronological
    order at all (it defaults to highest-rated). Thin per product, so this
    samples several of the store's products and pools them.
  - Loox:       the public widget is HTML with no review dates exposed, so
    no cadence can be derived. Reported as unavailable, never guessed.

A peer with no derivable cadence is omitted entirely. Spec section 10 says
peers with null velocity are excluded from the denominator, so omission is
the correct, non-fabricating outcome.

Usage:
    python -m scripts.collect_review_cadence --project ridge-wallet
"""

import argparse
import json
from datetime import date, datetime
from pathlib import Path
import sys
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from api.projects import resolve_project_paths
from scripts.collect_reviews import (
    HEADERS,
    STOREFRONT_HEADERS,
    _extract_myshopify_domain,
    _fetch_storefront_html,
    detect_review_platform,
)
from scripts.collect_shopify_signals import resolve_domains_for_project

RECENT_MAX_AGE_DAYS = 29
PRIOR_MIN_AGE_DAYS = 30
PRIOR_MAX_AGE_DAYS = 59
MIN_PER_WINDOW = 3
MAX_PAGES = 8


def _get_json(url: str, timeout: int = 10):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def _stamped_review_dates(myshopify_domain: str) -> list[date]:
    """Store-wide and already chronological."""
    dates: list[date] = []
    for page in range(1, MAX_PAGES + 1):
        url = f"https://stamped.io/api/widget/reviews?shop={myshopify_domain}&page={page}"
        try:
            batch = _get_json(url).get("data", [])
        except Exception as e:
            # Abort the peer rather than keep a partial sample: a timeout on
            # page 2 of 8 truncates the PRIOR window while RECENT stays
            # complete, which fabricates positive acceleration. Better to
            # report this peer as unmeasurable.
            print(f"    Warning: stamped.io page {page} failed for {myshopify_domain}: {e}")
            print("    Discarding partial sample -- a truncated window biases cadence upward.")
            return []
        if not batch:
            break
        for r in batch:
            raw = r.get("reviewDate")
            if not raw:
                continue
            try:
                dates.append(datetime.strptime(raw, "%m/%d/%Y").date())
            except ValueError:
                continue
    return dates


def _judgeme_review_dates(domain: str, myshopify_domain: str) -> list[date]:
    """Judge.me's public widget is keyed to ONE product, so a single product
    is a thin proxy for a whole store. Pool a handful of the store's products
    from its own public catalog. `sort_by` is required -- without it the
    widget returns highest-rated, not newest, which silently yields a
    meaningless cadence."""
    try:
        products = _get_json(f"https://{domain}/products.json?limit=5").get("products", [])
    except Exception as e:
        print(f"    Warning: could not list {domain} products for Judge.me cadence: {e}")
        return []

    dates: list[date] = []
    for product in products:
        pid = product.get("id")
        if not pid:
            continue
        for page in range(1, 4):
            url = (
                f"https://judge.me/reviews/reviews_for_widget?url={domain}"
                f"&shop_domain={myshopify_domain}&platform=shopify&product_id={pid}"
                # per_page=50 lifts the response cap (the API returns at most
                # 30 regardless, vs 3 without it); without it a
                # store with 18k reviews yields a handful of dates and the
                # cadence looks spuriously dead.
                f"&sort_by=most_recent&per_page=50&page={page}"
            )
            try:
                batch = _get_json(url).get("reviews", [])
            except Exception as e:
                # Same reasoning as the Stamped path: a partial sample skews
                # the prior window and only ever upward.
                print(f"    Warning: judge.me page {page} failed for product {pid}: {e}")
                print("    Discarding partial sample -- a truncated window biases cadence upward.")
                return []
            if not batch:
                break
            for r in batch:
                raw = r.get("created_at")
                if not raw:
                    continue
                try:
                    dates.append(datetime.fromisoformat(raw.replace("Z", "+00:00")).date())
                except ValueError:
                    continue
    return dates


def review_dates_for_storefront(domain: str, brand_name: str) -> tuple[list[date], str | None]:
    """Returns (dates, platform) -- an empty list means no cadence can be
    derived, which is reported rather than filled in."""
    html = _fetch_storefront_html(domain)
    if html is None:
        return [], None
    platform = detect_review_platform(html)
    if platform is None or "no generic extractor yet" in platform:
        print(f"    {brand_name}: no supported review platform ({platform or 'none detected'}).")
        return [], platform

    myshopify = _extract_myshopify_domain(html)
    if platform == "stamped.io" and myshopify:
        return _stamped_review_dates(myshopify), platform
    if platform == "judge.me" and myshopify:
        return _judgeme_review_dates(domain, myshopify), platform
    if platform == "loox.io":
        # The public Loox widget markup carries no review dates at all.
        print(f"    {brand_name}: loox.io exposes no review dates -- cadence unavailable.")
        return [], platform
    return [], platform


def bucket_by_window(dates: list[date], reference_date: date) -> tuple[int, int]:
    recent = prior = 0
    for d in dates:
        age = (reference_date - d).days
        if 0 <= age <= RECENT_MAX_AGE_DAYS:
            recent += 1
        elif PRIOR_MIN_AGE_DAYS <= age <= PRIOR_MAX_AGE_DAYS:
            prior += 1
    return recent, prior


def collect_for_project(project_slug: str, reference_date: date | None = None) -> dict:
    reference_date = reference_date or date.today()
    domains = resolve_domains_for_project(project_slug)

    peers = {}
    for key, info in domains.items():
        if info["role"] != "competitor_peer":
            continue
        print(f"  Measuring review cadence for {info['name']} ({info['domain']})...")
        dates, platform = review_dates_for_storefront(info["domain"], info["name"])
        if not dates:
            continue
        recent, prior = bucket_by_window(dates, reference_date)
        oldest = min(dates)

        # Reviews come back newest-first and pagination is capped, so a busy
        # store can exhaust the cap before the sample reaches 60 days back.
        # That truncates the PRIOR window while leaving RECENT complete,
        # which manufactures positive acceleration out of a perfectly flat
        # store -- a bias that only ever points one way. Require the sample
        # to actually span the full comparison window before trusting it.
        span_days = (reference_date - oldest).days
        if span_days < PRIOR_MAX_AGE_DAYS:
            print(
                f"    {platform}: sample only reaches {span_days}d back (need "
                f"{PRIOR_MAX_AGE_DAYS}d) -- pagination cap hit, so the prior window is "
                "truncated and any acceleration would be an artifact. Excluding this peer."
            )
            continue

        peers[key] = {
            "competitor": key,
            "platform": platform,
            "domain": info["domain"],
            "reviews_sampled": len(dates),
            "oldest_review_date": oldest.isoformat(),
            "sample_spans_days": span_days,
            "recent_0_29d": recent,
            "prior_30_59d": prior,
        }
        print(f"    {platform}: {len(dates)} dated reviews spanning {span_days}d "
              f"-> recent={recent}, prior={prior}")

    return {
        "project": project_slug,
        "reference_date": reference_date.isoformat(),
        "window": {
            "recent_days": [0, RECENT_MAX_AGE_DAYS],
            "prior_days": [PRIOR_MIN_AGE_DAYS, PRIOR_MAX_AGE_DAYS],
            "min_per_window": MIN_PER_WINDOW,
        },
        "signal": (
            "review cadence (commercial momentum), NOT the spec's social-engagement "
            "velocity -- theme-agnostic and counted per window rather than measured "
            "as a median engagement rate"
        ),
        "peers": peers,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project", required=True, help="project slug, e.g. ridge-wallet")
    parser.add_argument("--save", action="store_true", help="write data/peer_review_cadence.json")
    args = parser.parse_args()

    result = collect_for_project(args.project)
    measured = len(result["peers"])
    print(f"\nDerived review cadence for {measured} peer(s).")

    if not args.save:
        print("Dry run -- not saving. Pass --save to write the cadence file.")
        return

    paths = resolve_project_paths(args.project, root_dir=ROOT)
    paths["data_dir"].mkdir(parents=True, exist_ok=True)
    out = paths["data_dir"] / "peer_review_cadence.json"
    out.write_text(json.dumps(result, indent=2))
    print(f"Saved to {out}")


if __name__ == "__main__":
    main()
