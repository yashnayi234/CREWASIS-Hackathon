"""Tests for Project Registry and Directory Namespacing (Stage 1)."""

import json
import sqlite3
from pathlib import Path

import pytest
from api.contracts import Recommendation
from api.projects import (
    create_project,
    ensure_default_project,
    get_project,
    init_projects_table,
    list_projects,
    resolve_project_paths,
)


@pytest.fixture
def db_conn(tmp_path):
    db_path = tmp_path / "test_projects.db"
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    init_projects_table(conn)
    return conn


def test_init_projects_table_and_ensure_default(db_conn):
    ensure_default_project(db_conn)
    projects = list_projects(db_conn)
    assert len(projects) >= 1
    default_p = get_project(db_conn, "hostage-tape")
    assert default_p is not None
    assert default_p["slug"] == "hostage-tape"
    assert default_p["brand"] == "Hostage Tape"
    assert "mouth tape" in default_p["category"]


def test_create_project_and_scaffold(db_conn, tmp_path):
    ensure_default_project(db_conn)

    proj = create_project(
        conn=db_conn,
        brand="Liquid Death",
        category="Functional Beverage",
        website_url="https://liquiddeath.com",
        recommendation_text="Test bold recyclable can merchandising in grocery DTC",
        root_dir=tmp_path,
    )

    assert proj["slug"] == "liquid-death"
    assert proj["brand"] == "Liquid Death"
    assert proj["category"] == "Functional Beverage"

    # Verify database record
    fetched = get_project(db_conn, "liquid-death")
    assert fetched is not None
    assert fetched["slug"] == "liquid-death"

    # Verify filesystem scaffolding
    paths = resolve_project_paths("liquid-death", root_dir=tmp_path)
    assert paths["data_dir"].is_dir()
    assert paths["fixtures_dir"].is_dir()
    assert paths["input_file"].is_file()
    assert paths["evidence_file"].is_file()
    assert paths["posts_file"].is_file()

    # Validate that mock_input.json parses against frozen Recommendation contract
    with open(paths["input_file"], "r", encoding="utf-8") as f:
        data = json.load(f)
    rec = Recommendation.model_validate(data)
    assert rec.brand == "Liquid Death"
    assert rec.action == "Test bold recyclable can merchandising in grocery DTC"


def test_resolve_project_paths_backward_compatible(tmp_path):
    # For default / hostage-tape, resolve_project_paths should point to root data/fixtures
    paths_default = resolve_project_paths("default", root_dir=tmp_path)
    paths_hostage = resolve_project_paths("hostage-tape", root_dir=tmp_path)

    assert paths_default["data_dir"] == tmp_path / "data"
    assert paths_default["fixtures_dir"] == tmp_path / "fixtures"
    assert paths_hostage["data_dir"] == tmp_path / "data"
    assert paths_hostage["fixtures_dir"] == tmp_path / "fixtures"


def test_resolve_project_paths_rejects_path_traversal(tmp_path):
    """Regression test for the path-traversal vuln found 2026-09-21: `slug`
    flows straight from a FastAPI query param (?project=...) into filesystem
    path construction. A payload like "../../../../tmp/evil" must be
    rejected with ValueError before any path is built/used, not silently
    resolved to a location outside projects/."""
    with pytest.raises(ValueError):
        resolve_project_paths("../../../../tmp/evil", root_dir=tmp_path)

    # A handful of other traversal/injection shapes must be rejected too.
    for bad_slug in ("..", "../evil", "/etc/passwd", "projects/../../evil", "a/b", "a..b/c"):
        with pytest.raises(ValueError):
            resolve_project_paths(bad_slug, root_dir=tmp_path)


def test_resolve_project_paths_accepts_valid_slugs(tmp_path):
    """A security fix that also breaks normal usage is itself a bug --
    legitimate slugs (the default project, and a freshly-slugified new
    project) must still resolve, and must NOT be rejected."""
    paths_hostage = resolve_project_paths("hostage-tape", root_dir=tmp_path)
    assert paths_hostage["data_dir"] == tmp_path / "data"
    assert paths_hostage["fixtures_dir"] == tmp_path / "fixtures"

    paths_new = resolve_project_paths("my-new-brand", root_dir=tmp_path)
    assert paths_new["data_dir"] == tmp_path / "projects" / "my-new-brand" / "data"
    assert paths_new["fixtures_dir"] == tmp_path / "projects" / "my-new-brand" / "fixtures"
    assert paths_new["input_file"] == (
        tmp_path / "projects" / "my-new-brand" / "fixtures" / "mock_input.json"
    )


def test_create_duplicate_slug_handles_uniquely(db_conn, tmp_path):
    p1 = create_project(
        conn=db_conn,
        brand="Athletic Greens",
        category="Supplements",
        website_url="https://drinkag1.com",
        recommendation_text="Test single-serve travel packs",
        root_dir=tmp_path,
    )
    p2 = create_project(
        conn=db_conn,
        brand="Athletic Greens",
        category="Supplements",
        website_url="https://drinkag1.com",
        recommendation_text="Test athlete co-branding",
        root_dir=tmp_path,
    )

    assert p1["slug"] == "athletic-greens"
    assert p2["slug"] == "athletic-greens-2"
