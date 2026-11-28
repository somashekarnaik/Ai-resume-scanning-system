import base64
import hashlib
import hmac
import json
import os
import secrets
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path


PASSWORD_ALGORITHM = "pbkdf2_sha256"
PASSWORD_ITERATIONS = 310_000


def _hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PASSWORD_ITERATIONS,
    )
    return "$".join(
        [
            PASSWORD_ALGORITHM,
            str(PASSWORD_ITERATIONS),
            base64.b64encode(salt).decode("ascii"),
            base64.b64encode(digest).decode("ascii"),
        ]
    )


def _verify_password(password: str, stored_password: str) -> bool:
    parts = stored_password.split("$")
    if len(parts) != 4 or parts[0] != PASSWORD_ALGORITHM:
        # Allows existing development users created before password hashing.
        return hmac.compare_digest(stored_password, password)

    _, iterations, encoded_salt, encoded_digest = parts
    try:
        salt = base64.b64decode(encoded_salt, validate=True)
        expected_digest = base64.b64decode(encoded_digest, validate=True)
        actual_digest = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt,
            int(iterations),
        )
    except (TypeError, ValueError):
        return False

    return hmac.compare_digest(actual_digest, expected_digest)


def _resolve_db_path() -> str:
    env_path = os.getenv("DATABASE_PATH")
    if env_path:
        db_path = Path(env_path)
        try:
            db_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        return str(db_path)

    if os.getenv("VERCEL") or os.getenv("AWS_LAMBDA_FUNCTION_NAME"):
        tmp_db = Path("/tmp/resume_scanner.db")
        try:
            tmp_db.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        if not tmp_db.exists():
            for candidate in [
                Path(__file__).resolve().parents[2] / "resume_scanner.db",
                Path(__file__).resolve().parents[1] / "resume_scanner.db",
                Path("resume_scanner.db"),
            ]:
                if candidate.exists():
                    try:
                        shutil.copy(candidate, tmp_db)
                        break
                    except Exception:
                        pass
        return str(tmp_db)

    return "resume_scanner.db"



def get_connection():
    connection = sqlite3.connect(_resolve_db_path())
    connection.row_factory = sqlite3.Row
    return connection


def create_tables():

    connection = get_connection()

    cursor = connection.cursor()


    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (

            id INTEGER PRIMARY KEY
                AUTOINCREMENT,

            name TEXT NOT NULL,

            email TEXT UNIQUE NOT NULL,

            password TEXT NOT NULL

        )
    """)


    cursor.execute("""
        CREATE TABLE IF NOT EXISTS resumes (

            id INTEGER PRIMARY KEY
                AUTOINCREMENT,

            user_id INTEGER,

            filename TEXT,

            extracted_text TEXT,

            score REAL,

            resume_skills TEXT NOT NULL DEFAULT '[]',

            expected_role TEXT,

            matched_role TEXT,

            matched_skills TEXT NOT NULL DEFAULT '[]',

            created_at TEXT

        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS user_sessions (
            token_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            expires_at TEXT NOT NULL
        )
    """)

    resume_columns = {
        row["name"] for row in cursor.execute("PRAGMA table_info(resumes)")
    }
    new_resume_columns = {
        "resume_skills": "TEXT NOT NULL DEFAULT '[]'",
        "expected_role": "TEXT",
        "matched_role": "TEXT",
        "matched_skills": "TEXT NOT NULL DEFAULT '[]'",
        "created_at": "TEXT",
    }
    for column, definition in new_resume_columns.items():
        if column not in resume_columns:
            cursor.execute(f"ALTER TABLE resumes ADD COLUMN {column} {definition}")


    connection.commit()

    connection.close()


def create_user(
    name,
    email,
    password
):

    connection = get_connection()

    cursor = connection.cursor()

    try:

        cursor.execute(
            """
            INSERT INTO users
            (name, email, password)
            VALUES (?, ?, ?)
            """,
            (
                name,
                email,
                _hash_password(password)
            )
        )

        connection.commit()

        user_id = cursor.lastrowid

        return user_id

    except sqlite3.IntegrityError:

        return None

    finally:

        connection.close()


def get_user(
    email,
    password
):

    connection = get_connection()

    cursor = connection.cursor()


    cursor.execute(
        """
        SELECT *
        FROM users
        WHERE lower(email) = lower(?)
        """,
        (email,)
    )


    user = cursor.fetchone()

    connection.close()

    if user is None or not _verify_password(password, user["password"]):
        return None

    return user


def create_session(user_id):
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    expires_at = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()

    connection = get_connection()
    try:
        connection.execute(
            """
            INSERT INTO user_sessions (token_hash, user_id, expires_at)
            VALUES (?, ?, ?)
            """,
            (token_hash, user_id, expires_at),
        )
        connection.commit()
    finally:
        connection.close()

    return token


def get_session_user_id(token):
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    connection = get_connection()
    try:
        row = connection.execute(
            """
            SELECT user_id, expires_at
            FROM user_sessions
            WHERE token_hash = ?
            """,
            (token_hash,),
        ).fetchone()
        if row is None:
            return None

        if datetime.fromisoformat(row["expires_at"]) <= datetime.now(timezone.utc):
            connection.execute(
                "DELETE FROM user_sessions WHERE token_hash = ?",
                (token_hash,),
            )
            connection.commit()
            return None

        return row["user_id"]
    finally:
        connection.close()


def delete_session(token):
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    connection = get_connection()
    try:
        connection.execute(
            "DELETE FROM user_sessions WHERE token_hash = ?",
            (token_hash,),
        )
        connection.commit()
    finally:
        connection.close()


def save_resume(
    user_id,
    filename,
    text,
    score,
    resume_skills=None,
    expected_role=None,
    matched_role=None,
    matched_skills=None,
):

    connection = get_connection()

    cursor = connection.cursor()


    cursor.execute(
        """
        INSERT INTO resumes
        (
            user_id,
            filename,
            extracted_text,
            score,
            resume_skills,
            expected_role,
            matched_role,
            matched_skills,
            created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            filename,
            text,
            score,
            json.dumps(resume_skills or []),
            expected_role,
            matched_role,
            json.dumps(matched_skills or []),
            datetime.now(timezone.utc).isoformat(),
        )
    )


    connection.commit()

    connection.close()


def get_resume_history(user_id):
    connection = get_connection()
    try:
        rows = connection.execute(
            """
            SELECT id, filename, score, resume_skills, expected_role,
                   matched_role, matched_skills, created_at
            FROM resumes
            WHERE user_id = ?
            ORDER BY id DESC
            """,
            (user_id,),
        ).fetchall()
    finally:
        connection.close()

    return [
        {
            "id": row["id"],
            "filename": row["filename"],
            "overall_score": row["score"],
            "resume_skills": json.loads(row["resume_skills"] or "[]"),
            "expected_role": row["expected_role"],
            "matched_role": row["matched_role"],
            "matched_skills": json.loads(row["matched_skills"] or "[]"),
            "created_at": row["created_at"],
        }
        for row in rows
    ]
