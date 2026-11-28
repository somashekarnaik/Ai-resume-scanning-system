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

# Configure serverless writable paths
if os.getenv("VERCEL") or os.getenv("AWS_LAMBDA_FUNCTION_NAME"):
    if not os.getenv("DATABASE_URL"):
        raise RuntimeError(
            "Set DATABASE_URL to a persistent PostgreSQL database for deployed use."
        )
    os.environ.setdefault("UPLOAD_DIR", "/tmp/uploads")

from App.main import app  # noqa: E402

if os.getenv("VERCEL") or os.getenv("AWS_LAMBDA_FUNCTION_NAME"):
    from backend.migrate_sqlite_to_neon import migrate  # noqa: E402

    migrated_users, migrated_resumes = migrate(
        backend_dir / "resume_scanner.db",
        skip_if_nonempty=True,
    )
    if migrated_users or migrated_resumes:
        print(
            f"Migrated {migrated_users} existing users and "
            f"{migrated_resumes} resume records to PostgreSQL."
        )

# Export handler for Vercel Serverless Functions
handler = app
