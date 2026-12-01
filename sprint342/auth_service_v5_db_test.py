"""IFC Digital - Authentication V5 database tests.

Sprint 342 - Staging V5.
Run only against the isolated GitHub test database.
"""

import os
import secrets
import unittest

import psycopg

from auth import create_session
from sprint342.auth_service_v5 import (
    AuthenticationServiceV5,
)


TEST_DATABASE_URL = (
    "postgresql://ifc_test:ifc_test_only"
    "@127.0.0.1:5432/ifc_session_test"
)


class AuthenticationV5DatabaseTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        if os.environ.get("GITHUB_ACTIONS") != "true":
            raise RuntimeError(
                "ABORT: GitHub Actions required"
            )

        if os.environ.get("DATABASE_URL") != TEST_DATABASE_URL:
            raise RuntimeError(
                "ABORT: Isolated test database required"
            )

        cls.database_url = TEST_DATABASE_URL

        with psycopg.connect(
            cls.database_url,
            connect_timeout=10,
        ) as conn:
            database = conn.execute(
                "SELECT current_database()"
            ).fetchone()[0]

            if database != "ifc_session_test":
                raise RuntimeError(
                    "ABORT: Wrong database"
                )

            table = conn.execute(
                "SELECT to_regclass(%s)",
                ("public.ifc_session_revocations",),
            ).fetchone()[0]

            if table is None:
                raise RuntimeError(
                    "ABORT: Migration 004 missing"
                )

    def setUp(self):
        self.secret = secrets.token_bytes(32)

        self.service = AuthenticationServiceV5(
            database_url=self.database_url,
            session_secret=self.secret,
        )

        self.email = (
            "v5-test-"
            + secrets.token_hex(12)
            + "@ifc-digital.test"
        )

        with psycopg.connect(
            self.database_url,
            connect_timeout=10,
        ) as conn:
            self.user_id = conn.execute(
                """
                INSERT INTO public.ifc_users
                    (email, display_name, active)
                VALUES (%s, %s, TRUE)
                RETURNING id
                """,
                (self.email, "IFC V5 DB Test"),
            ).fetchone()[0]

        self.addCleanup(self.delete_test_user)

        self.token = create_session(
            self.user_id,
            self.secret,
            ttl_seconds=3600,
        )

    def delete_test_user(self):
        with psycopg.connect(
            self.database_url,
            connect_timeout=10,
        ) as conn:
            conn.execute(
                """
                DELETE FROM public.ifc_users
                WHERE id = %s AND email = %s
                """,
                (self.user_id, self.email),
            )

    def new_service(self):
        return AuthenticationServiceV5(
            database_url=self.database_url,
            session_secret=self.secret,
        )

    def test_01_valid_session_accepted(self):
        user = self.service.authenticate(self.token)

        self.assertIsNotNone(user)
        self.assertEqual(user["id"], self.user_id)
        self.assertEqual(user["email"], self.email)

    def test_02_invalid_session_rejected(self):
        self.assertIsNone(
            self.service.authenticate("invalid")
        )

    def test_03_logout_revokes_session(self):
        self.assertIsNotNone(
            self.service.authenticate(self.token)
        )

        self.assertTrue(
            self.service.logout(self.token)
        )

        self.assertIsNone(
            self.service.authenticate(self.token)
        )

    def test_04_revocation_persists(self):
        self.assertTrue(
            self.service.logout(self.token)
        )

        another_service = self.new_service()

        self.assertIsNone(
            another_service.authenticate(self.token)
        )

    def test_05_other_session_unaffected(self):
        other_token = create_session(
            self.user_id,
            self.secret,
            ttl_seconds=3600,
        )

        self.assertTrue(
            self.service.logout(self.token)
        )

        self.assertIsNone(
            self.service.authenticate(self.token)
        )

        self.assertIsNotNone(
            self.service.authenticate(other_token)
        )

    def test_06_inactive_user_rejected(self):
        with psycopg.connect(
            self.database_url,
            connect_timeout=10,
        ) as conn:
            conn.execute(
                """
                UPDATE public.ifc_users
                SET active = FALSE
                WHERE id = %s
                """,
                (self.user_id,),
            )

        self.assertIsNone(
            self.service.authenticate(self.token)
        )

    def test_07_expired_session_rejected(self):
        token = create_session(
            self.user_id,
            self.secret,
            ttl_seconds=60,
            now=1000,
        )

        self.assertIsNone(
            self.service.authenticate(token)
        )

    def test_08_wrong_signature_rejected(self):
        token = create_session(
            self.user_id,
            secrets.token_bytes(32),
            ttl_seconds=3600,
        )

        self.assertIsNone(
            self.service.authenticate(token)
        )

    def test_09_revocation_stored_in_database(self):
        self.assertTrue(
            self.service.logout(self.token)
        )

        with psycopg.connect(
            self.database_url,
            connect_timeout=10,
        ) as conn:
            count = conn.execute(
                """
                SELECT COUNT(*)
                FROM public.ifc_session_revocations
                WHERE user_id = %s
                AND expires_at > NOW()
                """,
                (self.user_id,),
            ).fetchone()[0]

        self.assertEqual(count, 1)

    def test_10_invalid_logout_rejected(self):
        self.assertFalse(
            self.service.logout("invalid")
        )

        self.assertIsNotNone(
            self.service.authenticate(self.token)
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
