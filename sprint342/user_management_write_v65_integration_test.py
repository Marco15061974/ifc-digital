"""IFC Digital V6.5 - PostgreSQL integration tests.
Only local fictional database ifc_test.
"""

import secrets
import unittest

from auth import create_session
from auth_service import AuthenticationError
from sprint342.auth_service_v5 import AuthenticationServiceV5
from sprint342.user_management_service import UserManagementForbidden
from sprint342.user_management_write_v65 import (
    UserManagementWriteV65,
    UserManagementConflictError,
)

DB = "postgresql://ifc_test@127.0.0.1:55432/ifc_test"


class UserManagementV65IntegrationTests(unittest.TestCase):

    def setUp(self):
        secret = secrets.token_bytes(32)
        self.auth = AuthenticationServiceV5(
            database_url=DB,
            session_secret=secret,
        )
        self.service = UserManagementWriteV65(self.auth)
        self.admin = create_session(1, secret)
        self.installer = create_session(2, secret)
        self.email = (
            "v65-test-" + secrets.token_hex(12)
            + "@ifc.example"
        )

    def tearDown(self):
        with self.auth.connect() as conn:
            row = conn.execute(
                """SELECT id FROM ifc_users
                   WHERE email = %s
                   AND active = FALSE
                   AND password_hash IS NULL""",
                (self.email,),
            ).fetchone()
            if row:
                uid = row[0]
                conn.execute(
                    """DELETE FROM ifc_access_audit
                       WHERE target_user_id = %s
                       AND action = %s""",
                    (uid, "user.created_v65"),
                )
                conn.execute(
                    "DELETE FROM ifc_users WHERE id = %s",
                    (uid,),
                )

    def test_01_creation_audit_and_duplicate(self):
        result = self.service.create_inactive_user(
            self.admin, self.email, "V6.5 Testkonto"
        )
        uid = result["id"]
        self.assertFalse(result["active"])

        with self.auth.connect() as conn:
            user = conn.execute(
                """SELECT email, display_name,
                          password_hash, account_type, active
                   FROM ifc_users WHERE id = %s""",
                (uid,),
            ).fetchone()
            self.assertEqual(
                user,
                (self.email, "V6.5 Testkonto",
                 None, "internal", False),
            )

            role_count = conn.execute(
                """SELECT count(*) FROM ifc_user_roles
                   WHERE user_id = %s""",
                (uid,),
            ).fetchone()[0]
            self.assertEqual(role_count, 0)

            audit_count = conn.execute(
                """SELECT count(*) FROM ifc_access_audit
                   WHERE target_user_id = %s
                   AND actor_user_id = 1
                   AND action = %s""",
                (uid, "user.created_v65"),
            ).fetchone()[0]
            self.assertEqual(audit_count, 1)

        with self.assertRaises(AuthenticationError):
            self.auth.login(self.email, "test-password")

        with self.assertRaises(UserManagementConflictError):
            self.service.create_inactive_user(
                self.admin, self.email, "Duplikat"
            )

    def test_02_installer_cannot_create(self):
        with self.assertRaises(UserManagementForbidden):
            self.service.create_inactive_user(
                self.installer, self.email, "Unberechtigt"
            )


if __name__ == "__main__":
    unittest.main()
