import argparse
import os
import sqlite3
from pathlib import Path

from App.database import (
    PASSWORD_ALGORITHM,
    _hash_password,
    create_tables,
    get_connection,
)


RESUME_COLUMNS = (
    "id",
    "user_id",
    "filename",
    "extracted_text",
    "score",
    "resume_skills",
    "expected_role",
    "matched_role",
    "matched_skills",
    "created_at",
)
MIGRATION_LOCK_ID = 194728361


def migrate(source_path: Path, skip_if_nonempty: bool = False) -> tuple[int, int]:
    if not os.getenv("DATABASE_URL"):
        raise RuntimeError("Set DATABASE_URL to your Neon connection string first.")
    if not source_path.is_file():
        raise FileNotFoundError(f"SQLite source database not found: {source_path}")

    source = sqlite3.connect(source_path)
    source.row_factory = sqlite3.Row
    target = None
    try:
        create_tables()
        target = get_connection()
        target.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATION_LOCK_ID,))
        target_counts = target.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM users) AS users,
                (SELECT COUNT(*) FROM resumes) AS resumes
            """
        ).fetchone()
        if target_counts["users"] or target_counts["resumes"]:
            if skip_if_nonempty:
                target.commit()
                return 0, 0
            raise RuntimeError(
                "The Neon users and resumes tables must be empty before migration."
            )

        source_users = source.execute(
            "SELECT id, name, email, password FROM users"
        )
        user_count = 0
        for user in source_users:
            password = user["password"]
            if not password.startswith(f"{PASSWORD_ALGORITHM}$"):
                password = _hash_password(password)
            target.execute(
                """
                INSERT INTO users (id, name, email, password)
                VALUES (%s, %s, %s, %s)
                """,
                (user["id"], user["name"], user["email"], password),
            )
            user_count += 1

        existing_resume_columns = {
            row["name"] for row in source.execute("PRAGMA table_info(resumes)")
        }
        selected_columns = [
            column for column in RESUME_COLUMNS if column in existing_resume_columns
        ]
        if selected_columns:
            column_list = ", ".join(selected_columns)
            for resume in source.execute(f"SELECT {column_list} FROM resumes"):
                values = {
                    column: resume[column] if column in resume.keys() else None
                    for column in RESUME_COLUMNS
                }
                values["resume_skills"] = values["resume_skills"] or "[]"
                values["matched_skills"] = values["matched_skills"] or "[]"
                target.execute(
                    """
                    INSERT INTO resumes (
                        id, user_id, filename, extracted_text, score,
                        resume_skills, expected_role, matched_role,
                        matched_skills, created_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    tuple(values[column] for column in RESUME_COLUMNS),
                )

        resume_count = (
            source.execute("SELECT COUNT(*) FROM resumes").fetchone()[0]
            if "resumes" in {
                row["name"] for row in source.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            else 0
        )
        target.execute(
            """
            SELECT setval(
                pg_get_serial_sequence('users', 'id'),
                COALESCE(MAX(id), 1),
                COUNT(*) > 0
            )
            FROM users
            """
        )
        target.execute(
            """
            SELECT setval(
                pg_get_serial_sequence('resumes', 'id'),
                COALESCE(MAX(id), 1),
                COUNT(*) > 0
            )
            FROM resumes
            """
        )
        target.commit()
        return user_count, resume_count
    except Exception:
        if target is not None:
            target.rollback()
        raise
    finally:
        source.close()
        if target is not None:
            target.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Copy SQLite users and resume history into an empty Neon database."
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=Path(__file__).with_name("resume_scanner.db"),
        help="Path to the source SQLite database.",
    )
    arguments = parser.parse_args()
    migrated_users, migrated_resumes = migrate(arguments.source)
    print(
        f"Migrated {migrated_users} user accounts and "
        f"{migrated_resumes} resume records."
    )
