"""IFC Digital V7.1 - Isolated user API tests."""

import unittest
from unittest.mock import MagicMock, patch

from sprint342 import server_staging_v71 as v71


class V71UserAPITests(unittest.TestCase):

    def setUp(self):
        self.handler = MagicMock()
        self.handler.bearer.return_value = "test-token"
        self.auth = MagicMock()

        patcher = patch.object(
            v71.v69, "authentication_service",
            return_value=self.auth
        )
        self.factory = patcher.start()
        self.addCleanup(patcher.stop)

    def call_api(self):
        v71.Handler.handle_users_list(self.handler)

    def test_01_missing_token(self):
        self.handler.bearer.return_value = None
        self.call_api()
        self.assertEqual(
            self.handler.send_json.call_args.args[0], 401
        )
        self.factory.assert_not_called()

    def test_02_invalid_session(self):
        self.auth.authenticate.return_value = None
        self.call_api()
        self.assertEqual(
            self.handler.send_json.call_args.args[0], 401
        )
        self.auth.connect.assert_not_called()

    def test_03_missing_permission(self):
        self.auth.authenticate.return_value = {"id": 2}
        self.auth.has_permission.return_value = False
        self.call_api()
        self.assertEqual(
            self.handler.send_json.call_args.args[0], 403
        )
        self.auth.connect.assert_not_called()

    def test_04_authorized_user(self):
        self.auth.authenticate.return_value = {"id": 1}
        self.auth.has_permission.return_value = True

        cursor = (
            self.auth.connect.return_value
            .__enter__.return_value
            .cursor.return_value
            .__enter__.return_value
        )

        cursor.fetchall.return_value = [
            (1, "admin@ifc.example", "Test Admin",
             "internal", True, ["admin"])
        ]

        self.call_api()
        code, body = self.handler.send_json.call_args.args

        self.assertEqual(code, 200)
        self.assertEqual(body["status"], "ok")
        self.assertEqual(len(body["users"]), 1)

        self.assertEqual(set(body["users"][0]), {
            "id", "email", "display_name",
            "account_type", "active", "roles"
        })

        self.auth.has_permission.assert_called_once_with(
            1, "users.manage"
        )

    def test_05_database_failure(self):
        self.auth.authenticate.side_effect = (
            v71.psycopg.OperationalError("Simulated failure")
        )
        self.call_api()
        self.assertEqual(
            self.handler.send_json.call_args.args[0], 503
        )


if __name__ == "__main__":
    unittest.main()
