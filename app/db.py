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


def get_approved_knowledge_record(
    conn: sqlite3.Connection,
    record_id: int,
) -> dict[str, Any] | None:
    """Fetch a single knowledge record with expert attribution if approved and non-private."""
    row = conn.execute(
        """
        SELECT
            kr.*,
            e.name AS expert_name,
            e.role AS expert_role,
            e.years_experience AS expert_years_experience,
            e.organization AS expert_organization
        FROM knowledge_records kr
        JOIN experts e ON e.id = kr.expert_id
        WHERE kr.id = ?
          AND kr.status = 'approved'
          AND kr.access != 'private'
        """,
        (record_id,),
    ).fetchone()
    return dict(row) if row else None


def _normalize_slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def _record_matches_scenario(record: dict[str, Any], scenario_name: str) -> bool:
    """Return True if an approved record covers the given scenario."""
    scenario_slug = _normalize_slug(scenario_name)
    tags = [
        _normalize_slug(tag)
        for tag in str(record.get("scenario_tags", "")).split(",")
        if tag.strip()
    ]
    if scenario_slug and scenario_slug in tags:
        return True

    phrase = re.sub(r"[^a-z0-9]+", " ", scenario_name.lower()).strip()
    searchable = " ".join(
        str(record.get(col, ""))
        for col in ("equipment_or_process", "situation", "troubleshooting", "lessons_learned", "scenario_tags")
    )
    searchable_norm = re.sub(r"[^a-z0-9]+", " ", searchable.lower())
    if phrase and phrase in searchable_norm:
        return True

    tokens = [tok for tok in phrase.split() if len(tok) >= 3]
    return bool(tokens) and all(tok in searchable_norm for tok in tokens)


def compute_area_gaps(conn: sqlite3.Connection, area: str) -> dict[str, Any]:
    """Compute scenario coverage (covered/thin/missing) using approved, non-private records."""
    scenario_rows = conn.execute(
        """
        SELECT id, area, name, description
        FROM scenarios
        WHERE LOWER(area) = LOWER(?)
        ORDER BY id ASC
        """,
        (area,),
    ).fetchall()

    record_rows = conn.execute(
        """
        SELECT
            kr.*,
            e.name AS expert_name,
            e.role AS expert_role,
            e.years_experience AS expert_years_experience,
            e.organization AS expert_organization
        FROM knowledge_records kr
        JOIN experts e ON e.id = kr.expert_id
        WHERE LOWER(kr.area) = LOWER(?)
          AND kr.status = 'approved'
          AND kr.access != 'private'
        ORDER BY kr.id ASC
        """,
        (area,),
    ).fetchall()
    records = [dict(r) for r in record_rows]

    scenario_items: list[dict[str, Any]] = []
    counts = {"covered": 0, "thin": 0, "missing": 0}

    for sc in scenario_rows:
        matched = [rec for rec in records if _record_matches_scenario(rec, sc["name"])]
        match_count = len(matched)
        if match_count >= 2:
            coverage = "covered"
        elif match_count == 1:
            coverage = "thin"
        else:
            coverage = "missing"
        counts[coverage] += 1

        scenario_items.append(
            {
                "id": sc["id"],
                "name": sc["name"],
                "description": sc["description"],
                "coverage_status": coverage,
                "matching_record_count": match_count,
                "matching_records": [
                    {
                        "record_id": r["id"],
                        "equipment_or_process": r["equipment_or_process"],
                        "classification": r["classification"],
                        "recorded_at": r["recorded_at"],
                        "approved_at": r["approved_at"],
                        "contributor": {
                            "name": r["expert_name"],
                            "role": r["expert_role"],
                            "years_experience": r["expert_years_experience"],
                            "organization": r["expert_organization"],
                        },
                    }
                    for r in matched
                ],
            }
        )

    return {
        "area": area,
        "summary": {
            "total_scenarios": len(scenario_items),
            "approved_non_private_records": len(records),
            **counts,
        },
        "scenarios": scenario_items,
        "approved_records": records,
    }


def list_areas(conn: sqlite3.Connection) -> list[str]:
    """Return sorted distinct operational areas across scenarios and knowledge records."""
    rows = conn.execute(
        """
        SELECT DISTINCT area FROM scenarios
        UNION
        SELECT DISTINCT area FROM knowledge_records
        ORDER BY area ASC
        """
    ).fetchall()
    return [row[0] for row in rows if row[0]]


def list_area_scenarios(conn: sqlite3.Connection, area: str) -> list[str]:
    """Return official scenario names configured for a given operational area."""
    rows = conn.execute(
        """
        SELECT name
        FROM scenarios
        WHERE LOWER(area) = LOWER(?)
        ORDER BY id ASC
        """,
        (area,),
    ).fetchall()
    return [row[0] for row in rows]


def get_scenarios_by_area(conn: sqlite3.Connection) -> dict[str, list[str]]:
    """Return a mapping of area name -> ordered list of official scenario names."""
    rows = conn.execute(
        "SELECT area, name FROM scenarios ORDER BY area ASC, id ASC"
    ).fetchall()
    mapping: dict[str, list[str]] = {}
    for row in rows:
        mapping.setdefault(row["area"], []).append(row["name"])
    return mapping


