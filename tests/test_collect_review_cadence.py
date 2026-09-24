"""Tests for scripts/collect_review_cadence.py -- the peer review-cadence
collector that revives `competitive_support`.

NO TEST HERE MAKES A REAL NETWORK CALL. Following the house pattern in
`tests/test_collect_reviews.py`: functions that fetch directly have
`urllib.request.urlopen` monkeypatched with `FakeHTTPResponse`, while the
orchestration layers (`review_dates_for_storefront`, `collect_for_project`)
instead monkeypatch the lower-level functions they call, so each layer is
isolated from the one below it.

Two pins here guard failures that are silent rather than loud:

  * `test_judgeme_request_url_pins_sort_by_and_per_page` -- the Judge.me
    widget defaults to HIGHEST-RATED, not newest, and caps the response at 3
    reviews. Drop `sort_by` or `per_page` and the call still succeeds, still
    returns dates, and the resulting cadence is meaningless. Nothing else in
    the system would notice.
  * `test_bucket_by_window_boundaries_and_future_dates` -- the 0-29 / 30-59
    window edges are shared with the spec's social-velocity signal so the
    two stay comparable, and a future-dated review must be counted in
    NEITHER bucket rather than silently inflating the recent window.
"""

import json
from datetime import date

import scripts.collect_review_cadence as crc


class FakeHTTPResponse:
    """Stand-in for the object `urllib.request.urlopen(...)` returns when used
    as a context manager -- same shape as in tests/test_collect_reviews.py."""

    def __init__(self, payload: bytes):
        self._payload = payload

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _forbid(label):
    """A callable that fails the test loudly if it is ever invoked."""

    def _inner(*args, **kwargs):
        raise AssertionError(f"{label} should not have been called")

    return _inner


def _json_response(obj) -> FakeHTTPResponse:
    return FakeHTTPResponse(json.dumps(obj).encode())


REF = date(2026, 9, 21)


def _days_before(n: int) -> date:
    return date.fromordinal(REF.toordinal() - n)


def _mdY(n_days_ago: int) -> str:
    """A stamped.io-format date string (%m/%d/%Y) n days before REF."""
    return _days_before(n_days_ago).strftime("%m/%d/%Y")


# ---------------------------------------------------------------------------
# 1. bucket_by_window -- pure function, exact window boundaries
# ---------------------------------------------------------------------------

def test_bucket_by_window_boundaries_and_future_dates():
    dates = [
        _days_before(0),    # today            -> recent (inclusive lower edge)
        _days_before(29),   # last recent day  -> recent (inclusive upper edge)
        _days_before(30),   # first prior day  -> prior
        _days_before(59),   # last prior day   -> prior
        _days_before(60),   # too old          -> neither
        _days_before(-1),   # FUTURE-dated     -> neither
    ]

    recent, prior = crc.bucket_by_window(dates, REF)

    assert (recent, prior) == (2, 2)


def test_bucket_by_window_future_dated_review_is_counted_in_neither_bucket():
    # A clock-skewed or timezone-shifted review date must not be treated as
    # "posted today". `0 <= age` is what enforces that; without the lower
    # bound a future date would land in the recent window and manufacture
    # acceleration out of nothing.
    recent, prior = crc.bucket_by_window([_days_before(-5), _days_before(-100)], REF)

    assert (recent, prior) == (0, 0)


def test_bucket_by_window_empty_and_all_stale():
    assert crc.bucket_by_window([], REF) == (0, 0)
    assert crc.bucket_by_window([_days_before(60), _days_before(400)], REF) == (0, 0)


def test_bucket_by_window_counts_each_date_once():
    dates = [_days_before(1)] * 7 + [_days_before(40)] * 4
    assert crc.bucket_by_window(dates, REF) == (7, 4)


# ---------------------------------------------------------------------------
# 2. _stamped_review_dates -- urllib.request.urlopen monkeypatched
# ---------------------------------------------------------------------------

def test_stamped_review_dates_paginates_until_an_empty_batch(monkeypatch):
    pages = {
        1: [{"reviewDate": _mdY(1)}, {"reviewDate": _mdY(2)}],
        2: [{"reviewDate": _mdY(35)}],
        3: [],  # empty batch stops the loop
    }
    seen = []

    def fake_urlopen(req, timeout=10):
        url = req.full_url
        assert "shop=acme.myshopify.com" in url
        page = int(url.split("&page=")[1])
        seen.append(page)
        return _json_response({"data": pages.get(page, [{"reviewDate": _mdY(1)}])})

    monkeypatch.setattr(crc.urllib.request, "urlopen", fake_urlopen)

    dates = crc._stamped_review_dates("acme.myshopify.com")

    assert seen == [1, 2, 3]  # stops at the empty page, does not run to MAX_PAGES
    assert dates == [_days_before(1), _days_before(2), _days_before(35)]


