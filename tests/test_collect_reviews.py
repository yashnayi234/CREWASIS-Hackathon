"""Tests for scripts/collect_reviews.py's generalized (project-agnostic) path
-- the Stage 3 review-signal collector for any project other than the
original hardcoded `hostage-tape` 4-brand pipeline (that pipeline is
unchanged and out of scope here).

Every function under test either does pure string/regex work or calls a
public review-platform HTTP API -- no test in this file ever hits a real
network endpoint. `urllib.request.urlopen` is monkeypatched with a small
fake context-manager response wherever a fetch function is exercised
directly; higher-level orchestration functions (`collect_reviews_for_brand`,
`generate_generic_review_evidence`, `run_for_project`) instead monkeypatch
the lower-level functions they call, so each layer is isolated from the one
below it.

The single most important test here is
`test_fetch_judgeme_reviews_generic_regression_uses_real_field_names`: this
guards a real bug that already happened once (reading `reviewer.name`/`body`
instead of the actual Judge.me API fields `reviewer_name`/`body_html`),
which produced silently empty quotes instead of an error -- exactly the kind
of failure a shape-only test would never catch.

Sections 10-13 were added after a second real incident of the same shape.
`generate_generic_review_evidence` is supposed to REPLACE a storefront's
evidence record on re-collection, because Spec section 10 scores
`evidence_strength` on the NUMBER of records -- so an append turns
"re-run the collector" into a way to inflate the score with zero new facts
(measured: 42 -> 67.5 -> 84.5 across three runs of the same inputs). The
replace lookup keyed off a prose prefix, a cosmetic reword of the content
template silently broke the match, and nothing caught it because no test
anywhere had ever called the function twice. Section 13 calls it twice.
Sections 10-12 cover the three module-level helpers that the record's
statistical claims are built out of -- `_storefront_tag` /
`_find_storefront_record` (record identity), `_sampling_disclosure` (the
honesty qualifiers on every published percentage) and
`_spread_across_ratings` (the quote selection that keeps criticism in).
"""

import json
import re

import pytest

import scripts.collect_reviews as cr


class FakeHTTPResponse:
    """Stand-in for the object `urllib.request.urlopen(...)` returns when
    used as a context manager -- `.read()` gives raw bytes, same as the real
    `http.client.HTTPResponse`."""

    def __init__(self, payload: bytes):
        self._payload = payload

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _forbid(label):
    """A callable that fails the test loudly if it's ever invoked -- used to
    prove a downstream fetcher was never called (e.g. because an earlier
    guard clause short-circuited first)."""

    def _inner(*args, **kwargs):
        raise AssertionError(f"{label} should not have been called")

    return _inner


# ---------------------------------------------------------------------------
# 1. detect_review_platform -- pure function
# ---------------------------------------------------------------------------

def test_detect_review_platform_judgeme():
    assert cr.detect_review_platform("<script src='https://cdn.judge.me/widget.js'></script>") == "judge.me"


def test_detect_review_platform_stamped():
    assert cr.detect_review_platform("<div id='stamped-io-widget'>...</div> stamped.io") == "stamped.io"


def test_detect_review_platform_loox():
    assert cr.detect_review_platform("<script src='https://loox.io/widget/abc123'></script>") == "loox.io"


def test_detect_review_platform_okendo_detected_but_unsupported():
    result = cr.detect_review_platform("<script>window.okendoReviewsWidgetOptions = {}</script>")
    assert result is not None
    assert "detected, no generic extractor yet" in result


def test_detect_review_platform_yotpo_detected_but_unsupported():
    result = cr.detect_review_platform("<div class='yotpo yotpo-main-widget'></div>")
    assert result is not None
    assert "detected, no generic extractor yet" in result


def test_detect_review_platform_none_when_no_known_signature():
    html = "<html><body><h1>Welcome to our store</h1></body></html>"
    assert cr.detect_review_platform(html) is None


def test_detect_review_platform_multiple_signatures_prefers_first_by_dict_order():
    # _PLATFORM_SIGNATURES is defined judge.me -> stamped.io -> loox.io, and
    # detect_review_platform iterates it in that insertion order, returning
    # on the first match -- so when a page happens to mention more than one
    # platform's signature (e.g. a competitor plug, or leftover script tags
    # from a migration), the result is deterministic, not arbitrary.
    all_three = "judge.me AND stamped.io AND loox.io all mentioned here"
    assert cr.detect_review_platform(all_three) == "judge.me"

    stamped_and_loox_only = "stamped.io AND loox.io both mentioned on this page"
    assert cr.detect_review_platform(stamped_and_loox_only) == "stamped.io"


# ---------------------------------------------------------------------------
# 2. _extract_myshopify_domain -- pure function
# ---------------------------------------------------------------------------

def test_extract_myshopify_domain_found():
    html = "<script>var shop = 'cool-shop.myshopify.com';</script>"
    assert cr._extract_myshopify_domain(html) == "cool-shop.myshopify.com"


def test_extract_myshopify_domain_absent():
    assert cr._extract_myshopify_domain("<html>no shopify domain mentioned here</html>") is None


def test_extract_myshopify_domain_multiple_matches_takes_first():
    # Documented behavior: when a page happens to reference more than one
    # myshopify.com domain (e.g. a migrated store with an old domain still
    # in a comment or a third-party embed), the first regex match wins.
    html = "first-shop.myshopify.com appears before second-shop.myshopify.com in this page"
    assert cr._extract_myshopify_domain(html) == "first-shop.myshopify.com"


# ---------------------------------------------------------------------------
# 3. _extract_loox_widget_id -- pure function
# ---------------------------------------------------------------------------

def test_extract_loox_widget_id_found():
    html = "<script src='https://loox.io/widget/AbC123-xy_9'></script>"
    assert cr._extract_loox_widget_id(html) == "AbC123-xy_9"


def test_extract_loox_widget_id_absent():
    assert cr._extract_loox_widget_id("<html>nothing loox related here</html>") is None


# ---------------------------------------------------------------------------
# 4. fetch_stamped_reviews_generic -- urllib.request.urlopen monkeypatched
# ---------------------------------------------------------------------------

