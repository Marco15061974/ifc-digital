"""IFC Digital V6.7 - Isolierte Sicherheitstests."""

import unittest
from unittest.mock import MagicMock

from sprint342.user_management_service import (
    UserManagementForbidden,
)
from sprint342.user_management_deactivate_v67 import (
    UserManagementDeactivateV67,
    UserDeactivationError,
    UserDeactivationNotFound,
)


class V67Tests(unittest.TestCase):

    def setUp(self):
        self.auth = MagicMock()
        self.auth.authenticate.return_value = {"id": 1}
        self.auth.has_permission.side_effect = (
            lambda uid, permission: uid == 1
        )

        self.cursor = (
            self.auth.connect.return_value
            .__enter__.return_value
            .cursor.return_value
            .__enter__.return_value
        )

        self.cursor.fetchone.side_effect = [
            ("test@ifc.example", "internal", True),
            None,
            (2,),
        ]

        self.service = UserManagementDeactivateV67(
            self.auth
        )

    def test_01_invalid_session(self):
        self.auth.authenticate.return_value = None

        with self.assertRaises(UserManagementForbidden):
            self.service.deactivate_internal_user(
                "invalid", 2
            )

        self.auth.connect.assert_not_called()

    def test_02_missing_permission(self):
        self.auth.has_permission.side_effect = (
            lambda uid, permission: False
        )

        with self.assertRaises(UserManagementForbidden):
            self.service.deactivate_internal_user(
                "token", 2
            )

        self.auth.connect.assert_not_called()

    def test_03_invalid_user_id(self):
        for uid in (None, True, False, 0, -1, "2"):
            with self.subTest(uid=uid):
                with self.assertRaises(
                    UserDeactivationError
                ):
                    self.service.deactivate_internal_user(
                        "token", uid
                    )

        self.auth.connect.assert_not_called()

    def test_04_self_deactivation(self):
        with self.assertRaises(UserManagementForbidden):
            self.service.deactivate_internal_user(
                "token", 1
            )

        self.auth.connect.assert_not_called()

    def test_05_privileged_target(self):
        self.auth.has_permission.side_effect = (
            lambda uid, permission: True
        )

        with self.assertRaises(UserManagementForbidden):
            self.service.deactivate_internal_user(
                "token", 2
            )

        self.auth.connect.assert_not_called()

    def test_06_user_not_found(self):
        self.cursor.fetchone.side_effect = [None]

        with self.assertRaises(UserDeactivationNotFound):
            self.service.deactivate_internal_user(
                "token", 2
            )

    def test_07_external_or_inactive(self):
        cases = [
            (
                ("test@ifc.example", "external", True),
                UserDeactivationNotFound,
            ),
            (
                ("test@ifc.example", "internal", False),
                UserDeactivationError,
            ),
        ]

        for row, error in cases:
            with self.subTest(row=row):
                self.cursor.fetchone.side_effect = [row]

                with self.assertRaises(error):
                    self.service.deactivate_internal_user(
                        "token", 2
                    )

    def test_08_admin_role_protected(self):
        self.cursor.fetchone.side_effect = [
            ("admin@ifc.example", "internal", True),
            (1,),
        ]

        with self.assertRaises(UserManagementForbidden):
            self.service.deactivate_internal_user(
                "token", 2
            )

        self.assertEqual(
            self.cursor.execute.call_count, 2
        )

    def test_09_authorized_deactivation(self):
        result = self.service.deactivate_internal_user(
            "token", 2
        )

        self.assertEqual(
            result, {"id": 2, "active": False}
        )

        calls = self.cursor.execute.call_args_list
        self.assertEqual(len(calls), 4)

        update_sql = " ".join(
            calls[2].args[0].upper().split()
        )
        audit_sql = " ".join(
            calls[3].args[0].upper().split()
        )

        self.assertIn("UPDATE IFC_USERS", update_sql)
        self.assertIn("ACTIVE = FALSE", update_sql)
        self.assertIn(
            "INSERT INTO IFC_ACCESS_AUDIT",
            audit_sql,
        )
        self.assertEqual(
            calls[3].args[1],
            (1, 2, "user.deactivated_v67"),
        )

    def test_10_update_failure(self):
        self.cursor.fetchone.side_effect = [
            ("test@ifc.example", "internal", True),
            None,
            None,
        ]

        with self.assertRaises(UserDeactivationError):
            self.service.deactivate_internal_user(
                "token", 2
            )

        self.assertEqual(
            self.cursor.execute.call_count, 3
        )

    def test_11_audit_failure(self):
        self.cursor.execute.side_effect = [
            None,
            None,
            None,
            RuntimeError("Simulated audit failure"),
        ]

        with self.assertRaisesRegex(
            RuntimeError, "Simulated audit failure"
        ):
            self.service.deactivate_internal_user(
                "token", 2
            )


if __name__ == "__main__":
    unittest.main()
