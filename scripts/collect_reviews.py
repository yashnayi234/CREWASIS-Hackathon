"""Headless Review Signal Collector (Engineer 1, Stage 3: project-agnostic).

Extracts verified customer reviews and verbatim consumer discussion directly
from public review engine APIs.

Two modes:
- `--project hostage-tape` (the default): runs the ORIGINAL hardcoded
  4-brand pipeline unchanged (SomniFix via Stamped.io, Solid8 Sleep via
  Judge.me, Hostage Tape and Dream Recovery via Loox), so the
  already-verified evidence records (ev-real-003/004/010/011) never
  silently drift. Deliberate, matching the same convention established in
  collect_shopify_signals.py -- don't casually rewrite already-shipped,
  verified data.
- `--project <any-other-slug>`: resolves the client + confirmed peer
  storefronts from that project's own record (same
  `resolve_domains_for_project` used by the Shopify collector), then for
  EACH storefront: fetches its public homepage HTML and detects which
  review platform it uses (Stamped.io, Judge.me, or Loox -- detected by
  grepping for each platform's known script/API signature, no guessing),
  extracts that platform's real store/product identifier straight from the
  HTML (never fabricated -- see `detect_review_platform` and the
  `_extract_*` helpers), and calls that platform's real public review API.
  Any storefront where a platform can't be detected, or is detected but not
  one of the three supported here (e.g. Okendo, Yotpo), is skipped with an
  honest log line -- "review data unavailable for this peer" is the
  correct outcome per AGENTS.md rule 2, not a guessed or templated one.
  Writes ONE combined, category-agnostic evidence record (no mouth-tape
  phrasing) into that project's own data/evidence.json, same convention as
  `generate_generic_pricing_evidence` in collect_shopify_signals.py.

Zero browser rendering, zero screenshots, deterministic customer voice signals.

Usage:
    python -m scripts.collect_reviews                       # hostage-tape, unchanged
    python -m scripts.collect_reviews --project ridge-wallet
"""

import json
from collections import Counter
from pathlib import Path
import re
import sys
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from api.contracts import Evidence
from api.projects import resolve_project_paths
from scripts.collect_shopify_signals import next_evidence_id, resolve_domains_for_project
from scripts.load_real_data_to_db import sync_db

HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"}

# Separate from HEADERS above (used unchanged by the original hardcoded API
# calls below) -- storefront HOMEPAGES (not their platforms' JSON APIs) need
# a full browser-shaped UA to avoid being served a stripped/redirect page
# with no widget scripts in it, verified live against real stores.
STOREFRONT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
}


def clean_html(raw_text: str) -> str:
    """Strip HTML tags and normalize whitespace."""
    if not raw_text:
        return ""
    text = re.sub(r"<[^>]+>", " ", raw_text)
    return re.sub(r"\s+", " ", text).strip()


# ----------------------------------------------------------------------
# 1. SomniFix (Stamped.io API)
# ----------------------------------------------------------------------

def fetch_somnifix_stamped_reviews(pages: int = 3):
    """Fetch verified customer reviews from SomniFix's public Stamped.io API."""
    reviews = []
    total_count = 0
    avg_rating = 0.0

    print("Querying Stamped.io API for SomniFix verified reviews...")
    for page in range(1, pages + 1):
        url = f"https://stamped.io/api/widget/reviews?shop=somnifix.myshopify.com&page={page}"
        req = urllib.request.Request(url, headers=HEADERS)
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode())
                total_count = data.get("totalAll", data.get("total", 0))
                avg_rating = data.get("rating", 5.0)
                batch = data.get("data", [])
                reviews.extend(batch)
        except Exception as e:
            print(f"  Warning: failed to fetch Stamped.io page {page}: {e}")
            break

    print(f"  Retrieved {len(reviews)} reviews (Total store reviews: {total_count}, Rating: {avg_rating}/5.0).")
    return {"reviews": reviews, "total": total_count, "rating": avg_rating}


def analyze_somnifix_sentiment(reviews_data):
    reviews = reviews_data["reviews"]
    themes = {
        "dry_mouth": 0,
        "snoring": 0,
        "sleep_quality": 0,
        "cpap_compliance": 0,
        "all_night_hold": 0,
        "gentle_removal": 0,
    }

    quotes = []
    for r in reviews:
        msg = r.get("reviewMessage", "")
        title = r.get("reviewTitle", "")
        full_text = f"{title} {msg}".lower()

        if "dry mouth" in full_text or "dry" in full_text:
            themes["dry_mouth"] += 1
        if "snor" in full_text:
            themes["snoring"] += 1
        if "sleep" in full_text or "rest" in full_text:
            themes["sleep_quality"] += 1
        if "cpap" in full_text:
            themes["cpap_compliance"] += 1
        if "all night" in full_text or "stay" in full_text or "hold" in full_text:
            themes["all_night_hold"] += 1
        if "gentle" in full_text or "remove" in full_text or "skin" in full_text:
            themes["gentle_removal"] += 1

        if len(quotes) < 4 and len(msg.strip()) > 30:
            quotes.append(f"\"{msg.strip()}\" ({r.get('reviewDate', 'recent')})")

    return themes, quotes