def test_fetch_stamped_reviews_generic_caps_quotes_at_four_and_excludes_empty_messages(monkeypatch):
    page1_reviews = [
        {"author": "Alice", "reviewMessage": "Loved it", "reviewRating": 5},
        {"author": "Bob", "reviewMessage": "", "reviewRating": 5},  # empty -> excluded
        {"author": "Cara", "reviewMessage": "Works great", "reviewRating": 2},
    ]
    page2_reviews = [
        {"author": "Dan", "reviewMessage": "Solid product"},
        {"author": "Eve", "reviewMessage": "Would buy again"},
        {"author": "Fay"},  # missing reviewMessage key -> excluded
    ]

    def fake_urlopen(req, timeout=8):
        url = req.full_url
        if "page=1" in url:
            payload = json.dumps({"totalAll": 42, "rating": 4.5, "data": page1_reviews}).encode()
        elif "page=2" in url:
            payload = json.dumps({"totalAll": 42, "rating": 4.5, "data": page2_reviews}).encode()
        else:
            raise AssertionError(f"unexpected url {url}")
        return FakeHTTPResponse(payload)

    monkeypatch.setattr(cr.urllib.request, "urlopen", fake_urlopen)

    result = cr.fetch_stamped_reviews_generic("acme.myshopify.com", pages=2)

    assert result["platform"] == "stamped.io"
    assert result["total"] == 42
    assert result["rating"] == 4.5
    # 5 reviews had a non-empty reviewMessage across both pages; capped at 4,
    # in original order, empty/missing ones excluded (not blank quotes).
    # Quotes now carry their rating, and are picked across the rating bands
    # WORST FIRST rather than top-down. Taking the first N off a
    # positively-sorted feed is what produced review evidence containing
    # zero criticism; the 2-star review must survive into the quotes.
    assert result["quotes"][0].startswith('[2/5] "Cara"')
    assert all(re.match(r"^\[[0-9?]/5\] ", q) for q in result["quotes"])
    quoted_authors = {re.search(r'"([^"]+)":', q).group(1) for q in result["quotes"]}
    assert "Cara" in quoted_authors and "Alice" in quoted_authors
    assert "Bob" not in quoted_authors  # empty message still excluded


def test_fetch_stamped_reviews_generic_network_failure_returns_partial_results(monkeypatch):
    page1_reviews = [{"author": "Alice", "reviewMessage": "Loved it", "reviewRating": 5}]
    call_count = {"n": 0}

    def fake_urlopen(req, timeout=8):
        call_count["n"] += 1
        if "page=1" in req.full_url:
            payload = json.dumps({"totalAll": 10, "rating": 4.0, "data": page1_reviews}).encode()
            return FakeHTTPResponse(payload)
        raise TimeoutError("simulated network failure on page 2")

    monkeypatch.setattr(cr.urllib.request, "urlopen", fake_urlopen)

    result = cr.fetch_stamped_reviews_generic("acme.myshopify.com", pages=3)

    # Page 1's data survives; the page-2 failure breaks the loop rather than
    # raising or discarding what was already collected. Page 3 is never
    # attempted after page 2 fails.
    assert result["total"] == 10
    assert result["rating"] == 4.0
    assert result["quotes"] == ['[5/5] "Alice": "Loved it"']
    assert call_count["n"] == 2


def test_fetch_stamped_reviews_generic_first_page_failure_returns_empty_result(monkeypatch):
    def fake_urlopen(req, timeout=8):
        raise TimeoutError("simulated total network failure")

    monkeypatch.setattr(cr.urllib.request, "urlopen", fake_urlopen)

    result = cr.fetch_stamped_reviews_generic("acme.myshopify.com", pages=2)

    # Subset assertion, not equality: the result also carries sampling-frame
    # and population fields now, and pinning the whole dict would break every
    # time an honest new disclosure field is added.
    assert result["platform"] == "stamped.io"
    assert result["total"] == 0
    assert result["rating"] == 0.0
    assert result["quotes"] == []


# ---------------------------------------------------------------------------
# 5. fetch_judgeme_reviews_generic -- urllib.request.urlopen monkeypatched
# ---------------------------------------------------------------------------

def test_fetch_judgeme_reviews_generic_regression_uses_real_field_names(monkeypatch):
    # REGRESSION GUARD: the real Judge.me widget API returns reviewer_name /
    # body_html, not reviewer.name / body -- a prior version of
    # fetch_judgeme_reviews_generic read the wrong field names, which
    # produced zero quotes silently (no exception) instead of erroring. This
    # test uses the REAL field names and would fail if that bug reappeared.
    products_payload = json.dumps({"products": [{"id": 555666}]}).encode()
    judgeme_payload = json.dumps({
        "number_of_reviews": 87,
        "average_rating": 4.6,
        "reviews": [
            {"reviewer_name": "Grace", "body_html": "<p>Absolutely <b>love</b> this &amp; would buy again!</p>"},
            {"reviewer_name": "Hank", "body_html": ""},  # empty after cleaning -> excluded
        ],
    }).encode()

    def fake_urlopen(req, timeout=8):
        url = req.full_url
        if "products.json" in url:
            return FakeHTTPResponse(products_payload)
        if "judge.me" in url:
            return FakeHTTPResponse(judgeme_payload)
        raise AssertionError(f"unexpected url {url}")

    monkeypatch.setattr(cr.urllib.request, "urlopen", fake_urlopen)

    result = cr.fetch_judgeme_reviews_generic("example.com", "example.myshopify.com")

    assert result is not None
    assert result["platform"] == "judge.me"
    assert result["total"] == 87
    assert result["rating"] == 4.6
    # HTML tags stripped and entity-adjacent text normalized via clean_html --
    # asserted on the cleaned text, not the raw body_html.
    assert result["quotes"] == ['[?/5] "Grace": "Absolutely love this &amp; would buy again!"']


def test_fetch_judgeme_reviews_generic_no_products_returns_none_without_second_call(monkeypatch):
    call_count = {"n": 0}

    def fake_urlopen(req, timeout=8):
        call_count["n"] += 1
        return FakeHTTPResponse(json.dumps({"products": []}).encode())

    monkeypatch.setattr(cr.urllib.request, "urlopen", fake_urlopen)

    result = cr.fetch_judgeme_reviews_generic("example.com", "example.myshopify.com")

    assert result is None
    assert call_count["n"] == 1  # the judge.me widget call is never attempted


def test_fetch_judgeme_reviews_generic_products_fetch_failure_returns_none(monkeypatch):
    def fake_urlopen(req, timeout=8):
        raise TimeoutError("simulated products.json failure")

    monkeypatch.setattr(cr.urllib.request, "urlopen", fake_urlopen)

    assert cr.fetch_judgeme_reviews_generic("example.com", "example.myshopify.com") is None


def test_fetch_judgeme_reviews_generic_widget_fetch_failure_returns_none(monkeypatch):
    def fake_urlopen(req, timeout=8):
        if "products.json" in req.full_url:
            return FakeHTTPResponse(json.dumps({"products": [{"id": 1}]}).encode())
        raise TimeoutError("simulated judge.me widget failure")

    monkeypatch.setattr(cr.urllib.request, "urlopen", fake_urlopen)

    assert cr.fetch_judgeme_reviews_generic("example.com", "example.myshopify.com") is None


