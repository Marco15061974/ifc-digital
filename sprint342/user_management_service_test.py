
"""IFC Digital - User Management Service Tests.

Sprint 342 - V6.2.
Isolated unit tests without database access.
"""

import unittest
from unittest.mock import MagicMock

try:
    from .user_management_service import (
        UserManagementService,
        UserManagementForbidden,
    )
except ImportError:
    from user_management_service import (
        UserManagementService,
        UserManagementForbidden,
    )


class UserManagementServiceTests(unittest.TestCase):

    def setUp(self):
        self.auth = MagicMock()
        self.auth.authenticate.return_value = {"id": 1}
        self.auth.has_permission.return_value = True

        self.connection = (
            self.auth.connect.return_value
            .__enter__.return_value
        )

        self.cursor = (
            self.connection.cursor.return_value
            .__enter__.return_value
        )

        self.cursor.fetchall.return_value = []

        self.service = UserManagementService(self.auth)
        self.token = "simulated-test-token"

    def test_01_invalid_session(self):
        self.auth.authenticate.return_value = None

        with self.assertRaisesRegex(
            UserManagementForbidden,
            "Invalid session"
        ):
            self.service.list_users(self.token)

        self.auth.has_permission.assert_not_called()
        self.auth.connect.assert_not_called()

    def test_02_missing_permission(self):
        self.auth.authenticate.return_value = {"id": 2}
        self.auth.has_permission.return_value = False

        with self.assertRaisesRegex(
            UserManagementForbidden,
            "User management access denied"
        ):
            self.service.list_users(self.token)

        self.auth.has_permission.assert_called_once_with(
            2, "users.manage"
        )

        self.auth.connect.assert_not_called()

    def test_03_authorized_admin(self):
        self.cursor.fetchall.return_value = [
            (
                1,
                "admin@ifc.example",
                "Test Admin",
                "internal",
                True,
                ["admin"],
            )
        ]

        result = self.service.list_users(self.token)

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["id"], 1)
        self.assertEqual(result[0]["roles"], ["admin"])

        self.auth.authenticate.assert_called_once_with(
            self.token
        )

        self.auth.has_permission.assert_called_once_with(
            1, "users.manage"
        )

        self.auth.connect.assert_called_once()
        self.cursor.execute.assert_called_once()

    def test_04_empty_user_list(self):
        result = self.service.list_users(self.token)
        self.assertEqual(result, [])

    def test_05_multiple_roles(self):
        self.cursor.fetchall.return_value = [
            (
                3,
                "office@ifc.example",
                "Test Office",
                "internal",
                True,
                ["office", "surveyor"],
            )
        ]

        result = self.service.list_users(self.token)

        self.assertEqual(
            result[0]["roles"],
            ["office", "surveyor"]
        )

    def test_06_inactive_user(self):
        self.cursor.fetchall.return_value = [
            (
                4,
                "inactive@ifc.example",
                "Inactive User",
                "internal",
                False,
                [],
            )
        ]

        result = self.service.list_users(self.token)

        self.assertIs(result[0]["active"], False)
        self.assertEqual(result[0]["roles"], [])

    def test_07_safe_output_fields(self):
        self.cursor.fetchall.return_value = [
            (
                1,
                "admin@ifc.example",
                "Test Admin",
                "internal",
                True,
                ["admin"],
            )
        ]

        result = self.service.list_users(self.token)

        expected = {
            "id": 1,
            "email": "admin@ifc.example",
            "display_name": "Test Admin",
            "account_type": "internal",
            "active": True,
            "roles": ["admin"],
        }

        self.assertEqual(result[0], expected)

    def test_08_denied_access_no_database(self):
        self.auth.has_permission.return_value = False

        with self.assertRaises(UserManagementForbidden):
            self.service.list_users(self.token)

        self.auth.connect.assert_not_called()
        self.cursor.execute.assert_not_called()
        self.cursor.fetchall.assert_not_called()

    def test_09_read_only_query(self):
        self.service.list_users(self.token)

        query = self.cursor.execute.call_args[0][0]
        normalized = " ".join(query.upper().split())

        self.assertTrue(normalized.startswith("SELECT "))

        for forbidden in (
            "INSERT ",
            "UPDATE ",
            "DELETE ",
            "DROP ",
            "ALTER ",
            "PASSWORD",
            "TOKEN",
            "SECRET",
        ):
            self.assertNotIn(forbidden, normalized)

    def test_10_database_error(self):
        self.auth.connect.side_effect = RuntimeError(
            "Simulated database error"
        )

        with self.assertRaisesRegex(
            RuntimeError,
            "Simulated database error"
        ):
            self.service.list_users(self.token)


if __name__ == "__main__":
    unittest.main(verbosity=2)