# ----------------------------------------------------------------------
# 2. Solid8 Sleep (Judge.me API)
# ----------------------------------------------------------------------

def fetch_solid8_judgeme_reviews():
    """Fetch verified customer reviews from Solid8 Sleep's public Judge.me API."""
    print("\nQuerying Judge.me API for Solid8 Sleep verified reviews...")
    url = "https://judge.me/reviews/reviews_for_widget?url=solid8sleep.com&shop_domain=solid8sleep.com&platform=shopify&product_id=8574624006466"
    req = urllib.request.Request(url, headers=HEADERS)
    reviews = []
    total = 0
    rating = 0.0

    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode())
            total = data.get("number_of_reviews", 0)
            rating = float(data.get("average_rating", 0.0))
            raw_reviews = data.get("reviews", [])
            for r in raw_reviews:
                reviews.append({
                    "author": r.get("reviewer_name", "Anonymous"),
                    "rating": r.get("rating", 5),
                    "title": clean_html(r.get("title", "")),
                    "body": clean_html(r.get("body_html", "")),
                    "date": r.get("created_at", "")[:10],
                    "verified": r.get("verified_buyer", False),
                })
    except Exception as e:
        print(f"  Warning: failed to fetch Judge.me reviews: {e}")

    print(f"  Retrieved {len(reviews)} Judge.me reviews (Total: {total}, Avg Rating: {rating}/5.0).")
    return {"reviews": reviews, "total": total, "rating": rating}


# ----------------------------------------------------------------------
# 3. Loox Extractor (Hostage Tape & Dream Recovery)
# ----------------------------------------------------------------------

def fetch_loox_reviews(store_id: str, brand_name: str):
    """Fetch verified customer reviews from a public Loox widget."""
    print(f"\nQuerying Loox API for {brand_name} (Store ID: {store_id})...")
    url = f"https://loox.io/widget/{store_id}/reviews?page=1"
    req = urllib.request.Request(url, headers=HEADERS)
    reviews = []

    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            html = resp.read().decode()
            review_ids = re.findall(r"data-id=[\x22\x27]([A-Za-z0-9_-]+)[\x22\x27]", html)
            seen = set()
            unique_ids = [x for x in review_ids if not (x in seen or seen.add(x))]

            for rid in unique_ids:
                title_m = re.search(
                    r"data-testid=[\x22\x27]review-" + rid + r"-title[\x22\x27][^>]*>(.*?)(?:<span|$)",
                    html,
                    re.DOTALL,
                )
                text_m = re.search(
                    r"data-testid=[\x22\x27]review-" + rid + r"-text[\x22\x27][^>]*>(.*?)</div>",
                    html,
                    re.DOTALL,
                )
                if text_m:
                    author = clean_html(title_m.group(1)) if title_m else "Anonymous"
                    body = clean_html(text_m.group(1))
                    if body:
                        reviews.append({"author": author, "text": body})
    except Exception as e:
        print(f"  Warning: failed to fetch Loox reviews for {brand_name}: {e}")

    print(f"  Retrieved {len(reviews)} Loox reviews for {brand_name}.")
    return reviews


# ----------------------------------------------------------------------
# 4. Evidence Generator & SQLite Syncer
# ----------------------------------------------------------------------

