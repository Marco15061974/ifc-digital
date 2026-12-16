"""IFC Digital V6.5 - Transaction rollback test."""

import secrets
import unittest
from unittest.mock import patch

from auth import create_session
from sprint342.auth_service_v5 import AuthenticationServiceV5
from sprint342.user_management_write_v65 import UserManagementWriteV65


class FailingAuditCursor:
    def __init__(self, cursor):
        self.cursor_obj = cursor

    def __enter__(self):
        self.cursor_obj.__enter__()
        return self

    def __exit__(self, *args):
        return self.cursor_obj.__exit__(*args)

    def __getattr__(self, name):
        return getattr(self.cursor_obj, name)

    def execute(self, query, params=None):
        if "INSERT INTO ifc_access_audit" in query:
            raise RuntimeError("Simulated audit failure")
        return self.cursor_obj.execute(query, params)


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


class RollbackTest(unittest.TestCase):
    def test_audit_failure_rolls_back_user(self):
        secret = secrets.token_bytes(32)
        auth = AuthenticationServiceV5(
            database_url=(
                "postgresql://ifc_test@127.0.0.1:55432/ifc_test"
            ),
            session_secret=secret,
        )
        service = UserManagementWriteV65(auth)
        token = create_session(1, secret)
        email = (
            "v65-rollback-" + secrets.token_hex(12)
            + "@ifc.example"
        )

        original_connect = auth.connect

        def failing_connect():
            return FailingAuditConnection(original_connect())

        with patch.object(auth, "connect", side_effect=failing_connect):
            with self.assertRaisesRegex(
                RuntimeError, "Simulated audit failure"
            ):
                service.create_inactive_user(
                    token, email, "Rollback Test"
                )

        with original_connect() as conn:
            count = conn.execute(
                "SELECT count(*) FROM ifc_users WHERE email = %s",
                (email,),
            ).fetchone()[0]

        self.assertEqual(count, 0)


if __name__ == "__main__":
    unittest.main()
