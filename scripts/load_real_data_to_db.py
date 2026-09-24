"""Load validated real records from data/ into the SQLite evidence store (M10).

Ensures the SQLite store contains real signals and posts with end-to-end
provenance tracking for offline demonstration.
"""

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from api.contracts import CompetitorObservation, Evidence
from api.evidence_store import connect, insert_competitor_post, insert_signal
DB_PATH = ROOT / "data" / "evidence.db"


def sync_db(db_path: Path = DB_PATH, project: str | None = None):
    """Sync a project's real evidence.json/competitor_posts.json into its
    own SQLite DB.

    `project=None` (the default) preserves the exact original behavior --
    always reads root data/evidence.json + data/competitor_posts.json,
    regardless of db_path -- so every existing caller (tests, the
    Hostage Tape collection path) keeps working unchanged. Passing a
    `project` slug resolves that project's OWN evidence/posts files via
    resolve_project_paths instead of the hardcoded root ones -- without
    this, syncing a new project's DB would silently read and copy
    Hostage Tape's evidence into it.
    """
    conn = connect(db_path)

    if project is None:
        evidence_path = ROOT / "data" / "evidence.json"
        posts_path = ROOT / "data" / "competitor_posts.json"
    else:
        from api.projects import resolve_project_paths
        paths = resolve_project_paths(project, root_dir=ROOT)
        evidence_path = paths["evidence_file"]
        posts_path = paths["posts_file"]

    # 1. Sync real evidence
    if evidence_path.exists():
        records = json.loads(evidence_path.read_text())
        for raw in records:
            ev = Evidence.model_validate(raw)
            insert_signal(conn, ev)
        print(f"Synced {len(records)} signal(s) to {db_path.name} (from {evidence_path})")

    # 2. Sync real competitor posts
    if posts_path.exists():
        records = json.loads(posts_path.read_text())
        for raw in records:
            obs = CompetitorObservation.model_validate(raw)
            insert_competitor_post(conn, obs)
        print(f"Synced {len(records)} competitor post(s) to {db_path.name} (from {posts_path})")


if __name__ == "__main__":
    sync_db()