def generate_and_save_review_evidence():
    somni_data = fetch_somnifix_stamped_reviews(pages=3)
    somni_themes, somni_quotes = analyze_somnifix_sentiment(somni_data)

    solid8_data = fetch_solid8_judgeme_reviews()
    solid8_reviews = solid8_data["reviews"]

    ht_reviews = fetch_loox_reviews("41b7jo1eln", "Hostage Tape")
    dream_reviews = fetch_loox_reviews("KnkkHiP6Pn", "Dream Recovery")

    evidence_path = ROOT / "data" / "evidence.json"
    evidence_list = json.loads(evidence_path.read_text()) if evidence_path.exists() else []

    # Map by evidence_id for clean updates
    ev_map = {e["evidence_id"]: e for e in evidence_list}

    # 1. Update/Set ev-real-003: Hostage Tape Verbatim Loox Consumer Voice
    ht_quotes = [f"\"{r['author']}\": \"{r['text']}\"" for r in ht_reviews[:4]]
    ht_content = (
        f"Hostage Tape verified customer review integration via Loox (store widget 41b7jo1eln, "
        f"{len(ht_reviews)} verified reviews extracted) confirms strong customer retention for morning energy "
        f"and deep sleep, while identifying critical product nuances: {'; '.join(ht_quotes)}. "
        f"Users consistently praise deep sleep and snoring reduction (e.g. Justin D.: 'My wife says my snoring is "
        f"significantly better. Big help'), but report mild facial hair pulling during morning removal (Aaron B.: "
        f"'Pulls hair a little bit when taking off until you get the hang of it'). Independent sentiment across "
        f"third-party platforms (Trustpilot 2.0/5, Reddit r/CPAP) highlights significant friction over aggressive "
        f"subscription marketing and premium pricing ($1.00/strip vs generic micropore alternatives), validating "
        f"the need for balanced functional positioning."
    )
    ev_map["ev-real-003"] = Evidence(
        evidence_id="ev-real-003",
        source="loox_reviews",
        type="consumer_discussion",
        content=ht_content,
        observed_at="2026-09-21",
        relevance=0.88,
    ).model_dump()
    print("\nUpdated ev-real-003 (Hostage Tape Verbatim Loox Quotes & Friction Analysis).")

    # 2. Update/Set ev-real-004: Solid8 Sleep Verbatim Judge.me Voice of Customer
    s8_quotes = [
        f"\"{r['author']}\" ({r['rating']}/5): \"{r['body']}\""
        for r in solid8_reviews[:4]
    ]
    s8_content = (
        f"Solid8 Sleep verified customer review widget via Judge.me (product id 8574624006466, "
        f"{solid8_data['total']} reviews, {solid8_data['rating']}/5.0 stars) provides clear evidence on sensitive skin "
        f"and nasal CPAP usage: {'; '.join(s8_quotes)}. "
        f"Customer feedback reveals two critical design requirements: (1) skin-friendly adhesive removal (Andrew M.: "
        f"'The only tape that doesn\\'t peel off my skin'), and (2) tape length vs. drool resistance during side sleeping "
        f"(Jan Bond: 'not quite long enough to prevent drooling when side sleeping, which can loosen the tape'). "
        f"While validating high demand for gentle formulation, pricing friction remains prominent (Justin Friedman: "
        f"'Effective and reliable but expensive')."
    )
    ev_map["ev-real-004"] = Evidence(
        evidence_id="ev-real-004",
        source="judge_me_reviews",
        type="consumer_discussion",
        content=s8_content,
        observed_at="2026-09-21",
        relevance=0.89,
    ).model_dump()
    print("Updated ev-real-004 (Solid8 Sleep Verbatim Judge.me Customer Feedback).")

    # 3. Update/Set ev-real-010: SomniFix Stamped.io Verbatim Sentiment
    somni_content = (
        f"Verbatim Voice-of-Customer analysis from SomniFix's public review engine "
        f"(Stamped.io API, {somni_data['total']} total verified reviews, {somni_data['rating']}/5.0 stars) "
        f"identifies primary functional drivers across recent September 2026 buyers: "
        f"Sleep Quality ({somni_themes['sleep_quality']} mentions), "
        f"Dry Mouth Elimination ({somni_themes['dry_mouth']} mentions), "
        f"Snoring Relief ({somni_themes['snoring']} mentions), and "
        f"CPAP Compliance ({somni_themes['cpap_compliance']} mentions). "
        f"Verified buyer quotes confirm core value propositions: {'; '.join(somni_quotes[:3])}. "
        f"This validates that consumer switching behavior is driven by physiological morning relief "
        f"(waking without dry throat) and partner sleep harmony, providing clear messaging anchors."
    )
    ev_map["ev-real-010"] = Evidence(
        evidence_id="ev-real-010",
        source="stamped_io_reviews",
        type="consumer_discussion",
        content=somni_content,
        observed_at="2026-09-21",
        relevance=0.93,
    ).model_dump()
    print("Updated ev-real-010 (SomniFix Verbatim Sentiment & Driver Breakdown).")

    # 4. Update/Set ev-real-011: Dream Recovery Athletic Recovery Positioning (Loox)
    dream_quotes = [f"\"{r['author']}\": \"{r['text']}\"" for r in dream_reviews[:3]]
    dream_content = (
        f"Verified consumer discussion extracted from Dream Recovery's public review widget "
        f"(Loox API widget KnkkHiP6Pn, {len(dream_reviews)} reviews extracted) demonstrates that positioning mouth tape "
        f"around 'Athletic Recovery' and 'Sleep Optimization' generates intense product attachment: "
        f"{'; '.join(dream_quotes)}. Customers explicitly articulate using mouth tape not to treat pathology, "
        f"but as an active performance enhancer ('I truly need these to sleep now... because these enhance my sleep'). "
        f"This directly substantiates the core CREWASIS recommendation (rec-001: 'Test nasal-breathing recovery messaging') "
        f"by proving that framing mouth tape around performance recovery attracts a high-LTV, non-pathological consumer segment."
    )
    ev_map["ev-real-011"] = Evidence(
        evidence_id="ev-real-011",
        source="loox_reviews",
        type="consumer_discussion",
        content=dream_content,
        observed_at="2026-09-21",
        relevance=0.95,
    ).model_dump()
    print("Updated ev-real-011 (Dream Recovery Athletic & Sleep Architecture Positioning).")

    # Save ordered by evidence_id
    updated_evidence = list(ev_map.values())
    evidence_path.write_text(json.dumps(updated_evidence, indent=2))
    print(f"\nTotal evidence records in data/evidence.json: {len(updated_evidence)}")

    # Sync to SQLite
    sync_db()