def test_stamped_review_dates_mid_pagination_failure_discards_the_partial_sample(monkeypatch):
    # Reviews come back NEWEST FIRST, so a failure partway through leaves the
    # RECENT window complete and the PRIOR window truncated. Keeping that
    # partial sample would fabricate positive acceleration out of a flat
    # store -- a bias that only ever points one way. The peer is reported as
    # unmeasurable instead. Nothing raises.
    def fake_urlopen(req, timeout=10):
        if "&page=1" in req.full_url:
            return _json_response({"data": [{"reviewDate": _mdY(3)}, {"reviewDate": _mdY(4)}]})
        raise TimeoutError("simulated stamped.io failure on page 2")

    monkeypatch.setattr(crc.urllib.request, "urlopen", fake_urlopen)

    assert crc._stamped_review_dates("acme.myshopify.com") == []


def test_stamped_review_dates_first_page_failure_returns_empty(monkeypatch):
    monkeypatch.setattr(
        crc.urllib.request, "urlopen",
        lambda req, timeout=10: (_ for _ in ()).throw(TimeoutError("total failure")),
    )

    assert crc._stamped_review_dates("acme.myshopify.com") == []


def test_stamped_review_dates_skips_unparseable_and_missing_dates(monkeypatch):
    batch = [
        {"reviewDate": _mdY(1)},
        {"reviewDate": "2026-09-20"},   # ISO, not %m/%d/%Y -> ValueError -> skipped
        {"reviewDate": "not a date"},   # garbage -> skipped
        {"reviewDate": ""},             # falsy -> skipped
        {"rating": 5},                  # key absent -> skipped
        {"reviewDate": _mdY(40)},
    ]

    def fake_urlopen(req, timeout=10):
        if "page=1" in req.full_url:
            return _json_response({"data": batch})
        return _json_response({"data": []})

    monkeypatch.setattr(crc.urllib.request, "urlopen", fake_urlopen)

    dates = crc._stamped_review_dates("acme.myshopify.com")

    # Only the two parseable dates survive; the bad rows are dropped, not
    # crashed on and not defaulted to "today".
    assert dates == [_days_before(1), _days_before(40)]


def test_stamped_review_dates_stops_at_max_pages(monkeypatch):
    calls = {"n": 0}

    def fake_urlopen(req, timeout=10):
        calls["n"] += 1
        return _json_response({"data": [{"reviewDate": _mdY(1)}]})

    monkeypatch.setattr(crc.urllib.request, "urlopen", fake_urlopen)

    dates = crc._stamped_review_dates("acme.myshopify.com")

    assert calls["n"] == crc.MAX_PAGES
    assert len(dates) == crc.MAX_PAGES


# ---------------------------------------------------------------------------
# 3. _judgeme_review_dates -- per-product widget, pooled across products
# ---------------------------------------------------------------------------

def test_judgeme_request_url_pins_sort_by_and_per_page(monkeypatch):
    # SILENT-FAILURE GUARD. Without `sort_by` the widget returns
    # highest-rated reviews rather than newest, so the "cadence" would be a
    # sample of a store's best reviews from any era -- a meaningless number
    # that still looks like a real one. Without `per_page` the response caps
    # at 3 reviews, so a store with thousands of reviews reads as dormant.
    # Neither regression raises, so both are pinned here.
    widget_urls = []

    def fake_urlopen(req, timeout=10):
        url = req.full_url
        if "products.json" in url:
            return _json_response({"products": [{"id": 111}]})
        widget_urls.append(url)
        return _json_response({"reviews": []})

    monkeypatch.setattr(crc.urllib.request, "urlopen", fake_urlopen)

    crc._judgeme_review_dates("acme.com", "acme.myshopify.com")

    assert widget_urls, "the judge.me widget was never called"
    for url in widget_urls:
        assert "sort_by=most_recent" in url, url
        assert "per_page=" in url, url
        assert "per_page=3&" not in url and not url.endswith("per_page=3"), url
        assert "product_id=111" in url
        assert "shop_domain=acme.myshopify.com" in url


