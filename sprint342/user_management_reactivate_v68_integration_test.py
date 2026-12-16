"""IFC Digital V6.8 - Wiederaktivierungstests.
Nur lokale PostgreSQL-Testdatenbank.
"""

import secrets
import unittest

from auth import hash_password
from sprint342.auth_service_v68 import AuthenticationServiceV68
from sprint342.session_tokens_v68 import (
    create_session_v68,
    verify_session_v68,
)
from sprint342.user_management_service import UserManagementForbidden
from sprint342.user_management_deactivate_v68 import (
    UserManagementDeactivateV68,
)
from sprint342.user_management_reactivate_v68 import (
    UserManagementReactivateV68,
    UserReactivationError,
)


class V68ReactivationTests(unittest.TestCase):

    def setUp(self):
        secret = secrets.token_bytes(32)
        self.auth = AuthenticationServiceV68(
            database_url=(
                "postgresql://ifc_test@127.0.0.1:55432/ifc_test"
            ),
            session_secret=secret,
        )
        self.deactivate = UserManagementDeactivateV68(
            self.auth
        )
        self.reactivate = UserManagementReactivateV68(
            self.auth
        )
        self.email = (
            "v68-reactivate-" + secrets.token_hex(12)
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

            admin_version = conn.execute(
                """SELECT session_version
                   FROM ifc_users
                   WHERE id = 1 AND active = TRUE"""
            ).fetchone()[0]

            self.uid = conn.execute(
                """INSERT INTO ifc_users
                   (email, display_name, password_hash,
                    account_type, active)
                   VALUES (%s, %s, %s, 'internal', TRUE)
                   RETURNING id""",
                (
                    self.email,
                    "V6.8 Wiederaktivierung Test",
                    hash_password(self.password),
                ),
            ).fetchone()[0]

        self.admin = create_session_v68(
            1, secret, admin_version
        )

    def tearDown(self):
        if hasattr(self, "uid"):
            with self.auth.connect() as conn:
                conn.execute(
                    """DELETE FROM ifc_access_audit
                       WHERE target_user_id = %s""",
                    (self.uid,),
                )
                conn.execute(
                    """DELETE FROM ifc_users
                       WHERE id = %s AND email = %s""",
                    (self.uid, self.email),
                )

    def status(self):
        with self.auth.connect() as conn:
            return conn.execute(
                """SELECT active, session_version
                   FROM ifc_users WHERE id = %s""",
                (self.uid,),
            ).fetchone()

    def test_01_complete_lifecycle(self):
        old_token = self.auth.login(
            self.email, self.password
        )["token"]

        self.assertIsNotNone(
            self.auth.authenticate(old_token)
        )

        self.deactivate.deactivate_internal_user(
            self.admin, self.uid
        )
        self.assertEqual(self.status(), (False, 1))

        result = self.reactivate.reactivate_internal_user(
            self.admin, self.uid
        )
        self.assertTrue(result["active"])
        self.assertEqual(result["session_version"], 2)
        self.assertEqual(self.status(), (True, 2))

        self.assertIsNone(
            self.auth.authenticate(old_token)
        )

        new_token = self.auth.login(
            self.email, self.password
        )["token"]

        self.assertEqual(
            verify_session_v68(
                new_token, self.auth.session_secret
            )["sv"], 2
        )
        self.assertIsNotNone(
            self.auth.authenticate(new_token)
        )

        with self.auth.connect() as conn:
            count = conn.execute(
                """SELECT count(*)
                   FROM ifc_access_audit
                   WHERE target_user_id = %s
                     AND action IN (
                       'user.deactivated_v68',
                       'user.reactivated_v68'
                     )""",
                (self.uid,),
            ).fetchone()[0]
        self.assertEqual(count, 2)

    def test_02_missing_credentials(self):
        with self.auth.connect() as conn:
            conn.execute(
                """UPDATE ifc_users
                   SET active = FALSE, password_hash = NULL
                   WHERE id = %s""",
                (self.uid,),
            )

        with self.assertRaises(UserReactivationError):
            self.reactivate.reactivate_internal_user(
                self.admin, self.uid
            )

        self.assertEqual(self.status(), (False, 0))

    def test_03_admin_account_protected(self):
        with self.auth.connect() as conn:
            conn.execute(
                """UPDATE ifc_users SET active = FALSE
                   WHERE id = %s""",
                (self.uid,),
            )
            conn.execute(
                """INSERT INTO ifc_user_roles
                   (user_id, role_id)
                   SELECT %s, id FROM ifc_roles
                   WHERE code = 'admin'""",
                (self.uid,),
            )

        with self.assertRaises(UserManagementForbidden):
            self.reactivate.reactivate_internal_user(
                self.admin, self.uid
            )

        self.assertEqual(self.status(), (False, 0))

    def test_04_unauthorized_user(self):
        user_token = self.auth.login(
            self.email, self.password
        )["token"]

        with self.assertRaises(UserManagementForbidden):
            self.reactivate.reactivate_internal_user(
                user_token, self.uid
            )

        self.assertEqual(self.status(), (True, 0))


if __name__ == "__main__":
    unittest.main()
