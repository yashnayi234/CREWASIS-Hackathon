"""Project Registry & Directory Namespacing Engine (Stage 1).

Enables multi-product intake while keeping api/contracts.py completely frozen.
Namespacing operates at the directory (projects/<slug>/) and SQLite table level.
"""

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from api.contracts import Recommendation

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    project_id TEXT PRIMARY KEY,
    slug TEXT UNIQUE NOT NULL,
    brand TEXT NOT NULL,
    website_url TEXT,
    category TEXT NOT NULL,
    recommendation_text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL
);
"""


def init_projects_table(conn: sqlite3.Connection) -> None:
    """Initialize the projects table in SQLite."""
    conn.executescript(SCHEMA)
    conn.commit()


def slugify(text: str) -> str:
    """Generate a clean URL/directory slug from a brand name."""
    text = text.lower().strip()
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[\s_-]+", "-", text)
    return text.strip("-") or "project"


def ensure_default_project(conn: sqlite3.Connection) -> None:
    """Ensure the baseline Hostage Tape project is registered."""
    init_projects_table(conn)
    cursor = conn.cursor()
    cursor.execute("SELECT 1 FROM projects WHERE slug = 'hostage-tape'")
    if not cursor.fetchone():
        cursor.execute(
            """
            INSERT INTO projects (project_id, slug, brand, website_url, category, recommendation_text, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "proj-hostage-tape",
                "hostage-tape",
                "Hostage Tape",
                "https://hostagetape.com",
                "sleep wellness / mouth tape (DTC)",
                "Test nasal-breathing recovery messaging with 25% of creative spend",
                "active",
                "2026-09-21T00:00:00Z",
            ),
        )
        conn.commit()


def create_project(
    conn: sqlite3.Connection,
    brand: str,
    category: str,
    website_url: Optional[str] = None,
    recommendation_text: Optional[str] = None,
    root_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Create a new project in SQLite and scaffold its project directory structure."""
    init_projects_table(conn)
    if not recommendation_text:
        recommendation_text = f"Evaluate growth opportunities for {brand}"

    base_slug = slugify(brand)
    slug = base_slug
    counter = 1

    cursor = conn.cursor()
    while True:
        cursor.execute("SELECT 1 FROM projects WHERE slug = ?", (slug,))
        if not cursor.fetchone():
            break
        counter += 1
        slug = f"{base_slug}-{counter}"

    project_id = f"proj-{slug}"
    now_iso = datetime.now(timezone.utc).isoformat()

    cursor.execute(
        """
        INSERT INTO projects (project_id, slug, brand, website_url, category, recommendation_text, status, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            project_id,
            slug,
            brand,
            website_url,
            category,
            recommendation_text,
            "active",
            now_iso,
        ),
    )
    conn.commit()

    # Scaffold directories
    if root_dir is None:
        root_dir = Path(__file__).resolve().parent.parent

    paths = resolve_project_paths(slug, root_dir=root_dir)
    paths["data_dir"].mkdir(parents=True, exist_ok=True)
    paths["fixtures_dir"].mkdir(parents=True, exist_ok=True)

    # Scaffold mock_input.json adhering strictly to frozen Recommendation contract
    from api.contracts import Signal

    rec = Recommendation(
        recommendation_id="rec-001",
        brand=brand,
        category=category,
        action=recommendation_text,
        hazra_score=0.80,
        signal=Signal(
            topic=slug.replace("-", "_"),
            trend_stage="accelerating",
        ),
    )

    with open(paths["input_file"], "w", encoding="utf-8") as f:
        json.dump(rec.model_dump(), f, indent=2)

    # Initialize empty evidence and post stores if not existing
    if not paths["evidence_file"].exists():
        with open(paths["evidence_file"], "w", encoding="utf-8") as f:
            json.dump([], f)

    if not paths["posts_file"].exists():
        with open(paths["posts_file"], "w", encoding="utf-8") as f:
            json.dump([], f)

    if not paths["mock_evidence_file"].exists():
        with open(paths["mock_evidence_file"], "w", encoding="utf-8") as f:
            json.dump([], f)

    if not paths["mock_competitors_file"].exists():
        with open(paths["mock_competitors_file"], "w", encoding="utf-8") as f:
            json.dump([], f)

    return {
        "project_id": project_id,
        "slug": slug,
        "brand": brand,
        "website_url": website_url,
        "category": category,
        "recommendation_text": recommendation_text,
        "status": "active",
        "created_at": now_iso,
    }


