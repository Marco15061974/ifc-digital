"""IFC Digital V6.5 - Isolierte Sicherheitstests."""

import unittest
from unittest.mock import MagicMock
from psycopg.errors import UniqueViolation

from sprint342.user_management_service import UserManagementForbidden
from sprint342.user_management_write_v65 import (
    UserManagementWriteV65,
    UserManagementInputError,
    UserManagementConflictError,
)


class UserManagementWriteV65Tests(unittest.TestCase):

    def setUp(self):
        self.auth = MagicMock()
        self.auth.authenticate.return_value = {"id": 1}
        self.auth.has_permission.return_value = True

        self.cursor = (
            self.auth.connect.return_value
            .__enter__.return_value
            .cursor.return_value
            .__enter__.return_value
        )
        self.cursor.fetchone.return_value = (42,)
        self.service = UserManagementWriteV65(self.auth)

    def test_01_invalid_session(self):
        self.auth.authenticate.return_value = None
        with self.assertRaises(UserManagementForbidden):
            self.service.create_inactive_user(
                "invalid", "test@ifc.example", "Test"
            )
        self.auth.connect.assert_not_called()

    def test_02_missing_permission(self):
        self.auth.has_permission.return_value = False
        with self.assertRaises(UserManagementForbidden):
            self.service.create_inactive_user(
                "token", "test@ifc.example", "Test"
            )
        self.auth.connect.assert_not_called()

    def test_03_invalid_email(self):
        for email in ("", "invalid", "test@invalid", "a b@test.de"):
            with self.subTest(email=email):
                with self.assertRaises(UserManagementInputError):
                    self.service.create_inactive_user(
                        "token", email, "Test"
                    )
        self.auth.connect.assert_not_called()

    def test_04_invalid_name(self):
        for name in ("", "   ", "X" * 121):
            with self.subTest(name=name):
                with self.assertRaises(UserManagementInputError):
                    self.service.create_inactive_user(
                        "token", "test@ifc.example", name
                    )
        self.auth.connect.assert_not_called()

    def test_05_inactive_creation_and_audit(self):
        result = self.service.create_inactive_user(
            "token", " TEST@IFC.EXAMPLE ", " Test User "
        )
        self.assertEqual(result["id"], 42)
        self.assertEqual(result["email"], "test@ifc.example")
        self.assertEqual(result["display_name"], "Test User")
        self.assertFalse(result["active"])
        self.assertEqual(result["roles"], [])

        calls = self.cursor.execute.call_args_list
        self.assertEqual(len(calls), 2)
        insert_sql = " ".join(calls[0].args[0].upper().split())
        audit_sql = " ".join(calls[1].args[0].upper().split())
        self.assertIn("INSERT INTO IFC_USERS", insert_sql)
        self.assertIn("NULL, 'INTERNAL', FALSE", insert_sql)
        self.assertIn("INSERT INTO IFC_ACCESS_AUDIT", audit_sql)
        self.assertEqual(
            calls[0].args[1],
            ("test@ifc.example", "Test User"),
        )
        self.assertEqual(
            calls[1].args[1],
            (1, 42, "user.created_v65"),
        )

    def test_06_duplicate_email(self):
        self.cursor.execute.side_effect = UniqueViolation(
            "Simulated duplicate email"
        )
        with self.assertRaises(UserManagementConflictError):
            self.service.create_inactive_user(
                "token", "test@ifc.example", "Test"
            )


if __name__ == "__main__":
    unittest.main()