def test_judgeme_review_dates_pools_across_products(monkeypatch):
    per_product = {
        111: [{"created_at": "2026-09-20T10:00:00Z"}],
        222: [{"created_at": "2026-08-15T09:30:00-04:00"}, {"created_at": "2026-09-01T00:00:00Z"}],
    }

    def fake_urlopen(req, timeout=10):
        url = req.full_url
        if "products.json" in url:
            return _json_response({"products": [{"id": 111}, {"id": 222}]})
        pid = int(url.split("product_id=")[1].split("&")[0])
        page = int(url.split("&page=")[1])
        return _json_response({"reviews": per_product[pid] if page == 1 else []})

    monkeypatch.setattr(crc.urllib.request, "urlopen", fake_urlopen)

    dates = crc._judgeme_review_dates("acme.com", "acme.myshopify.com")

    # Dates from BOTH products are pooled, parsed out of ISO-8601 with the
    # Z/offset suffixes the real API returns.
    assert dates == [date(2026, 9, 20), date(2026, 8, 15), date(2026, 9, 1)]


def test_judgeme_review_dates_skips_product_without_an_id(monkeypatch):
    queried_ids = []

    def fake_urlopen(req, timeout=10):
        url = req.full_url
        if "products.json" in url:
            return _json_response({"products": [{"title": "no id here"}, {"id": 0}, {"id": 333}]})
        queried_ids.append(url.split("product_id=")[1].split("&")[0])
        return _json_response({"reviews": []})

    monkeypatch.setattr(crc.urllib.request, "urlopen", fake_urlopen)

    crc._judgeme_review_dates("acme.com", "acme.myshopify.com")

    # The id-less product and the falsy id=0 are both skipped rather than
    # producing a `product_id=None` request.
    assert queried_ids == ["333"]


def test_judgeme_review_dates_products_fetch_failure_returns_empty(monkeypatch):
    def fake_urlopen(req, timeout=10):
        if "products.json" in req.full_url:
            raise TimeoutError("simulated products.json failure")
        raise AssertionError("the widget must not be called when the catalog fetch fails")

    monkeypatch.setattr(crc.urllib.request, "urlopen", fake_urlopen)

    assert crc._judgeme_review_dates("acme.com", "acme.myshopify.com") == []


def test_judgeme_widget_failure_discards_the_whole_pooled_sample(monkeypatch):
    # Same reasoning as the Stamped path: a widget failure on any product
    # leaves the pool skewed towards the recent window, so the entire sample
    # is dropped rather than returned partially complete. Dates already
    # collected from an earlier product are deliberately NOT kept.
    def fake_urlopen(req, timeout=10):
        url = req.full_url
        if "products.json" in url:
            return _json_response({"products": [{"id": 111}, {"id": 222}]})
        if "product_id=111" in url:
            page = int(url.split("&page=")[1])
            return _json_response({"reviews": [{"created_at": "2026-09-10T00:00:00Z"}] if page == 1 else []})
        raise TimeoutError("simulated widget failure for product 222")

    monkeypatch.setattr(crc.urllib.request, "urlopen", fake_urlopen)

    assert crc._judgeme_review_dates("acme.com", "acme.myshopify.com") == []


def test_judgeme_review_dates_skips_unparseable_created_at(monkeypatch):
    reviews = [
        {"created_at": "2026-09-10T00:00:00Z"},
        {"created_at": "yesterday"},   # unparseable -> skipped
        {"created_at": ""},            # falsy -> skipped
        {"rating": 5},                 # absent -> skipped
    ]

    def fake_urlopen(req, timeout=10):
        url = req.full_url
        if "products.json" in url:
            return _json_response({"products": [{"id": 111}]})
        page = int(url.split("&page=")[1])
        return _json_response({"reviews": reviews if page == 1 else []})

    monkeypatch.setattr(crc.urllib.request, "urlopen", fake_urlopen)

    assert crc._judgeme_review_dates("acme.com", "acme.myshopify.com") == [date(2026, 9, 10)]


# ---------------------------------------------------------------------------
# 4. review_dates_for_storefront -- platform routing. `_fetch_storefront_html`
#    is monkeypatched; platform detection and myshopify extraction run for
#    real against realistic markup.
# ---------------------------------------------------------------------------