# ---------------------------------------------------------------------------
# 6. fetch_loox_reviews_generic -- fetch_loox_reviews itself monkeypatched
#    (not urllib) to isolate this function's own widget-id-extraction and
#    quote-building logic.
# ---------------------------------------------------------------------------

def test_fetch_loox_reviews_generic_delegates_and_builds_quotes(monkeypatch):
    html = "<script src='https://loox.io/widget/AbC123-xy_9'></script>"
    captured = {}

    def fake_fetch_loox_reviews(store_id, brand_name):
        captured["store_id"] = store_id
        captured["brand_name"] = brand_name
        return [
            {"author": "Ivy", "text": "Fits perfectly"},
            {"author": "Jack", "text": ""},  # empty text -> excluded
            {"author": "Kim", "text": "Would recommend"},
        ]

    monkeypatch.setattr(cr, "fetch_loox_reviews", fake_fetch_loox_reviews)

    result = cr.fetch_loox_reviews_generic(html, "Acme Co")

    assert captured == {"store_id": "AbC123-xy_9", "brand_name": "Acme Co"}
    assert result["platform"] == "loox.io"
    assert result["total"] == 3  # total reflects all reviews returned, not just quoted ones
    assert result["quotes"] == ['"Ivy": "Fits perfectly"', '"Kim": "Would recommend"']


def test_fetch_loox_reviews_generic_returns_none_when_no_widget_id_in_html(monkeypatch):
    monkeypatch.setattr(cr, "fetch_loox_reviews", _forbid("fetch_loox_reviews"))

    result = cr.fetch_loox_reviews_generic("<html>no loox mentions here at all</html>", "Acme Co")

    assert result is None


# ---------------------------------------------------------------------------
# 7. collect_reviews_for_brand -- the per-storefront orchestrator.
#    _fetch_storefront_html and the three fetch_*_generic functions are
#    monkeypatched at module level for each scenario.
# ---------------------------------------------------------------------------

def test_collect_reviews_for_brand_returns_none_when_html_fetch_fails(monkeypatch):
    monkeypatch.setattr(cr, "_fetch_storefront_html", lambda domain: None)
    monkeypatch.setattr(cr, "detect_review_platform", _forbid("detect_review_platform"))
    monkeypatch.setattr(cr, "fetch_stamped_reviews_generic", _forbid("fetch_stamped_reviews_generic"))
    monkeypatch.setattr(cr, "fetch_judgeme_reviews_generic", _forbid("fetch_judgeme_reviews_generic"))
    monkeypatch.setattr(cr, "fetch_loox_reviews_generic", _forbid("fetch_loox_reviews_generic"))

    assert cr.collect_reviews_for_brand("example.com", "Acme") is None


def test_collect_reviews_for_brand_returns_none_when_no_platform_detected(monkeypatch):
    monkeypatch.setattr(cr, "_fetch_storefront_html", lambda domain: "<html>plain page, no review widget</html>")
    monkeypatch.setattr(cr, "fetch_stamped_reviews_generic", _forbid("fetch_stamped_reviews_generic"))
    monkeypatch.setattr(cr, "fetch_judgeme_reviews_generic", _forbid("fetch_judgeme_reviews_generic"))
    monkeypatch.setattr(cr, "fetch_loox_reviews_generic", _forbid("fetch_loox_reviews_generic"))

    assert cr.collect_reviews_for_brand("example.com", "Acme") is None


def test_collect_reviews_for_brand_returns_none_for_detected_unsupported_platform(monkeypatch):
    monkeypatch.setattr(cr, "_fetch_storefront_html", lambda domain: "<html>powered by okendo reviews</html>")
    monkeypatch.setattr(cr, "fetch_stamped_reviews_generic", _forbid("fetch_stamped_reviews_generic"))
    monkeypatch.setattr(cr, "fetch_judgeme_reviews_generic", _forbid("fetch_judgeme_reviews_generic"))
    monkeypatch.setattr(cr, "fetch_loox_reviews_generic", _forbid("fetch_loox_reviews_generic"))

    assert cr.collect_reviews_for_brand("example.com", "Acme") is None


def test_collect_reviews_for_brand_returns_none_when_zero_quotes_extracted(monkeypatch):
    monkeypatch.setattr(cr, "_fetch_storefront_html", lambda domain: "<html>loox.io widget here</html>")
    monkeypatch.setattr(
        cr, "fetch_loox_reviews_generic",
        lambda html, brand_name: {"platform": "loox.io", "total": 0, "rating": None, "quotes": []},
    )

    assert cr.collect_reviews_for_brand("example.com", "Acme") is None


def test_collect_reviews_for_brand_loox_success_adds_brand_name(monkeypatch):
    monkeypatch.setattr(cr, "_fetch_storefront_html", lambda domain: "<html>loox.io widget here</html>")
    monkeypatch.setattr(
        cr, "fetch_loox_reviews_generic",
        lambda html, brand_name: {"platform": "loox.io", "total": 2, "rating": None, "quotes": ['"X": "Y"']},
    )

    result = cr.collect_reviews_for_brand("example.com", "Acme")

    assert result["brand_name"] == "Acme"
    assert result["quotes"] == ['"X": "Y"']


def test_collect_reviews_for_brand_stamped_without_myshopify_domain_returns_none(monkeypatch):
    monkeypatch.setattr(cr, "_fetch_storefront_html", lambda domain: "<html>stamped.io widget but no shopify domain</html>")
    monkeypatch.setattr(cr, "fetch_stamped_reviews_generic", _forbid("fetch_stamped_reviews_generic"))

    assert cr.collect_reviews_for_brand("example.com", "Acme") is None


def test_collect_reviews_for_brand_stamped_success_extracts_domain_and_calls_generic(monkeypatch):
    html = "<html>stamped.io widget for acme-store.myshopify.com</html>"
    monkeypatch.setattr(cr, "_fetch_storefront_html", lambda domain: html)
    captured = {}

    def fake_fetch(myshopify_domain, pages=2):
        captured["domain"] = myshopify_domain
        return {"platform": "stamped.io", "total": 5, "rating": 4.2, "quotes": ['"A": "B"']}

    monkeypatch.setattr(cr, "fetch_stamped_reviews_generic", fake_fetch)

    result = cr.collect_reviews_for_brand("example.com", "Acme")

    assert captured["domain"] == "acme-store.myshopify.com"
    assert result["brand_name"] == "Acme"


# ---------------------------------------------------------------------------
# 8. generate_generic_review_evidence -- integration-style, real tmp project
#    directory. resolve_domains_for_project, collect_reviews_for_brand, and
#    sync_db are monkeypatched; ROOT is monkeypatched to tmp_path so nothing
#    ever touches the real repo's data/ or projects/ directories.
# ---------------------------------------------------------------------------