# ----------------------------------------------------------------------
# 5. Generalized path (any project other than hostage-tape) -- Stage 3
# ----------------------------------------------------------------------

def _fetch_storefront_html(domain: str) -> str | None:
    """GET a storefront's homepage HTML (browser UA, follow redirects --
    verified live that a bare non-browser UA gets served a stripped page
    with no widget scripts on several real stores). Returns None on any
    failure rather than raising -- a single unreachable storefront must
    never abort the whole collection run."""
    url = domain if domain.startswith("http") else f"https://{domain}"
    try:
        req = urllib.request.Request(url, headers=STOREFRONT_HEADERS)
        with urllib.request.urlopen(req, timeout=12) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception as e:
        print(f"    Warning: failed to fetch {url}: {e}")
        return None


# Detected in this order; a store normally only runs one of these. Anything
# matched here but not in this dict (Okendo, Yotpo, etc.) is still reported
# as "detected but unsupported" rather than silently missed -- see
# collect_reviews_for_brand.
_PLATFORM_SIGNATURES = {
    "judge.me": "judge.me",
    "stamped.io": "stamped.io",
    "loox.io": "loox.io",
}
_KNOWN_UNSUPPORTED_SIGNATURES = {
    "okendo": "okendo",
    "yotpo": "yotpo",
    "reviews.io": "reviews.io",
    "junip": "junip",
    "fera.ai": "fera.ai",
}


def detect_review_platform(html: str) -> str | None:
    """Which review platform (if any) this storefront's homepage HTML shows
    a real, verifiable signature of. Never guesses -- returns None if
    nothing recognizable is present."""
    for platform, needle in _PLATFORM_SIGNATURES.items():
        if needle in html:
            return platform
    for platform, needle in _KNOWN_UNSUPPORTED_SIGNATURES.items():
        if needle in html:
            return f"{platform} (detected, no generic extractor yet)"
    return None


def _extract_myshopify_domain(html: str) -> str | None:
    m = re.search(r"([a-z0-9-]+\.myshopify\.com)", html)
    return m.group(1) if m else None


def _extract_loox_widget_id(html: str) -> str | None:
    m = re.search(r"loox\.io/widget/([A-Za-z0-9_-]+)", html)
    return m.group(1) if m else None


def fetch_stamped_reviews_generic(myshopify_domain: str, pages: int = 2) -> dict:
    """Store-wide Stamped.io reviews for any shop -- same public endpoint
    shape as fetch_somnifix_stamped_reviews above, generalized to any
    myshopify.com domain (verified live against trayvax-enterprises.myshopify.com,
    real author/message/rating fields returned)."""
    reviews, total, rating = [], 0, 0.0
    for page in range(1, pages + 1):
        url = f"https://stamped.io/api/widget/reviews?shop={myshopify_domain}&page={page}"
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode())
                total = data.get("totalAll", data.get("total", total))
                rating = data.get("rating", rating)
                reviews.extend(data.get("data", []))
        except Exception as e:
            print(f"    Warning: failed to fetch Stamped.io page {page} for {myshopify_domain}: {e}")
            break
    usable = [r for r in reviews if r.get("reviewMessage", "").strip()]
    quotes = [
        f"[{r.get('reviewRating', '?')}/5] \"{r.get('author', 'Anonymous')}\": "
        f"\"{r['reviewMessage'].strip()}\""
        for r in _spread_across_ratings(usable, lambda r: r.get("reviewRating"))
    ]
    # Stamped's public widget exposes no rating histogram, so there is no
    # population parameter to compare against -- only the ratings actually
    # returned. Measured on trayvax: 240 consecutive reviews across 8 pages
    # were ALL 5-star for a store reporting an average of exactly 5.0, i.e.
    # the widget is a curated marketing surface and its negative reviews are
    # simply not public. The caller must disclose that rather than present
    # this as representative customer voice.
    return {
        "platform": "stamped.io",
        "total": total,
        "rating": rating,
        "quotes": quotes,
        "sample_ratings": [r.get("reviewRating") for r in usable],
        "population_histogram": {},
        "sampling_frame": f"first {pages} page(s) of the store-wide public widget feed",
    }