def test_review_dates_for_storefront_html_fetch_failure(monkeypatch):
    monkeypatch.setattr(crc, "_fetch_storefront_html", lambda domain: None)
    monkeypatch.setattr(crc, "_stamped_review_dates", _forbid("_stamped_review_dates"))
    monkeypatch.setattr(crc, "_judgeme_review_dates", _forbid("_judgeme_review_dates"))

    assert crc.review_dates_for_storefront("acme.com", "Acme") == ([], None)


def test_review_dates_for_storefront_undetectable_platform(monkeypatch):
    monkeypatch.setattr(crc, "_fetch_storefront_html", lambda domain: "<html><h1>Plain store</h1></html>")
    monkeypatch.setattr(crc, "_stamped_review_dates", _forbid("_stamped_review_dates"))
    monkeypatch.setattr(crc, "_judgeme_review_dates", _forbid("_judgeme_review_dates"))

    assert crc.review_dates_for_storefront("acme.com", "Acme") == ([], None)


def test_review_dates_for_storefront_detected_but_unsupported_platform(monkeypatch):
    html = "<script>window.okendoReviewsWidgetOptions = {}</script> acme.myshopify.com"
    monkeypatch.setattr(crc, "_fetch_storefront_html", lambda domain: html)
    monkeypatch.setattr(crc, "_stamped_review_dates", _forbid("_stamped_review_dates"))
    monkeypatch.setattr(crc, "_judgeme_review_dates", _forbid("_judgeme_review_dates"))

    dates, platform = crc.review_dates_for_storefront("acme.com", "Acme")

    # The platform NAME is still reported (so the gap is visible), but no
    # dates are invented for it.
    assert dates == []
    assert platform is not None and "no generic extractor yet" in platform


def test_review_dates_for_storefront_loox_exposes_no_dates(monkeypatch):
    html = "<script src='https://loox.io/widget/AbC123'></script> acme.myshopify.com"
    monkeypatch.setattr(crc, "_fetch_storefront_html", lambda domain: html)
    monkeypatch.setattr(crc, "_stamped_review_dates", _forbid("_stamped_review_dates"))
    monkeypatch.setattr(crc, "_judgeme_review_dates", _forbid("_judgeme_review_dates"))

    dates, platform = crc.review_dates_for_storefront("acme.com", "Acme")

    # Loox is reported as unavailable, never guessed at.
    assert dates == []
    assert platform == "loox.io"


def test_review_dates_for_storefront_stamped_delegates_with_myshopify_domain(monkeypatch):
    html = "<div id='stamped-io-widget'>stamped.io</div> var shop='acme-store.myshopify.com';"
    monkeypatch.setattr(crc, "_fetch_storefront_html", lambda domain: html)
    captured = {}

    def fake_stamped(myshopify_domain):
        captured["domain"] = myshopify_domain
        return [_days_before(1), _days_before(40)]

    monkeypatch.setattr(crc, "_stamped_review_dates", fake_stamped)
    monkeypatch.setattr(crc, "_judgeme_review_dates", _forbid("_judgeme_review_dates"))

    dates, platform = crc.review_dates_for_storefront("acme.com", "Acme")

    assert captured["domain"] == "acme-store.myshopify.com"
    assert platform == "stamped.io"
    assert dates == [_days_before(1), _days_before(40)]


def test_review_dates_for_storefront_stamped_without_myshopify_domain(monkeypatch):
    monkeypatch.setattr(crc, "_fetch_storefront_html", lambda domain: "<div>stamped.io widget</div>")
    monkeypatch.setattr(crc, "_stamped_review_dates", _forbid("_stamped_review_dates"))

    assert crc.review_dates_for_storefront("acme.com", "Acme") == ([], "stamped.io")


def test_review_dates_for_storefront_judgeme_delegates_with_both_domains(monkeypatch):
    html = "<script src='https://cdn.judge.me/widget.js'></script> acme-store.myshopify.com"
    monkeypatch.setattr(crc, "_fetch_storefront_html", lambda domain: html)
    captured = {}

    def fake_judgeme(domain, myshopify_domain):
        captured.update(domain=domain, myshopify=myshopify_domain)
        return [_days_before(2)]

    monkeypatch.setattr(crc, "_judgeme_review_dates", fake_judgeme)
    monkeypatch.setattr(crc, "_stamped_review_dates", _forbid("_stamped_review_dates"))

    dates, platform = crc.review_dates_for_storefront("acme.com", "Acme")

    assert captured == {"domain": "acme.com", "myshopify": "acme-store.myshopify.com"}
    assert platform == "judge.me"
    assert dates == [_days_before(2)]


