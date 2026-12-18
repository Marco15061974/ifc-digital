"""IFC Digital - Integration Tests V6.3.

Local PostgreSQL test database only.
Requires the five existing fictional V6 test users.
"""

import secrets
import time
import unittest

from auth_service import AuthenticationService, create_session
from sprint342.user_management_service import (
    UserManagementService,
    UserManagementForbidden,
)


class UserManagementIntegrationTests(unittest.TestCase):

    def setUp(self):
        self.secret = secrets.token_bytes(32)
        self.auth = AuthenticationService(
            database_url=(
                "postgresql://ifc_test@127.0.0.1:55432/ifc_test"
            ),
            session_secret=self.secret,
        )
        self.service = UserManagementService(self.auth)

    def denied(self, token, reason):
        with self.assertRaisesRegex(
            UserManagementForbidden, reason
        ):
            self.service.list_users(token)

    def test_01_admin(self):
        token = create_session(1, self.secret)
        users = self.service.list_users(token)
        self.assertEqual(len(users), 5)
        self.assertEqual(
            {u["id"] for u in users}, {1, 2, 3, 4, 5}
        )
        for user in users:
            self.assertEqual(
                set(user),
                {
                    "id", "email", "display_name",
                    "account_type", "active", "roles"
                }
            )

    def test_02_installer(self):
        self.denied(
            create_session(2, self.secret),
            "User management access denied"
        )

    def test_03_office(self):
        self.denied(
            create_session(3, self.secret),
            "User management access denied"
        )

    def test_04_inactive_admin(self):
        self.denied(
            create_session(4, self.secret),
            "Invalid session"
        )

    def test_05_external(self):
        self.denied(
            create_session(5, self.secret),
            "User management access denied"
        )

    def test_06_invalid_session(self):
        self.denied("invalid-token", "Invalid session")

    def test_07_expired_session(self):
        token = create_session(
            1, self.secret,
            ttl_seconds=60,
            now=int(time.time()) - 120
        )
        self.denied(token, "Invalid session")

    def test_08_wrong_signature(self):
        token = create_session(
            1, secrets.token_bytes(32)
        )
        self.denied(token, "Invalid session")

    def test_09_unknown_user(self):
        self.denied(
            create_session(999999, self.secret),
            "Invalid session"
        )


if __name__ == "__main__":
    unittest.main()