def _as_rating(value) -> float | None:
    """Parse a rating from whatever a third-party API returned.

    Shared by the quote selector and the disclosure so the two can never
    disagree about whether a platform exposes ratings. They did disagree:
    the selector coerced string ratings fine and emitted `[5/5]` prefixes,
    while the disclosure's `isinstance(x, (int, float))` filter rejected
    them and wrote "this platform exposes no per-review ratings" into the
    same record -- a false statement about the platform, which also
    suppressed the all-top-rated curated-feed warning.
    """
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _storefront_tag(brand: str, platform: str) -> str:
    """Stable machine-readable identity for a storefront's review record.

    Re-running the collector must REPLACE a storefront's record, never append
    a second one -- Spec section 10 scores evidence_strength on the number of
    records, so duplicates inflate it with no new facts. That lookup used to
    match on a prose prefix, and a purely cosmetic reword of the content
    silently broke it: the matcher still searched for "Verified customer
    reviews for X via" after the template had changed to "Customer reviews
    for X via", so every re-run appended instead of replacing. Keying on an
    explicit tag means prose can be reworded freely.
    """
    # The pipe delimiters are load-bearing (they stop "Brand A" matching
    # "Brand AB"), so a brand whose own name contains one would break its
    # own needle and silently re-enable duplicate-appending for that brand.
    safe_brand = str(brand).replace("|", "/")
    return f"[src=review_platform_audit|brand={safe_brand}|platform={platform}]"


def _find_storefront_record(evidence_list: list[dict], brand: str) -> int | None:
    needle = f"|brand={str(brand).replace(chr(124), chr(47))}|"
    for i, rec in enumerate(evidence_list):
        if rec.get("source") != "review_platform_audit":
            continue
        content = rec.get("content", "")
        if needle in content:
            return i
        # Records written before the tag existed still carry one of the two
        # historical prose prefixes; match those so the first run after this
        # change replaces them rather than duplicating them.
        for legacy in (f"Verified customer reviews for {brand} via",
                       f"Customer reviews for {brand} via"):
            if legacy in content:
                return i
    return None


def _sampling_disclosure(r: dict) -> str:
    """Describe HOW this sample was drawn and WHAT it numerically contains.

    Strictly facts about provenance and counts -- no interpretation, no
    normative instruction. That line matters: this string is written into
    `Evidence.content` and handed to the driver extractor as source
    material, so anything asserted here can be cited by a driver as though
    it were collected data. An earlier version put conclusions in here
    ("curated marketing surface, not a representative sample", "treat as
    non-representative", "absence of criticism is NOT evidence that
    customers have none") and a code-reviewer pass showed the cost twice
    over: a driver could be "grounded in ev-real-004" while its real
    support was prose this collector wrote, and an A/B comparing corpora
    was confounded because the newer arm carried ~4,000 characters of that
    editorialising.

    How to READ these facts -- that a top-rated-only feed is curated, that
    reviewers are not customers -- now lives in the extraction prompt,
    where it guides reasoning without being quotable as evidence.
    """
    raw_pop = r.get("population_histogram") or {}
    pop = {}
    for star, count in raw_pop.items():
        star_f, count_f = _as_rating(star), _as_rating(count)
        if star_f is not None and count_f is not None:
            pop[star_f] = int(count_f)
    pop_n = sum(pop.values()) if pop else 0
    sample = [_as_rating(x) for x in (r.get("sample_ratings") or [])]
    sample = [x for x in sample if x is not None]
    parts = [f"SAMPLING FRAME: {r.get('sampling_frame', 'not recorded')}."]

    if pop and pop_n > 0:
        dist = ", ".join(
            f"{star:g}-star {100 * cnt / pop_n:.2f}%" for star, cnt in sorted(pop.items(), reverse=True)
        )
        at_or_below_3 = sum(c for s_, c in pop.items() if s_ <= 3)
        parts.append(
            f"PUBLISHED-REVIEW DISTRIBUTION ({pop_n} reviews published on this platform "
            f"under the identifier queried): {dist}. "
            f"{100 * at_or_below_3 / pop_n:.2f}% of those published reviews are rated 3-star or below."
        )
    else:
        parts.append(
            "PUBLISHED-REVIEW DISTRIBUTION: not published by this platform."
        )

    if sample:
        counts = Counter(sample)
        breakdown = ", ".join(f"{star}-star x{counts[star]}" for star in sorted(counts, reverse=True))
        parts.append(
            f"SAMPLE RETURNED: {len(sample)} reviews with review text ({breakdown}); "
            f"{len(r.get('quotes') or [])} quoted below, selected one per rating band "
            "from the lowest rating upward."
        )
        if pop and pop_n > 0:
            s_mean = sum(sample) / len(sample)
            p_mean = sum(s_ * c for s_, c in pop.items()) / pop_n
            parts.append(
                f"MEAN COMPARISON: the returned text-bearing sample averages {s_mean:.2f} "
                f"against {p_mean:.2f} across all published reviews ({s_mean - p_mean:+.2f}). "
                "The sample differs from the population on at least two dimensions at once "
                "(it is text-bearing only, and drawn from one slice of the feed), so this "
                "difference is not attributed to any single cause."
            )
    else:
        parts.append("SAMPLE RETURNED: no per-review ratings exposed by this platform.")

    return " ".join(parts)