# ---------------------------------------------------------------------------
# 5. collect_for_project -- peers only, non-measurable peers omitted entirely
# ---------------------------------------------------------------------------

_DOMAINS = {
    "acme_widgets": {"domain": "acme.com", "role": "client_brand", "name": "Acme Widgets"},
    "peer_a": {"domain": "peer-a.com", "role": "competitor_peer", "name": "Peer A"},
    "peer_b": {"domain": "peer-b.com", "role": "competitor_peer", "name": "Peer B"},
}


def _full_span_dates():
    """A sample that actually reaches back past the prior window, which is
    what `collect_for_project` now requires before it will trust a peer."""
    return [_days_before(1), _days_before(20), _days_before(35), _days_before(70)]


def test_collect_for_project_skips_the_client_brand(monkeypatch):
    monkeypatch.setattr(crc, "resolve_domains_for_project", lambda slug: _DOMAINS)
    visited = []

    def fake_dates(domain, brand_name):
        visited.append(domain)
        return _full_span_dates(), "stamped.io"

    monkeypatch.setattr(crc, "review_dates_for_storefront", fake_dates)

    result = crc.collect_for_project("acme-widgets", reference_date=REF)

    # The client's own storefront is never measured -- this signal is about
    # PEER momentum, and including the client would inflate the denominator
    # with a brand that is not a competitor.
    assert "acme.com" not in visited
    assert sorted(visited) == ["peer-a.com", "peer-b.com"]
    assert set(result["peers"]) == {"peer_a", "peer_b"}


def test_collect_for_project_omits_peers_with_no_dates_rather_than_recording_zero(monkeypatch):
    monkeypatch.setattr(crc, "resolve_domains_for_project", lambda slug: _DOMAINS)

    def fake_dates(domain, brand_name):
        if domain == "peer-a.com":
            return _full_span_dates(), "stamped.io"
        return [], "loox.io"  # peer B: platform known, but no dates derivable

    monkeypatch.setattr(crc, "review_dates_for_storefront", fake_dates)

    result = crc.collect_for_project("acme-widgets", reference_date=REF)

    # peer_b is ABSENT, not present with recent=0/prior=0. A zero would read
    # as "measured, and dead"; per Spec section 10 an unmeasurable peer must
    # drop out of the denominator instead.
    assert list(result["peers"]) == ["peer_a"]
    assert "peer_b" not in result["peers"]


def test_collect_for_project_buckets_counts_from_the_actual_dates(monkeypatch):
    monkeypatch.setattr(crc, "resolve_domains_for_project", lambda slug: {
        "peer_a": {"domain": "peer-a.com", "role": "competitor_peer", "name": "Peer A"},
    })
    dates = [_days_before(0), _days_before(29), _days_before(30), _days_before(59), _days_before(300)]
    monkeypatch.setattr(crc, "review_dates_for_storefront", lambda d, n: (dates, "stamped.io"))

    peer = crc.collect_for_project("acme-widgets", reference_date=REF)["peers"]["peer_a"]

    # The recorded counts are DERIVED from the fetched dates, not copied from
    # anywhere: 2 in each window, and the 300-day-old review in neither --
    # though it still counts towards reviews_sampled, which is the honest
    # description of how much data the windows were cut from.
    assert peer["recent_0_29d"] == 2
    assert peer["prior_30_59d"] == 2
    assert peer["reviews_sampled"] == 5
    assert peer["platform"] == "stamped.io"
    assert peer["domain"] == "peer-a.com"
    assert peer["competitor"] == "peer_a"
    # How far back the sample actually reaches is recorded alongside the
    # counts, so a reader can tell a complete comparison window from a
    # pagination-capped one without re-running the collector.
    assert peer["oldest_review_date"] == _days_before(300).isoformat()
    assert peer["sample_spans_days"] == 300


def test_collect_for_project_windows_match_the_spec_social_velocity_windows():
    # The whole point of reusing 0-29 / 30-59 and the >= 3 minimum is that
    # the substitute signal stays comparable to the spec one it stands in
    # for. If either module's constants drift, the comparison quietly stops
    # being valid, so they are asserted equal here.
    from intelligence.velocity import MIN_POSTS_PER_WINDOW

    assert crc.RECENT_MAX_AGE_DAYS == 29
    assert (crc.PRIOR_MIN_AGE_DAYS, crc.PRIOR_MAX_AGE_DAYS) == (30, 59)
    assert crc.MIN_PER_WINDOW == MIN_POSTS_PER_WINDOW == 3


