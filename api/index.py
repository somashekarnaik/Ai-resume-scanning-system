"""Vercel Serverless Python entrypoint for AI Resume Scanning System.

Exposes the ASGI FastAPI application for Vercel Python serverless runtime.
Handles path restoration from Vercel rewrites and environment defaults.
"""

import os
import sys
from pathlib import Path

# Add project root and backend folder to sys.path
root_dir = Path(__file__).resolve().parent.parent
backend_dir = root_dir / "backend"

for folder in [str(backend_dir), str(root_dir)]:
    if folder not in sys.path:
        sys.path.insert(0, folder)

is_serverless = bool(os.getenv("VERCEL") or os.getenv("AWS_LAMBDA_FUNCTION_NAME"))

if is_serverless:
    os.environ.setdefault("UPLOAD_DIR", "/tmp/uploads")

from App.main import app  # noqa: E402

legacy_database_path = backend_dir / "resume_scanner.db"

if is_serverless and os.getenv("DATABASE_URL") and legacy_database_path.is_file():
    from backend.migrate_sqlite_to_neon import migrate  # noqa: E402

    migrated_users, migrated_resumes = migrate(
        legacy_database_path,
        skip_if_nonempty=True,
    )
    if migrated_users or migrated_resumes:
        print(
            f"Migrated {migrated_users} existing users and "
            f"{migrated_resumes} resume records to PostgreSQL."
        )
    else:
        print("Legacy SQLite database is already migrated to PostgreSQL.")
elif is_serverless and os.getenv("DATABASE_URL"):
    print("No legacy SQLite database was bundled; using PostgreSQL directly.")
elif is_serverless:
    print(
        "DATABASE_URL is unset; database-backed API routes require a "
        "persistent PostgreSQL database."
    )

# Export handler for Vercel Serverless Functions
handler = app