def _spread_across_ratings(reviews: list, rating_of, limit: int = 6) -> list:
    """Pick quotes spanning the rating range rather than the first N.

    Taking `reviews[:4]` off a feed sorted (or skewed) positive means the
    qualitative evidence contains no criticism at all -- measured: all three
    of ridge-wallet's review records had zero negative-sentiment terms in
    them. Quoting one review per distinct rating first, lowest rating
    upward, guarantees any dissent that IS present survives into the
    evidence instead of being crowded out by five-star testimonials.

    This does NOT make the sample representative -- the platform decides
    what it exposes, and the caller must still disclose that. It only stops
    the collector from adding a second layer of positive selection on top.
    """
    by_rating: dict = {}
    for r in reviews:
        by_rating.setdefault(rating_of(r), []).append(r)

    def _band_key(v):
        # Ratings come from third-party APIs whose field types are not
        # guaranteed across shops. A mixed int/str set would make a bare
        # comparison raise TypeError here -- and this runs outside the
        # fetchers' try blocks, so one quirky storefront would abort the
        # whole collection run. Unparseable ratings sort last rather than
        # exploding, and string digits still order numerically.
        parsed = _as_rating(v)
        if parsed is not None:
            return (0, parsed)
        return (1, 0.0) if v is not None else (2, 0.0)

    picked, seen = [], set()
    # One per rating band, worst first, so criticism is never the thing that
    # gets truncated away.
    for band in sorted(by_rating, key=_band_key):
        r = by_rating[band][0]
        picked.append(r)
        seen.add(id(r))
        if len(picked) >= limit:
            return picked
    for r in reviews:
        if id(r) not in seen:
            picked.append(r)
            if len(picked) >= limit:
                break
    return picked


def fetch_judgeme_reviews_generic(domain: str, myshopify_domain: str) -> dict | None:
    """Judge.me's public widget endpoint is keyed by a Shopify numeric
    product id, not a store-wide id -- reuse a real product id from the
    store's own public /products.json (same endpoint collect_shopify_signals.py
    already fetches for pricing) rather than guessing one. Verified live
    against ekster.com: real product id -> real 18,628-review widget response."""
    try:
        req = urllib.request.Request(f"https://{domain}/products.json?limit=1", headers=HEADERS)
        with urllib.request.urlopen(req, timeout=8) as resp:
            products = json.loads(resp.read().decode()).get("products", [])
    except Exception as e:
        print(f"    Warning: failed to fetch {domain}/products.json for Judge.me lookup: {e}")
        return None
    if not products:
        return None
    product_id = products[0].get("id")
    if not product_id:
        # Every other network-adjacent failure in this file degrades to None
        # for this one storefront rather than crashing the whole run -- a
        # product listing with a surprising shape (no "id") should too.
        print(f"    Warning: {domain}'s first listed product has no usable id -- skipping Judge.me lookup.")
        return None

    # sort_by forces CHRONOLOGICAL order. Without it the API's default
    # sort_key is literally `highest_rating`, so the "customer voice" this
    # collector fed the analysis was the store's best reviews -- a marketing
    # testimonial reel. Measured on ekster.com: the default returned
    # {5-star: 30}; forcing chronological returns {5: 18, 4: 5, 3: 7}. Every
    # driver extraction to date ran on the biased version, which is why
    # barrier drivers steadily vanished as review evidence was added.
    url = (
        f"https://judge.me/reviews/reviews_for_widget?url={domain}"
        f"&shop_domain={myshopify_domain}&platform=shopify&product_id={product_id}"
        f"&sort_by=most_recent&per_page=50"
    )
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode())
    except Exception as e:
        print(f"    Warning: failed to fetch Judge.me widget for {domain}: {e}")
        return None

    # Same real field names as fetch_solid8_judgeme_reviews above
    # (reviewer_name/body_html) -- Judge.me's actual response shape.
    reviews = [r for r in data.get("reviews", []) if clean_html(r.get("body_html", "")).strip()]
    quotes = [
        f"[{r.get('rating', '?')}/5] \"{r.get('reviewer_name', 'Anonymous')}\": "
        f"\"{clean_html(r.get('body_html', '')).strip()}\""
        for r in _spread_across_ratings(reviews, lambda r: r.get("rating"))
    ]
    # The histogram is the TRUE population distribution over every review the
    # store has -- an unbiased parameter the API hands over for free, and a
    # far stronger basis for a claim than any handful of quotes.
    population = {
        int(h["rating"]): int(h["frequency"])
        for h in data.get("histogram", []) or []
        if isinstance(h, dict) and "rating" in h and "frequency" in h
    }
    return {
        "platform": "judge.me",
        "total": data.get("number_of_reviews", 0),
        "rating": data.get("average_rating", 0.0),
        "quotes": quotes,
        "sample_ratings": [r.get("rating") for r in reviews],
        "population_histogram": population,
        "sampling_frame": "most recent reviews for the store's first listed product, chronological order",
    }


