import os
import runpy
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from fastapi.testclient import TestClient

TEST_DB = Path(tempfile.gettempdir()) / "test_resume_scanner.db"
for variable in ("DATABASE_URL", "VERCEL", "AWS_LAMBDA_FUNCTION_NAME"):
    os.environ.pop(variable, None)
os.environ["DATABASE_PATH"] = str(TEST_DB)

from App.main import app
from App.database import create_tables, get_connection


class EndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if TEST_DB.exists():
            try:
                TEST_DB.unlink()
            except OSError:
                pass
        os.environ["DATABASE_PATH"] = str(TEST_DB)
        create_tables()
        cls.client = TestClient(app)


    def test_health_and_root(self):
        res = self.client.get("/health")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json(), {"status": "OK"})

        res_api = self.client.get("/api/health")
        self.assertEqual(res_api.status_code, 200)

        res_home = self.client.get("/")
        self.assertEqual(res_home.status_code, 200)
        self.assertIn("text/html", res_home.headers["content-type"])
        self.assertIn("AI Resume Scanning System", res_home.text)

    def test_vercel_requires_a_persistent_database(self):
        previous_vercel = os.environ.get("VERCEL")
        previous_database_url = os.environ.pop("DATABASE_URL", None)
        os.environ["VERCEL"] = "1"
        try:
            with self.assertRaisesRegex(RuntimeError, "DATABASE_URL"):
                get_connection()
        finally:
            if previous_vercel is None:
                os.environ.pop("VERCEL", None)
            else:
                os.environ["VERCEL"] = previous_vercel
            if previous_database_url is not None:
                os.environ["DATABASE_URL"] = previous_database_url

    def test_vercel_entrypoint_serves_health_without_database_url(self):
        entrypoint = Path(__file__).resolve().parents[2] / "api" / "index.py"
        with patch.dict(os.environ, {"VERCEL": "1"}, clear=False):
            os.environ.pop("DATABASE_URL", None)
            deployed_module = runpy.run_path(str(entrypoint))

        client = TestClient(deployed_module["app"])
        response = client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "OK"})
        self.assertEqual(client.get("/").status_code, 200)

    def test_vercel_entrypoint_skips_migration_without_legacy_database(self):
        entrypoint = Path(__file__).resolve().parents[2] / "api" / "index.py"
        with patch.dict(
            os.environ,
            {"VERCEL": "1", "DATABASE_URL": "postgresql://neon.invalid/resume_scanner"},
        ):
            with patch.object(Path, "is_file", return_value=False):
                deployed_module = runpy.run_path(str(entrypoint))

        client = TestClient(deployed_module["app"])
        response = client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "OK"})

    def test_vercel_uses_configured_postgres_database(self):
        database_url = "postgresql://neon.invalid/resume_scanner"
        psycopg_module = types.ModuleType("psycopg")
        psycopg_module.connect = Mock()
        rows_module = types.ModuleType("psycopg.rows")
        rows_module.dict_row = object()
        with patch.dict(
            os.environ,
            {"VERCEL": "1", "DATABASE_URL": database_url},
        ):
            with patch.dict(
                sys.modules,
                {"psycopg": psycopg_module, "psycopg.rows": rows_module},
            ):
                get_connection()

        psycopg_module.connect.assert_called_once_with(
            database_url,
            row_factory=rows_module.dict_row,
        )


    def test_job_roles_and_matching(self):
        # Test GET /api/jobs/roles
        res_roles = self.client.get("/api/jobs/roles")
        self.assertEqual(res_roles.status_code, 200)
        roles = res_roles.json()
        self.assertTrue(len(roles) > 0)
        self.assertTrue(any(r["title"] == "Python Developer" for r in roles))

        # Test POST /api/jobs/match
        res_match = self.client.post("/api/jobs/match", json={"skills": "Python, SQL, Django, Git"})
        self.assertEqual(res_match.status_code, 200)
        matches = res_match.json()
        self.assertTrue(len(matches) > 0)
        top_match = matches[0]
        self.assertEqual(top_match["title"], "Python Developer")
        self.assertGreater(top_match["match_score"], 50)

    def test_auth_flow(self):
        test_email = f"test_{os.urandom(4).hex()}@example.com"
        # Register
        res_reg = self.client.post("/api/auth/register", json={
            "name": "Jane Tester",
            "email": test_email,
            "password": "securepassword123"
        })
        self.assertEqual(res_reg.status_code, 201)
        user_id = res_reg.json().get("user_id")
        self.assertIsNotNone(user_id)

        connection = get_connection()
        stored_password = connection.execute(
            "SELECT password FROM users WHERE id = ?", (user_id,)
        ).fetchone()["password"]
        connection.close()
        self.assertNotEqual(stored_password, "securepassword123")
        self.assertTrue(stored_password.startswith("pbkdf2_sha256$"))

        # Login
        res_login = self.client.post("/api/auth/login", json={
            "email": test_email,
            "password": "securepassword123"
        })
        self.assertEqual(res_login.status_code, 200)
        data = res_login.json()
        self.assertEqual(data["name"], "Jane Tester")
        self.assertEqual(data["user_id"], user_id)

        repeated_login = self.client.post("/api/auth/login", json={
            "email": test_email,
            "password": "securepassword123",
        })
        self.assertEqual(repeated_login.status_code, 200)
        self.assertNotEqual(
            repeated_login.json()["session_token"],
            data["session_token"],
        )

        # Login with bad password
        res_bad = self.client.post("/api/auth/login", json={
            "email": test_email,
            "password": "wrongpassword"
        })
        self.assertEqual(res_bad.status_code, 401)

        # Accounts created before password hashing remain able to sign in.
        legacy_email = f"legacy_{os.urandom(4).hex()}@example.com"
        connection = get_connection()
        connection.execute(
            "INSERT INTO users (name, email, password) VALUES (?, ?, ?)",
            ("Legacy User", legacy_email, "pass"),
        )
        connection.commit()
        connection.close()
        legacy_login = self.client.post("/api/auth/login", json={
            "email": legacy_email,
            "password": "pass",
        })
        self.assertEqual(legacy_login.status_code, 200)

    def test_resume_upload_endpoint(self):
        sample_pdf = Path(__file__).resolve().parents[2] / "sample_resume.pdf"
        if not sample_pdf.exists():
            return

        email = f"resume_{os.urandom(4).hex()}@example.com"
        registration = self.client.post("/api/auth/register", json={
            "name": "Resume Tester",
            "email": email,
            "password": "securepassword123",
        })
        self.assertEqual(registration.status_code, 201)
        login = self.client.post("/api/auth/login", json={
            "email": email,
            "password": "securepassword123",
        })
        self.assertEqual(login.status_code, 200)
        headers = {"Authorization": f"Bearer {login.json()['session_token']}"}

        with open(sample_pdf, "rb") as f:
            res = self.client.post(
                "/api/resume/upload",
                files={"file": ("sample_resume.pdf", f, "application/pdf")},
                data={
                    "expected_role": "Python Developer",
                },
                headers=headers,
            )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIn("overall_score", data)
        self.assertIn("resume_skills", data)
        self.assertIn("matching_jobs", data)
        self.assertIn("tailored_resume_docx_base64", data)

        unauthorized_history = self.client.get("/api/resume/history")
        self.assertEqual(unauthorized_history.status_code, 401)

        history = self.client.get("/api/resume/history", headers=headers)
        self.assertEqual(history.status_code, 200)
        saved_analyses = history.json()
        self.assertEqual(len(saved_analyses), 1)
        self.assertEqual(saved_analyses[0]["overall_score"], data["overall_score"])
        self.assertEqual(saved_analyses[0]["resume_skills"], data["resume_skills"])
        self.assertEqual(
            saved_analyses[0]["matched_role"],
            data["recommended_job"]["title"],
        )

        other_email = f"other_{os.urandom(4).hex()}@example.com"
        self.client.post("/api/auth/register", json={
            "name": "Other User",
            "email": other_email,
            "password": "securepassword123",
        })
        other_login = self.client.post("/api/auth/login", json={
            "email": other_email,
            "password": "securepassword123",
        })
        self.assertEqual(
            self.client.get(
                "/api/resume/history",
                headers={"Authorization": f"Bearer {other_login.json()['session_token']}"},
            ).json(),
            [],
        )
        logout = self.client.post("/api/auth/logout", headers=headers)
        self.assertEqual(logout.status_code, 200)
        self.assertEqual(
            self.client.get("/api/resume/history", headers=headers).status_code,
            401,
        )


if __name__ == "__main__":
    unittest.main()