def _make_project_dir(tmp_path, slug, existing_evidence=None):
    data_dir = tmp_path / "projects" / slug / "data"
    data_dir.mkdir(parents=True)
    evidence_path = data_dir / "evidence.json"
    evidence_path.write_text(json.dumps(existing_evidence if existing_evidence is not None else []))
    return data_dir


def test_generate_generic_review_evidence_appends_and_includes_only_collected_brands(monkeypatch, tmp_path):
    slug = "acme-widgets"
    existing = [{
        "evidence_id": "ev-real-001",
        "source": "x",
        "type": "consumer_discussion",
        "content": "pre-existing record",
        "observed_at": "2026-01-01",
        "relevance": 0.5,
    }]
    data_dir = _make_project_dir(tmp_path, slug, existing_evidence=existing)

    monkeypatch.setattr(cr, "ROOT", tmp_path)

    domains = {
        "brand_a": {"domain": "brand-a.com", "role": "client_brand", "name": "Brand A"},
        "brand_b": {"domain": "brand-b.com", "role": "competitor_peer", "name": "Brand B"},
        "brand_c": {"domain": "brand-c.com", "role": "competitor_peer", "name": "Brand C"},
    }
    monkeypatch.setattr(cr, "resolve_domains_for_project", lambda project_slug: domains)

    def fake_collect(domain, brand_name):
        if brand_name == "Brand A":
            return {"platform": "judge.me", "total": 120, "rating": 4.8, "quotes": ['"Jane": "Great product"'], "brand_name": "Brand A"}
        if brand_name == "Brand B":
            return {"platform": "loox.io", "total": 10, "rating": None, "quotes": ['"John": "Nice"'], "brand_name": "Brand B"}
        return None  # Brand C: no supported/detected platform

    monkeypatch.setattr(cr, "collect_reviews_for_brand", fake_collect)

    sync_calls = []
    monkeypatch.setattr(cr, "sync_db", lambda db_file, project=None: sync_calls.append((db_file, project)))

    cr.generate_generic_review_evidence(slug)

    saved = json.loads((data_dir / "evidence.json").read_text())
    # ONE RECORD PER STOREFRONT. This asserted a single combined record until
    # the split: bundling distinct sources cost per-storefront provenance and
    # under-counted evidence_strength, which Spec section 10 scores on the
    # number of records (mean(relevance) * min(1, n/10)).
    assert len(saved) == 3
    assert saved[0]["evidence_id"] == "ev-real-001"  # untouched, not overwritten

    brand_a, brand_b = saved[1], saved[2]
    assert brand_a["evidence_id"] == "ev-real-002"  # next_evidence_id-style increment
    assert brand_b["evidence_id"] == "ev-real-003"

    assert "Brand A" in brand_a["content"]
    assert "judge.me" in brand_a["content"]
    assert "Jane" in brand_a["content"]
    # Each record covers ONE storefront, so the others must not leak into it.
    assert "Brand B" not in brand_a["content"]

    assert "Brand B" in brand_b["content"]
    assert "loox.io" in brand_b["content"]
    assert "John" in brand_b["content"]
    assert "Brand A" not in brand_b["content"]

    # Brand C returned None -- absent entirely, not mentioned as a failure/blank.
    all_content = " ".join(r["content"] for r in saved)
    assert "Brand C" not in all_content

    # Every record carries the non-causality disclaimer, not just the last.
    for rec in (brand_a, brand_b):
        assert "does not establish causality" in rec["content"]

    assert sync_calls == [(data_dir / "evidence.db", slug)]


def test_generate_generic_review_evidence_nothing_collected_writes_nothing(monkeypatch, tmp_path):
    slug = "acme-widgets"
    data_dir = _make_project_dir(tmp_path, slug)
    evidence_path = data_dir / "evidence.json"
    before = evidence_path.read_text()

    monkeypatch.setattr(cr, "ROOT", tmp_path)
    domains = {"brand_a": {"domain": "brand-a.com", "role": "client_brand", "name": "Brand A"}}
    monkeypatch.setattr(cr, "resolve_domains_for_project", lambda project_slug: domains)
    monkeypatch.setattr(cr, "collect_reviews_for_brand", lambda domain, brand_name: None)
    monkeypatch.setattr(cr, "sync_db", _forbid("sync_db"))

    cr.generate_generic_review_evidence(slug)

    # No crash, and the evidence file is untouched -- an empty collection run
    # is a legitimate, expected outcome, not something to fabricate around.
    assert evidence_path.read_text() == before


# ---------------------------------------------------------------------------
# 9. run_for_project -- routes hostage-tape to the hardcoded pipeline and
#    everything else to the generalized path, never both.
# ---------------------------------------------------------------------------

def test_run_for_project_hostage_tape_calls_hardcoded_pipeline_only(monkeypatch):
    calls = []
    monkeypatch.setattr(cr, "generate_and_save_review_evidence", lambda: calls.append("hardcoded"))
    monkeypatch.setattr(cr, "generate_generic_review_evidence", _forbid("generate_generic_review_evidence"))

    cr.run_for_project("hostage-tape")

    assert calls == ["hardcoded"]


def test_run_for_project_other_slug_calls_generic_path_only(monkeypatch):
    calls = []
    monkeypatch.setattr(cr, "generate_generic_review_evidence", lambda slug: calls.append(slug))
    monkeypatch.setattr(cr, "generate_and_save_review_evidence", _forbid("generate_and_save_review_evidence"))

    cr.run_for_project("acme-widgets")

    assert calls == ["acme-widgets"]


# ---------------------------------------------------------------------------
# 10. _storefront_tag / _find_storefront_record -- the record-identity pair
#     the anti-inflation gate is built on. If these two ever disagree about
#     what identifies a storefront's record, re-collection starts appending
#     duplicates and evidence_strength inflates with no new facts.
# ---------------------------------------------------------------------------

def _audit_record(evidence_id, content, source="review_platform_audit"):
    """A minimal evidence record in the shape `_find_storefront_record` reads
    (it only ever looks at `source` and `content`)."""
    return {
        "evidence_id": evidence_id,
        "source": source,
        "type": "consumer_discussion",
        "content": content,
        "observed_at": "2026-09-22",
        "relevance": 0.85,
    }


def test_storefront_tag_contains_the_exact_needle_the_finder_searches_for():
    tag = cr._storefront_tag("Brand A", "judge.me")

    assert tag == "[src=review_platform_audit|brand=Brand A|platform=judge.me]"
    # `_find_storefront_record` searches for the literal `|brand=<brand>|`,
    # pipe delimiters included. Tag and finder are a contract; assert the
    # needle rather than just "the brand name appears somewhere".
    assert "|brand=Brand A|" in tag