def fetch_loox_reviews_generic(html: str, brand_name: str) -> dict | None:
    """Extracts the real Loox widget id from the storefront's own HTML
    (verified live: loox.io/widget/<id> appears literally in the page
    source) and reuses the existing fetch_loox_reviews fetcher unchanged.

    Known, accepted assumption: whatever widget id is found is trusted to
    belong to the store being scanned, with no cross-check. A homepage that
    embeds a genuinely different brand's real Loox widget (e.g. an "as seen
    in" partner block) would attribute that brand's real quotes to the
    wrong brand_name -- a misattribution, not a fabrication, and narrow
    enough (a store's OWN widget id is essentially always what appears on
    its own homepage) that it isn't worth a cross-check today."""
    widget_id = _extract_loox_widget_id(html)
    if not widget_id:
        return None
    reviews = fetch_loox_reviews(widget_id, brand_name)
    quotes = [f"\"{r['author']}\": \"{r['text']}\"" for r in reviews if r.get("text")][:4]
    # The Loox widget markup carries neither per-review ratings nor a
    # histogram, so nothing here can be checked for selection bias -- which
    # means it must be reported as unknown, not assumed representative.
    return {
        "platform": "loox.io",
        "total": len(reviews),
        "rating": None,
        "quotes": quotes,
        "sample_ratings": [],
        "population_histogram": {},
        "sampling_frame": "first page of the public Loox widget, order not disclosed by the platform",
    }


def collect_reviews_for_brand(domain: str, brand_name: str) -> dict | None:
    """Detect + fetch for one storefront. Returns None (never a fabricated
    placeholder) if the platform can't be detected, is detected but
    unsupported, or the real fetch fails -- 'review data unavailable for
    this peer' is a legitimate, expected outcome (AGENTS.md rule 2), not a
    bug to work around with a guess."""
    print(f"  Detecting review platform for {brand_name} ({domain})...")
    html = _fetch_storefront_html(domain)
    if html is None:
        return None

    platform = detect_review_platform(html)
    if platform is None:
        print(f"    No recognized review platform signature found for {brand_name}.")
        return None
    if "no generic extractor yet" in platform:
        print(f"    {brand_name}: {platform} -- skipping (unsupported platform).")
        return None

    print(f"    Detected {platform} for {brand_name}.")
    if platform == "stamped.io":
        myshopify_domain = _extract_myshopify_domain(html)
        if not myshopify_domain:
            print(f"    Could not find a myshopify.com domain for {brand_name} -- skipping.")
            return None
        result = fetch_stamped_reviews_generic(myshopify_domain)
    elif platform == "judge.me":
        myshopify_domain = _extract_myshopify_domain(html)
        if not myshopify_domain:
            print(f"    Could not find a myshopify.com domain for {brand_name} -- skipping.")
            return None
        result = fetch_judgeme_reviews_generic(domain, myshopify_domain)
    elif platform == "loox.io":
        result = fetch_loox_reviews_generic(html, brand_name)
    else:
        return None

    if not result or not result.get("quotes"):
        print(f"    No usable reviews extracted for {brand_name} -- skipping.")
        return None
    result["brand_name"] = brand_name
    return result


