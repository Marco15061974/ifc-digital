"""IFC Digital V6.6 - PostgreSQL-Integrationstests.
Ausschliesslich lokale Datenbank mit fiktiven Benutzern.
"""

import secrets
import unittest
from unittest.mock import patch

from auth import create_session
from sprint342.auth_service_v5 import AuthenticationServiceV5
from sprint342.user_management_service import UserManagementForbidden
from sprint342.user_management_write_v66 import UserManagementWriteV66


class FailingAuditCursor:
    def __init__(self, cursor):
        self.cursor = cursor

    def __enter__(self):
        self.cursor.__enter__()
        return self

    def __exit__(self, *args):
        return self.cursor.__exit__(*args)

    def __getattr__(self, name):
        return getattr(self.cursor, name)

    def execute(self, query, params=None):
        if "INSERT INTO IFC_ACCESS_AUDIT" in query.upper():
            raise RuntimeError("Simulated audit failure")
        return self.cursor.execute(query, params)


class FailingAuditConnection:
    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        self.connection.__enter__()
        return self

    def __exit__(self, *args):
        return self.connection.__exit__(*args)

    def cursor(self):
        return FailingAuditCursor(self.connection.cursor())


class V66IntegrationTests(unittest.TestCase):

    def setUp(self):
        secret = secrets.token_bytes(32)
        self.auth = AuthenticationServiceV5(
            database_url=(
                "postgresql://ifc_test@127.0.0.1:55432/ifc_test"
            ),
            session_secret=secret,
        )
        self.service = UserManagementWriteV66(self.auth)
        self.admin = create_session(1, secret)
        self.installer = create_session(2, secret)
        self.email = (
            "v66-test-" + secrets.token_hex(12)
            + "@ifc.example"
        )

        with self.auth.connect() as conn:
            db_name = conn.execute(
                "SELECT current_database()"
            ).fetchone()[0]
            self.assertEqual(db_name, "ifc_test")

            self.uid = conn.execute(
                """INSERT INTO ifc_users
                   (email, display_name, password_hash,
                    account_type, active)
                   VALUES (%s, %s, NULL, 'internal', FALSE)
                   RETURNING id""",
                (self.email, "V6.6 Test Original"),
            ).fetchone()[0]

    def tearDown(self):
        with self.auth.connect() as conn:
            conn.execute(
                """DELETE FROM ifc_access_audit
                   WHERE target_user_id = %s
                   AND action = %s""",
                (self.uid, "user.renamed_v66"),
            )
            conn.execute(
                """DELETE FROM ifc_users
                   WHERE id = %s AND email = %s
                   AND active = FALSE
                   AND password_hash IS NULL
                   AND account_type = 'internal'""",
                (self.uid, self.email),
            )

    def get_user(self):
        with self.auth.connect() as conn:
            return conn.execute(
                """SELECT display_name, active, password_hash
                   FROM ifc_users WHERE id = %s""",
                (self.uid,),
            ).fetchone()

    def test_01_admin_rename_and_audit(self):
        result = self.service.rename_internal_user(
            self.admin, self.uid, "V6.6 Neuer Name"
        )
        self.assertEqual(
            result["display_name"], "V6.6 Neuer Name"
        )
        self.assertEqual(
            self.get_user(),
            ("V6.6 Neuer Name", False, None),
        )

        with self.auth.connect() as conn:
            count = conn.execute(
                """SELECT count(*) FROM ifc_access_audit
                   WHERE target_user_id = %s
                   AND actor_user_id = 1
                   AND action = %s""",
                (self.uid, "user.renamed_v66"),
            ).fetchone()[0]

        self.assertEqual(count, 1)

    def test_02_installer_denied(self):
        with self.assertRaises(UserManagementForbidden):
            self.service.rename_internal_user(
                self.installer, self.uid, "Nicht erlaubt"
            )
        self.assertEqual(
            self.get_user()[0], "V6.6 Test Original"
        )

    def test_03_audit_failure_rollback(self):
        original_connect = self.auth.connect

        def failing_connect():
            return FailingAuditConnection(original_connect())

        with patch.object(
            self.auth, "connect", side_effect=failing_connect
        ):
            with self.assertRaisesRegex(
                RuntimeError, "Simulated audit failure"
            ):
                self.service.rename_internal_user(
                    self.admin, self.uid, "Nicht speichern"
                )

        self.assertEqual(
            self.get_user()[0], "V6.6 Test Original"
        )


if __name__ == "__main__":
    unittest.main()
