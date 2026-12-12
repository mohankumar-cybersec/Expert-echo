"""SQLite database connection, schema initialization, FTS5 search, and audit helpers."""

from __future__ import annotations

import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "expert_echo.db"

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS experts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    role TEXT NOT NULL,
    years_experience INTEGER NOT NULL CHECK (years_experience >= 0),
    organization TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS interviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    expert_id INTEGER NOT NULL REFERENCES experts(id) ON DELETE CASCADE,
    area TEXT NOT NULL,
    transcript_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'in_progress',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS knowledge_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    expert_id INTEGER NOT NULL REFERENCES experts(id) ON DELETE CASCADE,
    interview_id INTEGER REFERENCES interviews(id) ON DELETE SET NULL,
    area TEXT NOT NULL,
    equipment_or_process TEXT NOT NULL,
    situation TEXT NOT NULL,
    symptoms TEXT NOT NULL,
    expert_observations TEXT NOT NULL,
    decisions TEXT NOT NULL,
    troubleshooting TEXT NOT NULL,
    lessons_learned TEXT NOT NULL,
    scenario_tags TEXT NOT NULL DEFAULT '',
    classification TEXT NOT NULL DEFAULT 'personal_experience'
        CHECK (classification IN ('personal_experience', 'official_procedure', 'verified')),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'approved', 'rejected', 'revoked')),
    access TEXT NOT NULL DEFAULT 'team'
        CHECK (access IN ('private', 'team', 'organization')),
    recorded_at TEXT NOT NULL,
    approved_at TEXT,
    revoked_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_knowledge_records_area_status
    ON knowledge_records(area, status, access);

CREATE INDEX IF NOT EXISTS idx_knowledge_records_expert
    ON knowledge_records(expert_id);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    record_id INTEGER REFERENCES knowledge_records(id) ON DELETE SET NULL,
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    timestamp TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_log_timestamp
    ON audit_log(timestamp DESC);

CREATE TABLE IF NOT EXISTS scenarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    area TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    UNIQUE(area, name)
);

-- FTS5 virtual table mirroring searchable text columns on knowledge_records
CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_records_fts USING fts5(
    area,
    equipment_or_process,
    situation,
    symptoms,
    expert_observations,
    decisions,
    troubleshooting,
    lessons_learned,
    scenario_tags,
    content='knowledge_records',
    content_rowid='id',
    tokenize='porter unicode61'
);

CREATE TRIGGER IF NOT EXISTS knowledge_records_ai
AFTER INSERT ON knowledge_records BEGIN
    INSERT INTO knowledge_records_fts(
        rowid, area, equipment_or_process, situation, symptoms,
        expert_observations, decisions, troubleshooting, lessons_learned, scenario_tags
    ) VALUES (
        new.id, new.area, new.equipment_or_process, new.situation, new.symptoms,
        new.expert_observations, new.decisions, new.troubleshooting, new.lessons_learned, new.scenario_tags
    );
END;

CREATE TRIGGER IF NOT EXISTS knowledge_records_ad
AFTER DELETE ON knowledge_records BEGIN
    INSERT INTO knowledge_records_fts(
        knowledge_records_fts, rowid, area, equipment_or_process, situation, symptoms,
        expert_observations, decisions, troubleshooting, lessons_learned, scenario_tags
    ) VALUES (
        'delete', old.id, old.area, old.equipment_or_process, old.situation, old.symptoms,
        old.expert_observations, old.decisions, old.troubleshooting, old.lessons_learned, old.scenario_tags
    );
END;

CREATE TRIGGER IF NOT EXISTS knowledge_records_au
AFTER UPDATE ON knowledge_records BEGIN
    INSERT INTO knowledge_records_fts(
        knowledge_records_fts, rowid, area, equipment_or_process, situation, symptoms,
        expert_observations, decisions, troubleshooting, lessons_learned, scenario_tags
    ) VALUES (
        'delete', old.id, old.area, old.equipment_or_process, old.situation, old.symptoms,
        old.expert_observations, old.decisions, old.troubleshooting, old.lessons_learned, old.scenario_tags
    );
    INSERT INTO knowledge_records_fts(
        rowid, area, equipment_or_process, situation, symptoms,
        expert_observations, decisions, troubleshooting, lessons_learned, scenario_tags
    ) VALUES (
        new.id, new.area, new.equipment_or_process, new.situation, new.symptoms,
        new.expert_observations, new.decisions, new.troubleshooting, new.lessons_learned, new.scenario_tags
    );
END;
"""


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def get_db_path(db_path: str | Path | None = None) -> Path:
    """Resolve the SQLite database path from argument, env, or default."""
    if db_path is not None:
        return Path(db_path)
    env_path = os.getenv("DATABASE_PATH")
    if env_path:
        return Path(env_path)
    return DEFAULT_DB_PATH


def get_connection(db_path: str | Path | None = None) -> sqlite3.Connection:
    """Open a configured SQLite connection with Row factory and FK enforcement."""
    resolved = get_db_path(db_path)
    if str(resolved) != ":memory:":
        resolved.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(resolved), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


@contextmanager
def get_db(db_path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    """Context manager yielding a SQLite connection and committing/closing safely."""
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: str | Path | None = None) -> Path:
    """Create all database tables, indexes, FTS5 virtual table, and triggers."""
    resolved = get_db_path(db_path)
    with get_db(resolved) as conn:
        conn.executescript(SCHEMA_SQL)
    return resolved


def log_audit(
    conn: sqlite3.Connection,
    action: str,
    actor: str,
    record_id: int | None = None,
    timestamp: str | None = None,
) -> int:
    """Insert an entry into audit_log and return its row id."""
    ts = timestamp or utc_now_iso()
    cursor = conn.execute(
        "INSERT INTO audit_log (record_id, action, actor, timestamp) VALUES (?, ?, ?, ?)",
        (record_id, action, actor, ts),
    )
    return int(cursor.lastrowid)


def _build_fts_query(raw_query: str) -> str:
    """Sanitize a free-text query into a safe FTS5 MATCH expression."""
    tokens = re.findall(r"[A-Za-z0-9_]+", raw_query)
    if not tokens:
        return ""
    return " OR ".join(f'"{tok}"' for tok in tokens)


def search_knowledge_records(
    conn: sqlite3.Connection,
    query: str,
    area: str | None = None,
    limit: int = 5,
    approved_only: bool = True,
) -> list[dict[str, Any]]:
    """Search knowledge_records via FTS5 BM25 ranking with expert attribution."""
    fts_expr = _build_fts_query(query)
    if not fts_expr:
        return []

    conditions = ["knowledge_records_fts MATCH ?"]
    params: list[Any] = [fts_expr]

    if approved_only:
        conditions.append("kr.status = 'approved'")
        conditions.append("kr.access != 'private'")

    if area:
        conditions.append("LOWER(kr.area) = LOWER(?)")
        params.append(area)

    params.append(limit)

    sql = f"""
        SELECT
            kr.*,
            e.name AS expert_name,
            e.role AS expert_role,
            e.years_experience AS expert_years_experience,
            e.organization AS expert_organization,
            bm25(knowledge_records_fts) AS rank
        FROM knowledge_records_fts
        JOIN knowledge_records kr ON kr.id = knowledge_records_fts.rowid
        JOIN experts e ON e.id = kr.expert_id
        WHERE {' AND '.join(conditions)}
        ORDER BY rank ASC
        LIMIT ?
    """
    rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]