def test_find_storefront_record_returns_index_when_tag_present():
    evidence = [
        _audit_record("ev-real-001", "unrelated record", source="shopify_pricing"),
        _audit_record("ev-real-002", f"Some prose. {cr._storefront_tag('Brand A', 'judge.me')}"),
    ]

    assert cr._find_storefront_record(evidence, "Brand A") == 1


def test_find_storefront_record_returns_none_for_a_different_brand():
    evidence = [_audit_record("ev-real-001", f"x {cr._storefront_tag('Brand A', 'judge.me')}")]

    assert cr._find_storefront_record(evidence, "Brand B") is None


def test_find_storefront_record_does_not_match_a_brand_name_prefix():
    # The pipe delimiters exist so "Brand A" cannot match "Brand AB"'s record
    # -- without them, two real peers whose names share a prefix would
    # overwrite each other's evidence.
    evidence = [_audit_record("ev-real-001", f"x {cr._storefront_tag('Brand AB', 'judge.me')}")]

    assert cr._find_storefront_record(evidence, "Brand A") is None


def test_find_storefront_record_returns_none_when_source_is_wrong():
    # Same tag text, different source: another collector's record must never
    # be claimed (and silently overwritten) by the review collector.
    evidence = [
        _audit_record(
            "ev-real-001",
            f"x {cr._storefront_tag('Brand A', 'judge.me')}",
            source="shopify_pricing",
        )
    ]

    assert cr._find_storefront_record(evidence, "Brand A") is None


def test_find_storefront_record_returns_none_for_empty_list():
    assert cr._find_storefront_record([], "Brand A") is None


@pytest.mark.parametrize(
    "legacy_prefix",
    [
        # The original template, and the intermediate reword that broke the
        # prose-prefix matcher. Records written by BOTH are sitting in
        # committed project evidence.json files today, so both fallbacks have
        # to keep working or the next collection run duplicates them.
        "Verified customer reviews for Brand A via",
        "Customer reviews for Brand A via",
    ],
)
def test_find_storefront_record_matches_legacy_untagged_prose(legacy_prefix):
    evidence = [
        _audit_record("ev-real-007", f"{legacy_prefix} its own public judge.me API (120 total reviews).")
    ]

    assert cr._find_storefront_record(evidence, "Brand A") == 0


# ---------------------------------------------------------------------------
# 11. _sampling_disclosure. This string is written into `Evidence.content`
#     and handed to the driver extractor as SOURCE MATERIAL, so every number
#     in it is a statistical claim a driver can later cite as collected data.
#     Two properties are therefore load-bearing and both are asserted below:
#
#       (a) the arithmetic is right, and each figure is labelled with what it
#           is a figure OF ("of those published reviews", never "of
#           customers");
#       (b) the string contains FACTS ONLY -- provenance and counts, no
#           interpretation. A code-reviewer pass removed the normative
#           sentences that used to live here ("curated marketing surface",
#           "treat as non-representative", "absence of criticism is NOT
#           evidence...") because a driver could be "grounded in ev-real-004"
#           when its real support was prose this collector wrote about
#           itself, and because ~4k characters of editorialising confounded
#           the evidence A/B. Those judgements now live in the extraction
#           prompt (pinned by
#           tests/test_extract_drivers.py::test_prompt_carries_the_sampling_interpretation_rules).
# ---------------------------------------------------------------------------

def _disclosure_input(**overrides):
    r = {
        "sampling_frame": "most recent reviews for the store's first listed product",
        "population_histogram": {},
        "sample_ratings": [],
        "quotes": [],
    }
    r.update(overrides)
    return r


# Sentences that must NOT appear in evidence text. Each one is an inference
# for the reader to draw, not a fact the collector observed; asserting them
# here let a driver cite the collector's own opinion as evidence.
_INTERPRETIVE_PHRASES = (
    "curated marketing surface",
    "not a representative sample",
    "non-representative",
    "Absence of criticism",
    "selection bias",
    "Treat as",
    "must not",
    "census",
)


def test_sampling_disclosure_histogram_percentages_are_arithmetically_correct():
    # 300 published reviews: 240 five-star, 31 four, 20 three, 7 two, 2 one.
    # Hand-computed: 80.00 / 10.33 / 6.67 / 2.33 / 0.67, and (20+7+2)/300 =
    # 9.67% at 3-star or below. Deliberately non-round so a wrong denominator
    # (e.g. len(histogram) instead of sum) cannot coincidentally match.
    text = cr._sampling_disclosure(_disclosure_input(
        population_histogram={5: 240, 4: 31, 3: 20, 2: 7, 1: 2},
        sample_ratings=[5, 4, 3],
        quotes=["q1", "q2", "q3"],
    ))

    assert "PUBLISHED-REVIEW DISTRIBUTION (300 reviews published on this platform" in text
    assert "5-star 80.00%" in text
    assert "4-star 10.33%" in text
    assert "3-star 6.67%" in text
    assert "2-star 2.33%" in text
    assert "1-star 0.67%" in text
    assert "9.67% of those published reviews are rated 3-star or below." in text


def test_sampling_disclosure_percentage_is_labelled_a_share_of_reviews_not_of_customers():
    # A percentage with no stated denominator is a fabrication waiting to be
    # restated by the next reader -- here an LLM extractor, which would turn
    # "5.00%" into "5% of customers are dissatisfied". The published-review
    # denominator has to travel with the number, inside the same sentence.
    text = cr._sampling_disclosure(_disclosure_input(
        population_histogram={5: 90, 4: 5, 3: 3, 2: 1, 1: 1},
        sample_ratings=[5, 3],
        quotes=["q1"],
    ))

    assert "5.00% of those published reviews are rated 3-star or below." in text
    assert "of customers" not in text
    assert "census" not in text.lower()
    # And the population is described as what the PLATFORM published, not as
    # everything that exists.
    assert "reviews published on this platform" in text


def test_sampling_disclosure_without_histogram_says_not_published_and_emits_no_percentage():
    text = cr._sampling_disclosure(_disclosure_input(
        sample_ratings=[5, 4, 3],
        quotes=["q1"],
    ))

    assert "PUBLISHED-REVIEW DISTRIBUTION: not published by this platform." in text
    # Hard assertion: NO percentage anywhere. With no population parameter
    # there is nothing a percentage could honestly be a percentage of, and a
    # sample-derived one would read exactly like a population statistic.
    assert "%" not in text