def normalize_scenario_tags(
    raw_tags: str | list[str],
    allowed_scenarios: list[str],
) -> str:
    """Validate and normalize scenario tags against an area's official scenario names."""
    if isinstance(raw_tags, str):
        candidates = [part.strip() for part in raw_tags.split(",") if part.strip()]
    else:
        candidates = [str(part).strip() for part in raw_tags if str(part).strip()]

    if not allowed_scenarios:
        seen: list[str] = []
        seen_lower: set[str] = set()
        for tag in candidates:
            key = tag.lower()
            if key not in seen_lower:
                seen_lower.add(key)
                seen.append(tag)
        return ", ".join(seen)

    official_by_lower = {name.strip().lower(): name for name in allowed_scenarios}
    normalized: list[str] = []
    seen_official: set[str] = set()
    for tag in candidates:
        matched = official_by_lower.get(tag.lower())
        if matched and matched not in seen_official:
            seen_official.add(matched)
            normalized.append(matched)
    return ", ".join(normalized)


def search_library_records(
    conn: sqlite3.Connection,
    query: str = "",
    area: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """List or search approved and revoked records using FTS5 plus expert name/role LIKE matching."""
    cleaned = query.strip()
    if cleaned:
        fts_hits = search_knowledge_records(
            conn,
            query=cleaned,
            area=area or None,
            limit=limit,
            approved_only=False,
        )
        combined: list[dict[str, Any]] = []
        seen_ids: set[int] = set()
        for row in fts_hits:
            if row["status"] in ("approved", "revoked") and row["id"] not in seen_ids:
                seen_ids.add(row["id"])
                combined.append(row)

        like_pattern = f"%{cleaned}%"
        like_conditions = [
            "kr.status IN ('approved', 'revoked')",
            "(LOWER(e.name) LIKE LOWER(?) OR LOWER(e.role) LIKE LOWER(?))",
        ]
        like_params: list[Any] = [like_pattern, like_pattern]
        if area:
            like_conditions.append("LOWER(kr.area) = LOWER(?)")
            like_params.append(area)
        like_params.append(limit)

        like_sql = f"""
            SELECT
                kr.*,
                e.name AS expert_name,
                e.role AS expert_role,
                e.years_experience AS expert_years_experience,
                e.organization AS expert_organization
            FROM knowledge_records kr
            JOIN experts e ON e.id = kr.expert_id
            WHERE {' AND '.join(like_conditions)}
            ORDER BY COALESCE(kr.approved_at, kr.recorded_at) DESC, kr.id DESC
            LIMIT ?
        """
        for row in conn.execute(like_sql, like_params).fetchall():
            rec = dict(row)
            if rec["id"] not in seen_ids:
                seen_ids.add(rec["id"])
                combined.append(rec)

        return combined[:limit]

    conditions = ["kr.status IN ('approved', 'revoked')"]
    params: list[Any] = []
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
            e.organization AS expert_organization
        FROM knowledge_records kr
        JOIN experts e ON e.id = kr.expert_id
        WHERE {' AND '.join(conditions)}
        ORDER BY COALESCE(kr.approved_at, kr.recorded_at) DESC, kr.id DESC
        LIMIT ?
    """
    rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]


def get_dashboard_data(conn: sqlite3.Connection) -> dict[str, Any]:
    """Gather summary counts, recent approved records, and coverage totals for the dashboard."""
    experts_count = conn.execute("SELECT COUNT(*) FROM experts").fetchone()[0]
    approved_count = conn.execute(
        "SELECT COUNT(*) FROM knowledge_records WHERE status = 'approved'"
    ).fetchone()[0]
    drafts_count = conn.execute(
        "SELECT COUNT(*) FROM knowledge_records WHERE status = 'draft'"
    ).fetchone()[0]
    agent_queries_count = conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE actor = 'agent'"
    ).fetchone()[0]

    recent_rows = conn.execute(
        """
        SELECT
            kr.*,
            e.name AS expert_name,
            e.role AS expert_role,
            e.years_experience AS expert_years_experience,
            e.organization AS expert_organization
        FROM knowledge_records kr
        JOIN experts e ON e.id = kr.expert_id
        WHERE kr.status = 'approved'
        ORDER BY COALESCE(kr.approved_at, kr.recorded_at) DESC, kr.id DESC
        LIMIT 5
        """
    ).fetchall()

    areas = list_areas(conn)
    coverage_totals = {"covered": 0, "thin": 0, "missing": 0, "total_scenarios": 0}
    area_breakdowns: list[dict[str, Any]] = []
    for area_name in areas:
        gap = compute_area_gaps(conn, area_name)
        s = gap["summary"]
        coverage_totals["covered"] += s["covered"]
        coverage_totals["thin"] += s["thin"]
        coverage_totals["missing"] += s["missing"]
        coverage_totals["total_scenarios"] += s["total_scenarios"]
        if s["total_scenarios"] > 0:
            area_breakdowns.append({"area": area_name, **s})

    return {
        "counts": {
            "experts": experts_count,
            "approved_records": approved_count,
            "drafts_awaiting_review": drafts_count,
            "agent_queries": agent_queries_count,
        },
        "recent_approved": [dict(r) for r in recent_rows],
        "coverage_totals": coverage_totals,
        "area_breakdowns": area_breakdowns,
    }
