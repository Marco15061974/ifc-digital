"""V7.9 HTTP contracts; simulated services, no database."""
import json
import os
import unittest
from datetime import datetime, timezone
from http.client import HTTPConnection
from unittest.mock import patch

import psycopg

from sprint342 import server_staging_v79 as v79
from sprint342.server_staging_v76_test import V76RenameHTTPTests


class V79AssignmentHTTPTests(V76RenameHTTPTests):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(
            os.environ, {"IFC_V79_ASSIGNMENTS_TEST_ONLY": "1"}
        ))
        self.assignment_factory = self.enterContext(
            patch.object(v79, "UserAssignmentsV79")
        )
        self.assignment_service = self.assignment_factory.return_value
        self.assignment_service.set_role.return_value = {
            "user_id": 42, "roles": ["installer"],
            "changed": True, "session_version": 3,
            "login_required": True,
        }
        self.assignment_service.set_project.return_value = {
            "user_id": 42, "project_id": "PRJ-DEMO-001",
            "access_role": "viewer", "expires_at": None,
            "changed": True, "session_version": 3,
            "login_required": True,
        }
        self.assignment_service.get_options.return_value = {
            "roles": [], "projects": [], "project_roles": [],
        }
        self.assignment_service.describe.return_value = {
            "user_id": 42, "roles": [], "permissions": [],
            "projects": [],
        }
        self.httpd.RequestHandlerClass = v79.Handler

    def assignment_request(
        self, path=v79.ROLE_PATH, payload=None,
        token="fictional-v76-session", raw=None,
        origin=None, content_type="application/json",
    ):
        if payload is None:
            payload = {
                v79.ROLE_PATH: {
                    "user_id": 42, "role_code": "installer",
                },
                v79.PROJECT_PATH: {
                    "user_id": 42, "project_id": "PRJ-DEMO-001",
                    "access_role": "viewer", "expires_at": None,
                },
                v79.OPTIONS_PATH: {},
                v79.DETAIL_PATH: {"user_id": 42},
            }[path]
        body = raw if raw is not None else json.dumps(payload).encode()
        headers = {"Content-Type": content_type}
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        if origin is not None:
            headers["Origin"] = origin
        conn = HTTPConnection(
            "127.0.0.1", self.httpd.server_port, timeout=5
        )
        try:
            conn.request("POST", path, body=body, headers=headers)
            response = conn.getresponse()
            return (
                response.status, json.loads(response.read()),
                dict(response.getheaders()),
            )
        finally:
            conn.close()

    def test_79_01_requires_explicit_test_mode(self):
        with patch.dict(
            os.environ, {"IFC_V79_ASSIGNMENTS_TEST_ONLY": "0"}
        ):
            for path in v79.ASSIGNMENT_PATHS:
                self.assertEqual(
                    self.assignment_request(path)[0], 404
                )
        self.assignment_factory.assert_not_called()

    def test_79_02_requires_valid_session(self):
        for path in v79.ASSIGNMENT_PATHS:
            self.assertEqual(
                self.assignment_request(path, token=None)[0], 401
            )
        self.auth.authenticate.return_value = None
        for path in v79.ASSIGNMENT_PATHS:
            self.assertEqual(
                self.assignment_request(path)[0], 401
            )
        self.assignment_factory.assert_not_called()

    def test_79_03_checks_each_required_permission(self):
        for path in v79.ASSIGNMENT_PATHS:
            self.auth.has_permission.return_value = False
            self.assertEqual(
                self.assignment_request(path, raw=b"broken")[0],
                403,
            )
        self.assignment_factory.assert_not_called()

        self.auth.has_permission.side_effect = (
            lambda uid, permission: permission == "roles.manage"
        )
        self.assertEqual(
            self.assignment_request(v79.ROLE_PATH)[0], 200
        )
        for path in (
            v79.PROJECT_PATH, v79.OPTIONS_PATH, v79.DETAIL_PATH
        ):
            self.assertEqual(
                self.assignment_request(path)[0], 403
            )

        self.auth.has_permission.side_effect = (
            lambda uid, permission: permission == "assignments.manage"
        )
        self.assertEqual(
            self.assignment_request(v79.PROJECT_PATH)[0], 200
        )
        for path in (
            v79.ROLE_PATH, v79.OPTIONS_PATH, v79.DETAIL_PATH
        ):
            self.assertEqual(
                self.assignment_request(path)[0], 403
            )

    def test_79_04_rejects_invalid_request_shapes(self):
        for path in v79.ASSIGNMENT_PATHS:
            for raw in (b"{broken", b"[]", b"null"):
                self.assertEqual(
                    self.assignment_request(path, raw=raw)[0], 400
                )
            self.assertEqual(
                self.assignment_request(
                    path, payload={"unexpected": True}
                )[0],
                400,
            )

        for uid in (None, True, 0, -1, "42"):
            self.assertEqual(
                self.assignment_request(
                    payload={"user_id": uid, "role_code": "installer"}
                )[0],
                400,
            )
        self.assertEqual(
            self.assignment_request(payload={
                "user_id": 42, "role_code": "installer",
                "actor_id": 1,
            })[0],
            400,
        )
        self.assignment_factory.assert_not_called()

    def test_79_05_role_change_and_removal(self):
        status, data, headers = self.assignment_request()
        self.assertEqual(status, 200)
        self.assertEqual(data, {
            "status": "ok",
            "assignment": {
                "user_id": 42, "roles": ["installer"],
                "changed": True, "session_version": 3,
                "login_required": True,
            },
        })
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assignment_service.set_role.assert_called_once_with(
            "fictional-v76-session", 42, "installer"
        )

        self.assignment_service.set_role.reset_mock()
        self.assertEqual(
            self.assignment_request(payload={
                "user_id": 42, "role_code": None,
            })[0],
            200,
        )
        self.assignment_service.set_role.assert_called_once_with(
            "fictional-v76-session", 42, None
        )

    def test_79_06_project_assignment_expiration_and_removal(self):
        payload = {
            "user_id": 42, "project_id": "PRJ-DEMO-001",
            "access_role": "viewer",
            "expires_at": "2099-01-02T12:00:00Z",
        }
        status, data, headers = self.assignment_request(
            v79.PROJECT_PATH, payload=payload
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assignment_service.set_project.assert_called_once_with(
            "fictional-v76-session", 42, "PRJ-DEMO-001",
            "viewer", datetime(2099, 1, 2, 12, tzinfo=timezone.utc),
        )

        self.assignment_service.set_project.reset_mock()
        payload.update(access_role=None, expires_at=None)
        self.assertEqual(
            self.assignment_request(
                v79.PROJECT_PATH, payload=payload
            )[0],
            200,
        )
        self.assignment_service.set_project.assert_called_once_with(
            "fictional-v76-session", 42, "PRJ-DEMO-001",
            None, None,
        )

    def test_79_07_rejects_invalid_expiration(self):
        for expiration in (
            True, 123, {}, "", "morgen",
            "2099-01-02T12:00:00", "x" * 65,
        ):
            self.assertEqual(
                self.assignment_request(
                    v79.PROJECT_PATH,
                    payload={
                        "user_id": 42,
                        "project_id": "PRJ-DEMO-001",
                        "access_role": "viewer",
                        "expires_at": expiration,
                    },
                )[0],
                400,
            )
        self.assignment_service.set_project.assert_not_called()

    def test_79_08_options_and_details(self):
        for path, method, arguments in (
            (
                v79.OPTIONS_PATH,
                self.assignment_service.get_options,
                ("fictional-v76-session",),
            ),
            (
                v79.DETAIL_PATH,
                self.assignment_service.describe,
                ("fictional-v76-session", 42),
            ),
        ):
            status, data, headers = self.assignment_request(path)
            self.assertEqual(status, 200)
            self.assertEqual(data, {
                "status": "ok",
                "assignment": method.return_value,
            })
            self.assertEqual(headers["Cache-Control"], "no-store")
            method.assert_called_once_with(*arguments)

    def test_79_09_domain_errors_are_mapped(self):
        for method, path in (
            (self.assignment_service.set_role, v79.ROLE_PATH),
            (self.assignment_service.set_project, v79.PROJECT_PATH),
        ):
            for error, expected, code in (
                (
                    v79.AssignmentInputError("private-detail"),
                    400, "invalid_data",
                ),
                (
                    v79.AssignmentConflict("private-detail"),
                    409, "assignment_conflict",
                ),
                (
                    v79.UserManagementForbidden("Invalid session"),
                    401, "unauthorized",
                ),
                (
                    v79.UserManagementForbidden("Protected account"),
                    403, "forbidden",
                ),
            ):
                method.side_effect = error
                status, data, _ = self.assignment_request(path)
                self.assertEqual((status, data["code"]), (expected, code))
                self.assertNotIn("private-detail", json.dumps(data))
            method.side_effect = None

    def test_79_10_internal_errors_do_not_expose_details(self):
        for error in (
            psycopg.OperationalError("private-detail"),
            RuntimeError("private-detail"),
            ValueError("private-detail"),
        ):
            self.assignment_service.set_role.side_effect = error
            status, data, _ = self.assignment_request()
            self.assertEqual(status, 503)
            self.assertEqual(data["code"], "unavailable")
            self.assertNotIn("private-detail", json.dumps(data))

    def test_79_11_origin_and_json_requirements(self):
        for path in v79.ASSIGNMENT_PATHS:
            self.assertEqual(
                self.assignment_request(
                    path, origin="https://other.invalid"
                )[0],
                403,
            )
            self.assertEqual(
                self.assignment_request(
                    path, content_type="text/plain"
                )[0],
                415,
            )
        self.assignment_factory.assert_not_called()
        origin = "http://127.0.0.1:" + str(self.httpd.server_port)
        self.assertEqual(
            self.assignment_request(origin=origin)[0], 200
        )

    def test_79_12_preserves_existing_routes_and_safe_logs(self):
        with patch.object(v79.v78.Handler, "do_POST") as inherited:
            handler = object.__new__(v79.Handler)
            paths = (
                "/api/v1/auth/login",
                "/api/v1/auth/logout",
                "/api/v1/users",
                "/api/v1/users/rename",
                "/api/v1/users/deactivate",
                "/api/v1/users/reactivate",
                v79.v78.ISSUE_PATH,
                v79.v78.ACCEPT_PATH,
                v79.ROLE_PATH + "-extra",
            )
            for path in paths:
                handler.path = path
                handler.do_POST()
            self.assertEqual(inherited.call_count, len(paths))

        with patch.object(v79.Handler, "log_message") as logged:
            handler = object.__new__(v79.Handler)
            handler.path = v79.ROLE_PATH + "?secret=PRIVATE"
            handler.log_request(200)
        logged.assert_called_once_with("Assignment request: %s", "200")


def main():
    names = [
        name for name in unittest.defaultTestLoader.getTestCaseNames(
            V79AssignmentHTTPTests
        )
        if name.startswith("test_79_")
    ]
    if len(names) != 12:
        raise RuntimeError("Expected twelve V7.9 HTTP tests")
    suite = unittest.TestSuite(
        V79AssignmentHTTPTests(name) for name in names
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    success = (
        result.wasSuccessful() and result.testsRun == 12
        and not result.skipped and not result.expectedFailures
    )
    print("V7.9.2 HTTP: " + ("PASS (12/12)" if success else "FAIL"))
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