def test_sampling_disclosure_all_top_rated_sample_is_visible_in_the_counts():
    # The "this feed is curated" VERDICT moved to the extraction prompt, but
    # the FACT it is drawn from must still be legible in the record: a reader
    # has to be able to see that every returned review was top-rated. The
    # per-band counts are the only thing carrying that, so they are what this
    # pins.
    text = cr._sampling_disclosure(_disclosure_input(
        sample_ratings=[5, 5, 5, 5, 5],
        quotes=["q1"],
    ))

    assert "SAMPLE RETURNED: 5 reviews with review text (5.0-star x5)" in text
    # ... and the verdict itself is NOT asserted as evidence.
    assert "curated" not in text
    assert "Absence of criticism" not in text


def test_sampling_disclosure_multi_band_with_histogram_emits_a_mean_comparison():
    # Real measured shape from ekster.com: histogram over the whole product,
    # sample the 30 text-bearing reviews returned. Comparing them is a fact
    # about two means; attributing the gap to a cause is not, and the two
    # confounds are named instead of one being picked.
    text = cr._sampling_disclosure(_disclosure_input(
        population_histogram={5: 240, 4: 31, 3: 20, 2: 7, 1: 2},
        sample_ratings=[5] * 18 + [4] * 5 + [3] * 7,
        quotes=["q1", "q2"],
    ))

    # 131/30 = 4.3667 -> 4.37 sample mean; 1400/300 = 4.6667 -> 4.67
    # population mean; delta -0.30, signed.
    assert "MEAN COMPARISON: the returned text-bearing sample averages 4.37 against 4.67" in text
    assert "across all published reviews (-0.30)" in text
    assert "not attributed to any single cause" in text
    # The gap is explicitly NOT labelled selection bias -- the sample differs
    # from the population on two dimensions at once (text-bearing only, and
    # one slice of the feed), so no single cause is identifiable.
    assert "selection bias" not in text.lower()


def test_sampling_disclosure_multi_band_without_histogram_emits_no_mean_comparison():
    # No population parameter -> no comparison. Inventing one against the
    # sample's own mean would be a number compared with itself, dressed up as
    # a finding.
    text = cr._sampling_disclosure(_disclosure_input(
        sample_ratings=[5, 4, 2],
        quotes=["q1"],
    ))

    assert "MEAN COMPARISON" not in text
    assert "SAMPLE RETURNED: 3 reviews with review text (5.0-star x1, 4.0-star x1, 2.0-star x1)" in text


def test_sampling_disclosure_no_ratings_at_all_says_none_were_exposed():
    # Loox exposes neither per-review ratings nor a histogram. The record has
    # to say the ratings are absent, not stay silent (silence reads as
    # "nothing noteworthy") and not imply they were all fine.
    text = cr._sampling_disclosure(_disclosure_input(quotes=["q1", "q2"]))

    assert "SAMPLE RETURNED: no per-review ratings exposed by this platform." in text
    assert "reviews with review text" not in text
    assert "%" not in text


def test_sampling_disclosure_reports_counts_per_band_not_distinct_values():
    # `{5, 4, 3}` would tell a reader the sample spanned three bands but not
    # whether one of 30 or seven of 30 were 3-star -- the difference between
    # "an outlier" and "a fifth of recent buyers". Counts, not a set.
    text = cr._sampling_disclosure(_disclosure_input(
        sample_ratings=[5] * 18 + [4] * 5 + [3] * 7,
        quotes=["q1", "q2", "q3"],
    ))

    assert ("SAMPLE RETURNED: 30 reviews with review text "
            "(5.0-star x18, 4.0-star x5, 3.0-star x7); 3 quoted below") in text


def test_sampling_disclosure_counts_string_ratings_and_drops_none_and_booleans():
    # REGRESSION GUARD for a contradiction inside a single evidence record:
    # the quote selector coerced string ratings happily and emitted a rating
    # per quote, while the disclosure's isinstance(int, float) filter threw
    # them away and wrote "no per-review ratings exposed by this platform"
    # into the same record -- a false statement about the platform. Both now
    # go through _as_rating.
    #
    # bool is an int subclass, so `True` would otherwise be tallied as a
    # 1-star review and invent criticism no customer wrote.
    text = cr._sampling_disclosure(_disclosure_input(
        sample_ratings=[5, None, "4", True, 5],
        quotes=["q1"],
    ))

    assert "SAMPLE RETURNED: 3 reviews with review text (5.0-star x2, 4.0-star x1)" in text
    assert "no per-review ratings exposed" not in text
    assert "1.0-star" not in text


def test_sampling_disclosure_zero_frequency_histogram_does_not_divide_by_zero():
    # A platform that returns a histogram whose frequencies are all zero (a
    # brand-new product) must degrade to "not published", not raise --
    # _sampling_disclosure runs outside any try block in the write path, so a
    # ZeroDivisionError here aborts the whole collection run.
    text = cr._sampling_disclosure(_disclosure_input(
        population_histogram={5: 0, 4: 0, 3: 0, 2: 0, 1: 0},
        sample_ratings=[5, 3],
        quotes=["q1"],
    ))

    assert "PUBLISHED-REVIEW DISTRIBUTION: not published by this platform." in text
    assert "%" not in text
    assert "MEAN COMPARISON" not in text


@pytest.mark.parametrize(
    "overrides",
    [
        {"population_histogram": {5: 240, 4: 31, 3: 20, 2: 7, 1: 2}, "sample_ratings": [5, 4, 3]},
        {"population_histogram": {5: 10}, "sample_ratings": [5, 5]},
        {"sample_ratings": [5, 5, 5]},
        {"sample_ratings": [5, 3]},
        {"population_histogram": {5: 0}, "sample_ratings": []},
        {},
    ],
    ids=["histogram+multiband", "histogram+all5", "all5-no-histogram",
         "multiband-no-histogram", "empty-histogram", "no-ratings"],
)
def test_sampling_disclosure_every_branch_is_facts_only(overrides):
    # The design invariant of the rewrite, checked on every arm rather than
    # the one that happened to be edited: provenance and counts, no verdicts.
    # Evidence text that editorialises can be cited back as evidence.
    text = cr._sampling_disclosure(_disclosure_input(quotes=["q1"], **overrides))

    assert text.startswith("SAMPLING FRAME: ")
    assert "PUBLISHED-REVIEW DISTRIBUTION" in text
    assert "SAMPLE RETURNED" in text
    for phrase in _INTERPRETIVE_PHRASES:
        assert phrase.lower() not in text.lower(), f"interpretive phrase leaked into evidence text: {phrase!r}"


def test_sampling_disclosure_reports_the_sampling_frame_it_was_given():
    # The frame is where recency/ordering provenance lives now ("most recent",
    # "chronological order", "order not disclosed by the platform"), so it
    # must be passed through verbatim rather than summarised.
    text = cr._sampling_disclosure(_disclosure_input(
        sampling_frame="most recent reviews for the store's first listed product, chronological order",
    ))

    assert text.startswith(
        "SAMPLING FRAME: most recent reviews for the store's first listed product, "
        "chronological order."
    )


