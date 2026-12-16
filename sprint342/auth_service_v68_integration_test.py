"""IFC Digital V6.8 - Sitzungsversion Integration.
Nur lokale PostgreSQL-Testdatenbank.
"""

import secrets
import unittest

from auth import create_session, hash_password
from auth_service import AuthenticationError
from sprint342.auth_service_v68 import AuthenticationServiceV68
from sprint342.session_tokens_v68 import verify_session_v68


class V68IntegrationTests(unittest.TestCase):

    def setUp(self):
        self.secret = secrets.token_bytes(32)
        self.auth = AuthenticationServiceV68(
            database_url=(
                "postgresql://ifc_test@127.0.0.1:55432/ifc_test"
            ),
            session_secret=self.secret,
        )
        self.email = (
            "v68-test-" + secrets.token_hex(12)
            + "@ifc.example"
        )
        self.password = secrets.token_urlsafe(24)

        with self.auth.connect() as conn:
            db, user = conn.execute(
                "SELECT current_database(), current_user"
            ).fetchone()

            self.assertEqual(
                (db, user), ("ifc_test", "ifc_test")
            )

            self.uid = conn.execute(
                """
                INSERT INTO ifc_users
                (email, display_name, password_hash,
                 account_type, active)
                VALUES (%s, %s, %s, 'internal', TRUE)
                RETURNING id
                """,
                (
                    self.email,
                    "V6.8 Testkonto",
                    hash_password(self.password),
                ),
            ).fetchone()[0]

    def tearDown(self):
        if hasattr(self, "uid"):
            with self.auth.connect() as conn:
                conn.execute(
                    """
                    DELETE FROM ifc_users
                    WHERE id = %s AND email = %s
                    """,
                    (self.uid, self.email),
                )

    def test_01_versioned_login(self):
        token = self.auth.login(
            self.email, self.password
        )["token"]

        claims = verify_session_v68(
            token, self.secret
        )

        self.assertEqual(claims["sv"], 0)
        self.assertEqual(claims["uid"], self.uid)
        self.assertIsNotNone(
            self.auth.authenticate(token)
        )

    def test_02_legacy_token_rejected(self):
        old_token = create_session(
            self.uid, self.secret
        )

        self.assertIsNone(
            self.auth.authenticate(old_token)
        )

    def test_03_old_session_stays_blocked(self):
        token = self.auth.login(
            self.email, self.password
        )["token"]

        self.assertIsNotNone(
            self.auth.authenticate(token)
        )

        with self.auth.connect() as conn:
            conn.execute(
                """
                UPDATE ifc_users
                SET active = FALSE,
                    session_version = session_version + 1
                WHERE id = %s
                """,
                (self.uid,),
            )

        self.assertIsNone(
            self.auth.authenticate(token)
        )

        with self.assertRaises(AuthenticationError):
            self.auth.login(
                self.email, self.password
            )

        with self.auth.connect() as conn:
            conn.execute(
                """
                UPDATE ifc_users
                SET active = TRUE
                WHERE id = %s
                """,
                (self.uid,),
            )

        self.assertIsNone(
            self.auth.authenticate(token)
        )

        new_token = self.auth.login(
            self.email, self.password
        )["token"]

        claims = verify_session_v68(
            new_token, self.secret
        )

        self.assertEqual(claims["sv"], 1)
        self.assertIsNotNone(
            self.auth.authenticate(new_token)
        )


if __name__ == "__main__":
    unittest.main()
