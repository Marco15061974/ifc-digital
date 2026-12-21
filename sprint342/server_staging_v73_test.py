"""IFC Digital V7.3 - Isolated user creation tests."""

import unittest
from unittest.mock import MagicMock, patch

from sprint342 import server_staging_v73 as v73


class V73UserCreationTests(unittest.TestCase):

    def setUp(self):
        self.handler = MagicMock()
        self.handler.bearer.return_value = "test-token"
        self.handler.read_json_object.return_value = {
            "email": "new@ifc.example",
            "display_name": "Test User",
        }

        self.auth = MagicMock()
        self.auth.authenticate.return_value = {"id": 1}
        self.auth.has_permission.return_value = True

        factory_patch = patch.object(
            v73.v69,
            "authentication_service",
            return_value=self.auth,
        )
        self.factory = factory_patch.start()
        self.addCleanup(factory_patch.stop)

        writer_patch = patch.object(
            v73, "UserManagementWriteV65"
        )
        self.writer_factory = writer_patch.start()
        self.addCleanup(writer_patch.stop)

        self.writer = self.writer_factory.return_value

        self.writer.create_inactive_user.return_value = {
            "id": 42,
            "email": "new@ifc.example",
            "display_name": "Test User",
            "active": False,
            "roles": [],
            "password_hash": "must-not-be-exposed",
        }

    def call_api(self):
        v73.Handler.handle_users_create(self.handler)

    def assert_status(self, expected):
        self.assertEqual(
            self.handler.send_json.call_args.args[0],
            expected,
        )

    def assert_no_write(self):
        self.writer_factory.assert_not_called()
        self.writer.create_inactive_user.assert_not_called()

    def test_01_missing_token(self):
        self.handler.bearer.return_value = None
        self.call_api()
        self.assert_status(401)
        self.factory.assert_not_called()
        self.handler.read_json_object.assert_not_called()
        self.assert_no_write()

    def test_02_invalid_session(self):
        self.auth.authenticate.return_value = None
        self.call_api()
        self.assert_status(401)
        self.handler.read_json_object.assert_not_called()
        self.assert_no_write()

    def test_03_missing_permission(self):
        self.auth.has_permission.return_value = False
        self.call_api()
        self.assert_status(403)
        self.handler.read_json_object.assert_not_called()
        self.assert_no_write()

    def test_04_invalid_json(self):
        self.handler.read_json_object.return_value = None
        self.call_api()
        self.assert_no_write()
        self.handler.send_json.assert_not_called()

    def test_05_unexpected_or_missing_fields(self):
        invalid_payloads = (
            {"email": "new@ifc.example"},
            {
                "email": "new@ifc.example",
                "display_name": "Test User",
                "active": True,
            },
            {
                "email": "new@ifc.example",
                "display_name": "Test User",
                "roles": ["admin"],
            },
            {
                "email": "new@ifc.example",
                "display_name": "Test User",
                "password": "forbidden",
            },
        )

        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                self.handler.send_json.reset_mock()
                self.handler.read_json_object.return_value = payload
                self.call_api()
                self.assert_status(400)
                self.assert_no_write()

    def test_06_successful_inactive_creation(self):
        self.call_api()
        self.assert_status(201)

        self.auth.has_permission.assert_called_once_with(
            1, "users.manage"
        )

        self.writer.create_inactive_user.assert_called_once_with(
            "test-token",
            "new@ifc.example",
            "Test User",
        )

        body = self.handler.send_json.call_args.args[1]

        self.assertEqual(body["status"], "created")
        self.assertEqual(body["user"]["id"], 42)
        self.assertFalse(body["user"]["active"])
        self.assertEqual(body["user"]["roles"], [])
        self.assertEqual(
            body["user"]["account_type"], "internal"
        )
        self.assertNotIn("password_hash", body["user"])
        self.assertEqual(set(body["user"]), {
            "id", "email", "display_name",
            "account_type", "active", "roles",
        })

    def test_07_validation_error(self):
        self.writer.create_inactive_user.side_effect = (
            v73.UserManagementInputError("Invalid email")
        )
        self.call_api()
        self.assert_status(400)

    def test_08_duplicate_email(self):
        self.writer.create_inactive_user.side_effect = (
            v73.UserManagementConflictError("Duplicate")
        )
        self.call_api()
        self.assert_status(409)

    def test_09_session_revoked_during_request(self):
        self.writer.create_inactive_user.side_effect = (
            v73.UserManagementForbidden("Invalid session")
        )
        self.call_api()
        self.assert_status(401)

    def test_10_permission_revoked_during_request(self):
        self.writer.create_inactive_user.side_effect = (
            v73.UserManagementForbidden("Access denied")
        )
        self.call_api()
        self.assert_status(403)

    def test_11_authentication_failure(self):
        self.auth.authenticate.side_effect = (
            v73.psycopg.OperationalError("Simulated failure")
        )
        self.call_api()
        self.assert_status(503)
        self.assert_no_write()

    def test_12_database_write_failure(self):
        self.writer.create_inactive_user.side_effect = (
            v73.psycopg.OperationalError("Simulated failure")
        )
        self.call_api()
        self.assert_status(503)

    def test_13_create_route(self):
        handler = object.__new__(v73.Handler)
        handler.path = "/api/v1/users"
        handler.handle_users_create = MagicMock()

        handler.do_POST()

        handler.handle_users_create.assert_called_once_with()

    def test_14_existing_routes_preserved(self):
        handler = object.__new__(v73.Handler)
        handler.path = "/api/v1/auth/logout"

        with patch.object(
            v73.v71.Handler,
            "do_POST",
            autospec=True,
        ) as parent:
            handler.do_POST()
            parent.assert_called_once_with(handler)

        self.assertIs(
            v73.Handler.do_GET,
            v73.v71.Handler.do_GET,
        )


if __name__ == "__main__":
    unittest.main()
