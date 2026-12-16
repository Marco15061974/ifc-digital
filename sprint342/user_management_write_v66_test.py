"""IFC Digital V6.6 - Sicherheitstests ohne Datenbank."""

import unittest
from unittest.mock import MagicMock

from sprint342.user_management_service import (
    UserManagementForbidden,
)
from sprint342.user_management_write_v66 import (
    UserManagementWriteV66,
    UserManagementUpdateError,
    UserManagementNotFound,
)


class UserManagementV66Tests(unittest.TestCase):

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

        self.cursor.fetchone.return_value = (
            42, "test@ifc.example", False
        )

        self.service = UserManagementWriteV66(self.auth)

    def test_01_invalid_session(self):
        self.auth.authenticate.return_value = None

        with self.assertRaises(UserManagementForbidden):
            self.service.rename_internal_user(
                "invalid", 42, "Neuer Name"
            )

        self.auth.connect.assert_not_called()

    def test_02_missing_permission(self):
        self.auth.has_permission.return_value = False

        with self.assertRaises(UserManagementForbidden):
            self.service.rename_internal_user(
                "token", 42, "Neuer Name"
            )

        self.auth.connect.assert_not_called()

    def test_03_invalid_user_id(self):
        for uid in (None, True, False, 0, -1, "42"):
            with self.subTest(uid=uid):
                with self.assertRaises(
                    UserManagementUpdateError
                ):
                    self.service.rename_internal_user(
                        "token", uid, "Neuer Name"
                    )

        self.auth.connect.assert_not_called()

    def test_04_invalid_name(self):
        for name in (None, "", "   ", "X" * 121):
            with self.subTest(name=name):
                with self.assertRaises(
                    UserManagementUpdateError
                ):
                    self.service.rename_internal_user(
                        "token", 42, name
                    )

        self.auth.connect.assert_not_called()

    def test_05_authorized_rename_and_audit(self):
        result = self.service.rename_internal_user(
            "token", 42, " Neuer Name "
        )

        self.assertEqual(result["id"], 42)
        self.assertEqual(
            result["display_name"], "Neuer Name"
        )
        self.assertFalse(result["active"])

        calls = self.cursor.execute.call_args_list
        self.assertEqual(len(calls), 2)

        update_sql = " ".join(
            calls[0].args[0].upper().split()
        )
        audit_sql = " ".join(
            calls[1].args[0].upper().split()
        )

        self.assertIn("UPDATE IFC_USERS", update_sql)
        self.assertIn(
            "ACCOUNT_TYPE = 'INTERNAL'", update_sql
        )
        self.assertNotIn("PASSWORD_HASH", update_sql)
        self.assertIn(
            "INSERT INTO IFC_ACCESS_AUDIT", audit_sql
        )

        self.assertEqual(
            calls[0].args[1], ("Neuer Name", 42)
        )
        self.assertEqual(
            calls[1].args[1],
            (1, 42, "user.renamed_v66")
        )

    def test_06_user_not_found(self):
        self.cursor.fetchone.return_value = None

        with self.assertRaises(UserManagementNotFound):
            self.service.rename_internal_user(
                "token", 999999, "Neuer Name"
            )

        self.assertEqual(
            self.cursor.execute.call_count, 1
        )

    def test_07_audit_failure(self):
        self.cursor.execute.side_effect = [
            None,
            RuntimeError("Simulated audit failure"),
        ]

        with self.assertRaisesRegex(
            RuntimeError, "Simulated audit failure"
        ):
            self.service.rename_internal_user(
                "token", 42, "Neuer Name"
            )

        self.assertEqual(
            self.cursor.execute.call_count, 2
        )


if __name__ == "__main__":
    unittest.main()
