"""M6 CLI: the prompt/validate path, not the terminal I/O itself."""

from api.cli import collect_one

ANSWERS = iter([
    "competitor_a",   # competitor
    "instagram",      # platform
    "12345",          # post_id
    "satiety",        # theme
    "short_video",    # format
    "2026-08-30",     # posted_at
    "412000",         # audience size
    "32400",          # likes
    "1268",           # comments
    "940",            # shares
    "2026-09-22",     # collected_at
    "https://www.instagram.com/p/PLACEHOLDER/",  # source_url
    "0.95",           # confidence
])


def test_collect_one_computes_worked_example_engagement_rate(monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _: next(ANSWERS))
    obs, competitor, platform, theme = collect_one(None, None, None)
    assert round(obs.engagement_rate, 3) == 0.084
    assert competitor == "competitor_a"
    assert platform == "instagram"
    assert theme == "satiety"


def test_collect_one_defaults_carry_forward(monkeypatch):
    # Blank input on a field with a default should reuse the previous value.
    answers = iter([
        "",               # competitor -> falls back to default "competitor_a"
        "",               # platform -> falls back to default "instagram"
        "99999",          # post_id
        "",               # theme -> falls back to default "satiety"
        "carousel",       # format
        "2026-08-10",     # posted_at
        "280000",         # audience size
        "18000",          # likes
        "700",            # comments
        "400",            # shares
        "2026-09-22",     # collected_at
        "https://www.instagram.com/p/PLACEHOLDER2/",  # source_url
        "",               # confidence -> default 0.9
    ])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    obs, competitor, platform, theme = collect_one("competitor_a", "instagram", "satiety")
    assert competitor == "competitor_a"
    assert platform == "instagram"
    assert theme == "satiety"
    assert obs.collection_confidence == 0.9