# ---------------------------------------------------------------------------
# 6. The sample-span gate: a store busy enough to exhaust the pagination cap
#    inside 30 days has a COMPLETE recent window and a TRUNCATED prior one,
#    which manufactures positive acceleration out of a flat store. The bias
#    only ever points one way, so such a peer must be excluded, not recorded.
# ---------------------------------------------------------------------------

def _collect_with_dates(monkeypatch, dates):
    monkeypatch.setattr(crc, "resolve_domains_for_project", lambda slug: {
        "peer_a": {"domain": "peer-a.com", "role": "competitor_peer", "name": "Peer A"},
    })
    monkeypatch.setattr(crc, "review_dates_for_storefront", lambda d, n: (dates, "stamped.io"))
    return crc.collect_for_project("acme-widgets", reference_date=REF)


def test_collect_for_project_excludes_a_sample_that_never_reaches_the_prior_window(monkeypatch):
    # 40 reviews, all inside 20 days: recent=40, prior=0. Recorded naively
    # this peer looks like it went from nothing to 40 reviews a month.
    dates = [_days_before(i % 20) for i in range(40)]

    result = _collect_with_dates(monkeypatch, dates)

    assert result["peers"] == {}


def test_collect_for_project_span_gate_boundary_is_inclusive_at_59_days(monkeypatch):
    # 58 days back is not enough; 59 (the last day of the prior window) is.
    just_short = [_days_before(0), _days_before(35), _days_before(58)]
    exact = [_days_before(0), _days_before(35), _days_before(59)]

    assert _collect_with_dates(monkeypatch, just_short)["peers"] == {}

    peers = _collect_with_dates(monkeypatch, exact)["peers"]
    assert peers["peer_a"]["sample_spans_days"] == 59
    assert peers["peer_a"]["recent_0_29d"] == 1
    assert peers["peer_a"]["prior_30_59d"] == 2


def test_collect_for_project_span_gate_excludes_rather_than_recording_zeros(monkeypatch):
    # The excluded peer must be ABSENT. Writing it with prior_30_59d=0 would
    # be read downstream as "measured, prior window empty" and would still
    # produce a cadence verdict off a truncated sample.
    result = _collect_with_dates(monkeypatch, [_days_before(1), _days_before(2)])

    assert "peer_a" not in result["peers"]
    assert result["peers"] == {}


def test_collect_for_project_output_carries_reference_date_window_and_disclaimer(monkeypatch):
    monkeypatch.setattr(crc, "resolve_domains_for_project", lambda slug: _DOMAINS)
    monkeypatch.setattr(crc, "review_dates_for_storefront", lambda d, n: (_full_span_dates(), "stamped.io"))

    result = crc.collect_for_project("acme-widgets", reference_date=REF)

    assert set(result["peers"]) == {"peer_a", "peer_b"}
    assert result["project"] == "acme-widgets"
    # The reference date is recorded so the windows can be re-derived later;
    # without it the counts are uninterpretable a month from now.
    assert result["reference_date"] == "2026-09-21"
    assert result["window"] == {
        "recent_days": [0, crc.RECENT_MAX_AGE_DAYS],
        "prior_days": [crc.PRIOR_MIN_AGE_DAYS, crc.PRIOR_MAX_AGE_DAYS],
        "min_per_window": crc.MIN_PER_WINDOW,
    }
    # The anti-laundering disclaimer travels with the DATA, not only with the
    # basis strings computed from it, so a consumer reading the file alone
    # cannot mistake this for the spec's social-engagement velocity.
    assert "review cadence" in result["signal"].lower()
    assert "NOT the spec's social-engagement" in result["signal"]
    assert "theme-agnostic" in result["signal"]


def test_collect_for_project_with_no_peers_returns_an_empty_peers_map(monkeypatch):
    monkeypatch.setattr(crc, "resolve_domains_for_project", lambda slug: {
        "acme_widgets": {"domain": "acme.com", "role": "client_brand", "name": "Acme Widgets"},
    })
    monkeypatch.setattr(crc, "review_dates_for_storefront", _forbid("review_dates_for_storefront"))

    result = crc.collect_for_project("acme-widgets", reference_date=REF)

    assert result["peers"] == {}
    assert result["signal"]  # the disclaimer is present even on an empty run
