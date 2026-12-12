"""Re-tag existing knowledge records whose scenario_tags do not match official area scenarios."""

from __future__ import annotations

import argparse
from pathlib import Path

from app.db import get_db, get_scenarios_by_area, init_db, log_audit
from app.llm import choose_matching_scenarios


def retag_records(db_path: str | Path | None = None) -> int:
    """Update records lacking official scenario tags using Gemini and write audit entries."""
    resolved = init_db(db_path)
    updated_count = 0

    with get_db(resolved) as conn:
        scenarios_by_area = get_scenarios_by_area(conn)
        rows = conn.execute(
            "SELECT * FROM knowledge_records ORDER BY id ASC"
        ).fetchall()

        for row in rows:
            rec = dict(row)
            allowed = scenarios_by_area.get(rec["area"], [])
            if not allowed:
                continue

            allowed_lower = {name.strip().lower() for name in allowed}
            old_tags = str(rec.get("scenario_tags") or "")
            current_tags = [t.strip() for t in old_tags.split(",") if t.strip()]

            if any(tag.lower() in allowed_lower for tag in current_tags):
                continue

            new_tags = choose_matching_scenarios(rec, allowed)
            conn.execute(
                "UPDATE knowledge_records SET scenario_tags = ? WHERE id = ?",
                (new_tags, rec["id"]),
            )
            log_audit(
                conn,
                record_id=rec["id"],
                action="retag",
                actor="system",
            )
            print(f"Record {rec['id']}: {old_tags} -> {new_tags}")
            updated_count += 1

    if updated_count == 0:
        print("All records already match official scenario names.")
    return updated_count


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Re-tag knowledge records with official area scenario names using Gemini."
    )
    parser.add_argument(
        "--db",
        type=str,
        default=None,
        help="Optional path to the SQLite database file.",
    )
    args = parser.parse_args()
    retag_records(db_path=args.db)


if __name__ == "__main__":
    main()