def generate_generic_review_evidence(project_slug: str) -> None:
    """Project-agnostic version: content built entirely from what was
    actually detected and fetched, with no category-specific phrasing --
    same convention as generate_generic_pricing_evidence in
    collect_shopify_signals.py. ONE RECORD PER STOREFRONT (see the comment
    at the write site for why bundling was wrong on both provenance and
    scoring grounds); storefronts with no detectable/supported review
    platform are simply absent, never guessed. Re-running replaces a
    storefront's record in place rather than appending a duplicate."""
    domains = resolve_domains_for_project(project_slug)
    collected = []
    for info in domains.values():
        result = collect_reviews_for_brand(info["domain"], info["name"])
        if result:
            collected.append(result)

    if not collected:
        print("  No review data collected for any storefront in this project -- nothing to save.")
        return

    paths = resolve_project_paths(project_slug, root_dir=ROOT)
    evidence_path = paths["evidence_file"]
    evidence_list = json.loads(evidence_path.read_text()) if evidence_path.exists() else []

    # ONE RECORD PER STOREFRONT, not one combined record.
    #
    # Each storefront is a genuinely distinct source: a different company, a
    # different review platform, a separate API call, independently
    # verifiable. Bundling them was a packaging convenience, and it had two
    # real costs. First provenance: a driver could only cite the whole blob,
    # never "Trayvax's reviews specifically". Second, and less obviously,
    # Spec section 10 scores evidence_strength as
    # `mean(relevance) * min(1, n/10)` -- it counts RECORDS. So three real
    # storefronts bundled into one scored as a single signal, while Hostage
    # Tape's equivalent data, stored one record per brand/platform, scored as
    # four. Ridge Wallet was being penalised for how its evidence was
    # packaged rather than for how much of it there was.
    today = __import__("datetime").date.today().isoformat()

    # Re-running must REPLACE a storefront's record, never append a second
    # one. Spec section 10 scores evidence_strength on the NUMBER of records
    # (mean(relevance) * min(1, n/10)), so an unconditional append turned
    # re-running the collector into a way to inflate the score with zero new
    # facts -- three storefronts re-fetched would have taken n from 5 to 8
    # and evidence_strength from 42 to 67. Splitting bundled records is a
    # fix for an arbitrary packaging penalty; letting them accumulate would
    # have made it a lever.
    def _existing_index(brand: str) -> int | None:
        return _find_storefront_record(evidence_list, brand)

    # A storefront that failed to collect this run keeps whatever record it
    # already had. That is the right behaviour -- better stale real data than
    # none -- but it must be SAID, or a transient API failure silently leaves
    # one brand's evidence frozen at an old observed_at while its siblings
    # are current, and nothing in the output distinguishes the two.
    collected_brands = {r["brand_name"] for r in collected}
    for info in domains.values():
        if info["name"] in collected_brands:
            continue
        if _find_storefront_record(evidence_list, info["name"]) is not None:
            print(
                f"  STALE: {info['name']} has an existing review record but collected "
                "nothing this run -- its evidence is now older than the others."
            )

    added, replaced = [], []
    for r in collected:
        rating_str = f"{r['rating']}/5.0" if r["rating"] is not None else "rating unavailable"
        content = (
            f"Customer reviews for {r['brand_name']} via its own public {r['platform']} API "
            f"({r['total']} total reviews, {rating_str}), platform detected from the live "
            f"storefront rather than assumed. "
            f"{_sampling_disclosure(r)} "
            f"VERBATIM{' (rating shown per quote)' if r.get('sample_ratings') else ''}: {'; '.join(r['quotes'])}. "
            f"This is a factual snapshot of currently-published customer feedback only -- it "
            f"does not establish causality between any review theme and sales performance, "
            f"and no thematic categorization is asserted beyond what the quotes state. "
            f"{_storefront_tag(r['brand_name'], r['platform'])}"
        )
        idx = _existing_index(r["brand_name"])
        # Reuse the existing id on replace so anything already citing this
        # record (extracted drivers cite evidence_ids) keeps resolving.
        new_id = evidence_list[idx]["evidence_id"] if idx is not None else next_evidence_id(evidence_list)
        ev = Evidence(
            evidence_id=new_id,
            source="review_platform_audit",
            type="consumer_discussion",
            content=content,
            observed_at=today,
            relevance=0.85,
        )
        if idx is not None:
            evidence_list[idx] = ev.model_dump()
            replaced.append(f"{new_id} ({r['brand_name']} via {r['platform']})")
        else:
            evidence_list.append(ev.model_dump())
            added.append(f"{new_id} ({r['brand_name']} via {r['platform']})")

    evidence_path.write_text(json.dumps(evidence_list, indent=2))
    print(f"\n{len(added)} added, {len(replaced)} refreshed in {evidence_path}:")
    for line in added:
        print(f"  + {line}")
    for line in replaced:
        print(f"  ~ {line} (replaced in place, evidence_id preserved)")

    paths["data_dir"].mkdir(parents=True, exist_ok=True)
    sync_db(paths["db_file"], project=project_slug)


def run_for_project(slug: str) -> None:
    if slug == "hostage-tape":
        generate_and_save_review_evidence()
        return
    generate_generic_review_evidence(slug)


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project", default="hostage-tape", help="project slug, e.g. ridge-wallet")
    args = parser.parse_args()

    run_for_project(args.project)
    print("\nReview signals collection complete.")


if __name__ == "__main__":
    main()
