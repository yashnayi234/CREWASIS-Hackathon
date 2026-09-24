"""M10 Evidence Store (Engineer 1).

SQLite for the hackathon (Postgres only if deployment demands it).
Three tables per spec section 9: signals, competitor_posts, analysis_runs.
Not built: feature store, time series database, model registry -- model
configuration is versioned in Git instead.

Provenance is not a fourth table. Every signal and competitor_post row
already carries its own source fields (source, source_url/source_type,
collected_at, confidence), so a ProvenanceRecord (section 9) is a
denormalized *view* of one row, generated on demand by
provenance_for_signal / provenance_for_post -- not separately stored
state that could drift from the row it describes.
"""

import json
import sqlite3
from pathlib import Path

from api.contracts import CompetitorObservation, Evidence, ProvenanceRecord

SCHEMA = """
CREATE TABLE IF NOT EXISTS signals (
    evidence_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    type TEXT NOT NULL,
    content TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    relevance REAL NOT NULL,
    analog_json TEXT
);

CREATE TABLE IF NOT EXISTS competitor_posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    competitor TEXT NOT NULL,
    platform TEXT NOT NULL,
    post_id TEXT NOT NULL,
    theme TEXT NOT NULL,
    format TEXT NOT NULL,
    posted_at TEXT NOT NULL,
    audience_size_observed_at_collection INTEGER NOT NULL,
    likes INTEGER NOT NULL,
    comments INTEGER NOT NULL,
    shares INTEGER NOT NULL,
    engagement_rate REAL NOT NULL,
    collected_at TEXT NOT NULL,
    source_type TEXT NOT NULL,
    source_url TEXT NOT NULL,
    collection_confidence REAL NOT NULL,
    UNIQUE(competitor, platform, post_id)
);

CREATE TABLE IF NOT EXISTS analysis_runs (
    run_id TEXT PRIMARY KEY,
    recommendation_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    output_json TEXT NOT NULL
);
"""


def connect(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def insert_signal(conn: sqlite3.Connection, evidence: Evidence) -> None:
    analog_json = json.dumps(evidence.analog.model_dump()) if evidence.analog else None
    conn.execute(
        """INSERT OR REPLACE INTO signals
           (evidence_id, source, type, content, observed_at, relevance, analog_json)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (evidence.evidence_id, evidence.source, evidence.type, evidence.content,
         evidence.observed_at, evidence.relevance, analog_json),
    )
    conn.commit()


def insert_competitor_post(conn: sqlite3.Connection, obs: CompetitorObservation) -> None:
    conn.execute(
        """INSERT OR REPLACE INTO competitor_posts
           (competitor, platform, post_id, theme, format, posted_at,
            audience_size_observed_at_collection, likes, comments, shares,
            engagement_rate, collected_at, source_type, source_url, collection_confidence)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (obs.competitor, obs.platform, obs.post_id, obs.theme, obs.format, obs.posted_at,
         obs.audience_size_observed_at_collection, obs.raw_engagement.likes,
         obs.raw_engagement.comments, obs.raw_engagement.shares, obs.engagement_rate,
         obs.collected_at, obs.source_type, obs.source_url, obs.collection_confidence),
    )
    conn.commit()


def insert_analysis_run(conn: sqlite3.Connection, run_id: str, recommendation_id: str,
                         created_at: str, output: dict) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO analysis_runs (run_id, recommendation_id, created_at, output_json) VALUES (?, ?, ?, ?)",
        (run_id, recommendation_id, created_at, json.dumps(output)),
    )
    conn.commit()


def get_analysis_run(conn: sqlite3.Connection, run_id: str) -> dict:
    row = conn.execute("SELECT output_json FROM analysis_runs WHERE run_id = ?", (run_id,)).fetchone()
    if row is None:
        raise KeyError(f"no analysis_run with run_id {run_id!r}")
    return json.loads(row["output_json"])


def provenance_for_signal(conn: sqlite3.Connection, evidence_id: str) -> ProvenanceRecord:
    row = conn.execute("SELECT * FROM signals WHERE evidence_id = ?", (evidence_id,)).fetchone()
    if row is None:
        raise KeyError(f"no signal with evidence_id {evidence_id!r}")
    return ProvenanceRecord(
        source=row["source"],
        source_type=row["type"],
        source_id=row["evidence_id"],
        source_url=None,
        source_label=f"{row['source']}, {row['observed_at']}",
        metric="relevance",
        value=row["relevance"],
        collected_at=row["observed_at"],
        confidence=row["relevance"],
    )


def provenance_for_post(conn: sqlite3.Connection, competitor: str, platform: str, post_id: str) -> ProvenanceRecord:
    row = conn.execute(
        "SELECT * FROM competitor_posts WHERE competitor = ? AND platform = ? AND post_id = ?",
        (competitor, platform, post_id),
    ).fetchone()
    if row is None:
        raise KeyError(f"no competitor_post {competitor!r}/{platform!r}/{post_id!r}")
    return ProvenanceRecord(
        source=row["competitor"],
        source_type=row["source_type"],
        source_id=f"post-{row['post_id']}",
        source_url=row["source_url"],
        source_label=f"{row['competitor']}, {row['platform']}, {row['posted_at']}",
        platform=row["platform"],
        metric="engagement_rate",
        value=row["engagement_rate"],
        collected_at=row["collected_at"],
        confidence=row["collection_confidence"],
    )