def get_project(conn: sqlite3.Connection, slug: str) -> Optional[Dict[str, Any]]:
    """Fetch a single project by slug."""
    init_projects_table(conn)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT project_id, slug, brand, website_url, category, recommendation_text, status, created_at FROM projects WHERE slug = ?",
        (slug,),
    )
    row = cursor.fetchone()
    if not row:
        return None
    return dict(row)


def list_projects(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    """List all registered projects."""
    init_projects_table(conn)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT project_id, slug, brand, website_url, category, recommendation_text, status, created_at FROM projects ORDER BY created_at ASC"
    )
    return [dict(row) for row in cursor.fetchall()]


_SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def resolve_project_paths(slug: str, root_dir: Optional[Path] = None) -> Dict[str, Path]:
    """Resolve data and fixture paths for a given project slug.

    Defaults / 'hostage-tape' resolve to root data/ and fixtures/ directories for 100% backward compatibility.

    SECURITY: `slug` typically arrives straight from a FastAPI query param
    (e.g. ?project=...). It must be validated against the same pattern
    slugify() produces BEFORE being used to build a filesystem path --
    without this, a value like "../../../../tmp/evil" reaches an unguarded
    `root_dir / "projects" / slug` join, giving path traversal on every
    endpoint that resolves project paths (read AND write, since
    create_project/set_peers write files under the resolved directory).
    Found by the code-reviewer subagent on 2026-09-21.
    """
    if root_dir is None:
        root_dir = Path(__file__).resolve().parent.parent

    if slug in ("default", "hostage-tape"):
        data_dir = root_dir / "data"
        fixtures_dir = root_dir / "fixtures"
    else:
        if not _SLUG_RE.match(slug):
            raise ValueError(
                f"invalid project slug {slug!r}: must match {_SLUG_RE.pattern} (lowercase "
                "letters, digits, single hyphens between segments)"
            )
        project_dir = root_dir / "projects" / slug
        # Defense in depth: even a regex-valid slug must resolve to a path
        # actually inside projects/ -- catches any future regex mistake.
        projects_root = (root_dir / "projects").resolve()
        resolved = project_dir.resolve()
        if projects_root not in resolved.parents and resolved != projects_root:
            raise ValueError(f"project slug {slug!r} resolves outside the projects directory")
        data_dir = project_dir / "data"
        fixtures_dir = project_dir / "fixtures"

    return {
        "data_dir": data_dir,
        "fixtures_dir": fixtures_dir,
        "input_file": fixtures_dir / "mock_input.json",
        "evidence_file": data_dir / "evidence.json",
        "posts_file": data_dir / "competitor_posts.json",
        "mock_evidence_file": fixtures_dir / "mock_evidence.json",
        "mock_competitors_file": fixtures_dir / "mock_competitors.json",
        "drivers_file": data_dir / "drivers.json",
        "cadence_file": data_dir / "peer_review_cadence.json",
        "recommendations_file": data_dir / "recommendations.json",
        # Each project gets its OWN SQLite file, not a shared one. The
        # `signals`/`competitor_posts` tables key on evidence_id/post_id
        # alone with no project column -- two different projects both
        # producing "ev-real-001" would silently collide (last write
        # wins) in a shared DB. hostage-tape resolves to the exact same
        # data/evidence.db as before (zero behavior change for the
        # already-verified dataset); every other project gets its own
        # projects/<slug>/data/evidence.db, so IDs never collide across
        # projects no matter how collection is later automated.
        "db_file": data_dir / "evidence.db",
    }