def test_sampling_disclosure_says_not_recorded_when_no_frame_is_supplied():
    # Never silently omit the frame: a record with no provenance line reads
    # as though provenance was checked and was unremarkable.
    text = cr._sampling_disclosure({"quotes": [], "sample_ratings": []})

    assert text.startswith("SAMPLING FRAME: not recorded.")


# ---------------------------------------------------------------------------
# 11b. _as_rating -- the shared parser that stops the quote selector and the
#      disclosure from disagreeing about whether a platform exposes ratings.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "raw,expected",
    [
        (5, 5.0),
        (4.5, 4.5),
        ("3", 3.0),
        ("4.0", 4.0),
        (None, None),
        (True, None),    # bool is an int subclass -- must NOT become 1.0
        (False, None),
        ("", None),
        ("bad", None),
        ([], None),
    ],
)
def test_as_rating_parses_or_rejects(raw, expected):
    assert cr._as_rating(raw) == expected


def test_disclosure_and_quote_selector_agree_that_string_ratings_are_ratings():
    # The pairing the shared parser exists to guarantee, asserted as a pair:
    # if the selector can order by a rating, the disclosure must count it.
    string_rated = [{"rating": "5"}, {"rating": "3"}, {"rating": "4"}]

    picked = cr._spread_across_ratings(string_rated, lambda r: r["rating"])
    text = cr._sampling_disclosure(_disclosure_input(
        sample_ratings=[r["rating"] for r in string_rated], quotes=["q1"],
    ))

    assert [r["rating"] for r in picked] == ["3", "4", "5"]  # numeric order, not lexicographic
    assert "3 reviews with review text (5.0-star x1, 4.0-star x1, 3.0-star x1)" in text




# ---------------------------------------------------------------------------
# 12. _spread_across_ratings -- quote selection. `reviews[:4]` off a
#     positively-sorted feed is what produced three review records containing
#     zero criticism; this picks one review per rating band, worst first.
# ---------------------------------------------------------------------------

def _rated(rating, tag):
    return {"rating": rating, "tag": tag}


def _rating_of(r):
    return r["rating"]


def test_spread_across_ratings_empty_list():
    assert cr._spread_across_ratings([], _rating_of) == []


def test_spread_across_ratings_all_none_ratings_returns_them_all():
    reviews = [_rated(None, "a"), _rated(None, "b"), _rated(None, "c")]

    picked = cr._spread_across_ratings(reviews, _rating_of)

    # One band (None), then the fill phase adds the rest -- nothing is lost
    # just because the platform exposes no ratings (Loox does not).
    assert [r["tag"] for r in picked] == ["a", "b", "c"]


def test_spread_across_ratings_mixed_none_and_ints_sorts_none_last():
    reviews = [_rated(None, "none"), _rated(5, "five"), _rated(2, "two")]

    picked = cr._spread_across_ratings(reviews, _rating_of)

    assert [r["tag"] for r in picked] == ["two", "five", "none"]


def test_spread_across_ratings_mixed_types_do_not_raise_and_sort_sensibly():
    # REGRESSION GUARD: ratings come from third-party APIs whose field types
    # are not guaranteed across shops, and this function runs OUTSIDE the
    # fetchers' try blocks -- so a bare `sorted()` over {5, "3", None, "bad"}
    # raising TypeError aborted the entire collection run for every
    # storefront, not just the quirky one.
    reviews = [_rated(5, "int5"), _rated("3", "str3"), _rated(None, "none"), _rated("bad", "unparseable")]

    picked = cr._spread_across_ratings(reviews, _rating_of)

    # String digits sort NUMERICALLY (so "3" is worse than 5 and is quoted
    # first, not lexicographically misplaced); unparseable values sort after
    # every real rating; None sorts last of all.
    assert [r["tag"] for r in picked] == ["str3", "int5", "unparseable", "none"]


def test_spread_across_ratings_orders_worst_rating_first():
    reviews = [_rated(5, "a"), _rated(5, "b"), _rated(4, "c"), _rated(1, "d")]

    picked = cr._spread_across_ratings(reviews, _rating_of)

    assert [r["rating"] for r in picked[:3]] == [1, 4, 5]
    assert picked[0]["tag"] == "d"


def test_spread_across_ratings_limit_truncates_from_the_top_keeping_the_worst():
    # More bands than the limit: the bands that get dropped must be the BEST
    # ones. Truncating the other way is the original bug in a new costume.
    reviews = [_rated(r, f"r{r}") for r in (5, 4, 3, 2, 1)]

    picked = cr._spread_across_ratings(reviews, _rating_of, limit=3)

    assert [r["rating"] for r in picked] == [1, 2, 3]


def test_spread_across_ratings_fewer_bands_than_limit_fills_from_remaining():
    reviews = [
        _rated(5, "a"), _rated(5, "b"), _rated(5, "c"),
        _rated(4, "d"), _rated(4, "e"),
    ]

    picked = cr._spread_across_ratings(reviews, _rating_of, limit=4)

    # Two bands -> representatives "d" (4-star) and "a" (5-star), then the
    # fill phase tops up to the limit in original order.
    assert [r["tag"] for r in picked] == ["d", "a", "b", "c"]


def test_spread_across_ratings_never_re_emits_a_band_representative():
    # The fill phase walks the ORIGINAL list, which already contains the
    # reviews chosen as band representatives. Without the `seen` check the
    # worst review -- the one the whole function exists to protect -- gets
    # quoted twice and crowds out a distinct one.
    reviews = [_rated(r, f"t{i}") for i, r in enumerate([5, 5, 5, 5, 4, 4, 3, 2, 1])]

    picked = cr._spread_across_ratings(reviews, _rating_of, limit=20)

    tags = [r["tag"] for r in picked]
    assert len(tags) == len(set(tags)) == len(reviews)
    assert tags[:5] == ["t8", "t7", "t6", "t4", "t0"]  # 1,2,3,4,5-star reps


# ---------------------------------------------------------------------------
# 13. THE ANTI-INFLATION GATE. generate_generic_review_evidence called TWICE.
#
#     Spec section 10: evidence_strength = mean(relevance) * min(1, n/10),
#     i.e. it counts RECORDS. Appending on re-collection therefore lets
#     anyone raise a customer-facing confidence number by re-running a
#     script -- measured, when the prose-prefix matcher broke: 42 -> 67.5 ->
#     84.5 across three runs with no new facts. Nothing pinned this because
#     no test had ever called the function more than once.
# ---------------------------------------------------------------------------

def _single_brand_run(monkeypatch, tmp_path, slug, total, rating=4.8, quote='"Jane": "Great product"'):
    """Wire up one storefront ("Brand A") that collects successfully, and run
    the generator. `total` varies per run so a replacement is distinguishable
    from a no-op."""
    monkeypatch.setattr(cr, "ROOT", tmp_path)
    domains = {"brand_a": {"domain": "brand-a.com", "role": "client_brand", "name": "Brand A"}}
    monkeypatch.setattr(cr, "resolve_domains_for_project", lambda project_slug: domains)
    monkeypatch.setattr(
        cr, "collect_reviews_for_brand",
        lambda domain, brand_name: {
            "platform": "judge.me",
            "total": total,
            "rating": rating,
            "quotes": [quote],
            "sample_ratings": [5, 3],
            "population_histogram": {5: 90, 3: 10},
            "sampling_frame": "most recent reviews",
            "brand_name": "Brand A",
        },
    )
    monkeypatch.setattr(cr, "sync_db", lambda db_file, project=None: None)
    cr.generate_generic_review_evidence(slug)


def test_generate_generic_review_evidence_twice_replaces_in_place_and_does_not_duplicate(monkeypatch, tmp_path):
    slug = "acme-widgets"
    data_dir = _make_project_dir(tmp_path, slug)
    evidence_path = data_dir / "evidence.json"

    _single_brand_run(monkeypatch, tmp_path, slug, total=120)
    after_first = json.loads(evidence_path.read_text())

    assert len(after_first) == 1
    first_id = after_first[0]["evidence_id"]
    assert first_id == "ev-real-001"
    assert "120 total reviews" in after_first[0]["content"]

    # SECOND RUN, same storefront, refreshed numbers.
    _single_brand_run(monkeypatch, tmp_path, slug, total=131)
    after_second = json.loads(evidence_path.read_text())

    # 1. Record count unchanged -- this is the assertion that pins
    #    evidence_strength against re-run inflation.
    assert len(after_second) == 1
    # 2. evidence_id preserved, so extracted drivers citing it still resolve.
    assert after_second[0]["evidence_id"] == first_id
    # 3. Content actually refreshed (not a stale record left in place, which
    #    would pass a count-only assertion just as happily).
    assert "131 total reviews" in after_second[0]["content"]
    assert "120 total reviews" not in after_second[0]["content"]
    # 4. Exactly one tagged record for this storefront, not two.
    assert sum(cr._storefront_tag("Brand A", "judge.me") in r["content"] for r in after_second) == 1


def test_generate_generic_review_evidence_replace_preserves_unrelated_records(monkeypatch, tmp_path):
    slug = "acme-widgets"
    pre_existing = [
        _audit_record("ev-real-001", "a pricing record", source="shopify_pricing"),
        _audit_record("ev-real-002", f"Brand Z reviews. {cr._storefront_tag('Brand Z', 'loox.io')}"),
    ]
    data_dir = _make_project_dir(tmp_path, slug, existing_evidence=pre_existing)
    evidence_path = data_dir / "evidence.json"

    _single_brand_run(monkeypatch, tmp_path, slug, total=120)
    _single_brand_run(monkeypatch, tmp_path, slug, total=121)
    saved = json.loads(evidence_path.read_text())

    # 2 pre-existing + 1 for Brand A, still 3 after the second run.
    assert len(saved) == 3
    assert [r["evidence_id"] for r in saved] == ["ev-real-001", "ev-real-002", "ev-real-003"]
    # Brand Z's record belongs to a storefront that collected nothing this
    # run: kept verbatim (better stale real data than none), never rewritten.
    assert saved[1]["content"] == pre_existing[1]["content"]
    assert saved[0]["content"] == pre_existing[0]["content"]


@pytest.mark.parametrize(
    "legacy_content",
    [
        "Verified customer reviews for Brand A via its own public judge.me API (99 total reviews, 4.7/5.0).",
        "Customer reviews for Brand A via its own public judge.me API (99 total reviews, 4.7/5.0).",
    ],
    ids=["original-prose", "intermediate-prose"],
)
def test_generate_generic_review_evidence_migrates_legacy_untagged_record_in_place(
    monkeypatch, tmp_path, legacy_content
):
    # Committed project evidence.json files contain records written before
    # the structural tag existed, under two different prose templates. The
    # FIRST run after the tag landed must replace them, not append alongside
    # them -- otherwise every existing project silently doubles its review
    # records (and its evidence_strength) on next collection.
    slug = "acme-widgets"
    legacy = [_audit_record("ev-real-042", legacy_content)]
    data_dir = _make_project_dir(tmp_path, slug, existing_evidence=legacy)
    evidence_path = data_dir / "evidence.json"

    _single_brand_run(monkeypatch, tmp_path, slug, total=120)
    saved = json.loads(evidence_path.read_text())

    assert len(saved) == 1
    assert saved[0]["evidence_id"] == "ev-real-042"  # id preserved across the migration
    assert "120 total reviews" in saved[0]["content"]
    assert cr._storefront_tag("Brand A", "judge.me") in saved[0]["content"]
    assert legacy_content not in saved[0]["content"]

    # And the now-tagged record is matched by the tag on the run after that,
    # so the migration is a one-time event rather than a permanent reliance
    # on the legacy fallbacks.
    _single_brand_run(monkeypatch, tmp_path, slug, total=122)
    saved_again = json.loads(evidence_path.read_text())
    assert len(saved_again) == 1
    assert saved_again[0]["evidence_id"] == "ev-real-042"
    assert "122 total reviews" in saved_again[0]["content"]


def test_generate_generic_review_evidence_record_carries_the_sampling_disclosure(monkeypatch, tmp_path):
    # The statistical claims _sampling_disclosure produces must actually reach
    # the record -- a disclosure function nobody calls protects nothing.
    slug = "acme-widgets"
    data_dir = _make_project_dir(tmp_path, slug)

    _single_brand_run(monkeypatch, tmp_path, slug, total=120)
    content = json.loads((data_dir / "evidence.json").read_text())[0]["content"]

    assert "SAMPLING FRAME: most recent reviews." in content
    assert "PUBLISHED-REVIEW DISTRIBUTION (100 reviews published on this platform" in content
    assert "SAMPLE RETURNED: 2 reviews with review text (5.0-star x1, 3.0-star x1)" in content
    # 10 of 100 published reviews are 3-star -> 10.00%, not a made-up figure,
    # and labelled with the denominator it is a share of.
    assert "10.00% of those published reviews are rated 3-star or below." in content
    assert "of customers" not in content
    # Facts only: the record must not carry the collector's own verdicts,
    # which a driver could then cite back as though it were collected data.
    for phrase in _INTERPRETIVE_PHRASES:
        assert phrase.lower() not in content.lower()
