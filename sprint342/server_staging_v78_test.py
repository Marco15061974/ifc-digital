"""V7.8 HTTP contracts with simulated services; no database access."""
import json
import os
import unittest
from http.client import HTTPConnection
from unittest.mock import patch

import psycopg

from sprint342 import server_staging_v78 as v78
from sprint342.server_staging_v76_test import V76RenameHTTPTests


CODE = "A" * 43
PASSWORD = "Fiktives-V78-Passwort!"


class V78InvitationHTTPTests(V76RenameHTTPTests):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(
            os.environ, {"IFC_V78_INVITATIONS_TEST_ONLY": "1"}))
        self.invitation_factory = self.enterContext(
            patch.object(v78, "UserInvitationsV78"))
        self.invitation_service = self.invitation_factory.return_value
        self.invitation_service.issue.return_value = {
            "id": 7, "user_id": 42, "invitation_token": CODE,
            "expires_at": "2026-12-24T12:00:00+00:00",
            "private": "must-not-be-returned",
        }
        self.invitation_service.accept.return_value = {
            "user_id": 42, "active": False, "approval_required": True,
            "password_hash": "must-not-be-returned",
        }
        self.httpd.RequestHandlerClass = v78.Handler

    def invitation_request(self, issue=True, payload=None,
                           token="fictional-v76-session", raw=None,
                           origin=None, content_type="application/json",
                           path=None):
        path = path or (v78.ISSUE_PATH if issue else v78.ACCEPT_PATH)
        if payload is None:
            payload = ({"user_id": 42} if issue else {
                "invitation_token": CODE, "password": PASSWORD,
            })
        body = raw if raw is not None else json.dumps(payload).encode()
        headers = {"Content-Type": content_type}
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        if origin is not None:
            headers["Origin"] = origin
        conn = HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=5)
        try:
            conn.request("POST", path, body=body, headers=headers)
            response = conn.getresponse()
            return (response.status, json.loads(response.read()),
                    dict(response.getheaders()))
        finally:
            conn.close()

    def test_78_01_disabled_without_explicit_test_mode(self):
        with patch.dict(os.environ, {"IFC_V78_INVITATIONS_TEST_ONLY": "0"}):
            for issue in (False, True):
                self.assertEqual(self.invitation_request(issue)[0], 404)
        self.invitation_factory.assert_not_called()

    def test_78_02_issue_requires_session_and_permission(self):
        self.assertEqual(
            self.invitation_request(token=None)[0], 401)
        self.auth.authenticate.return_value = None
        self.assertEqual(self.invitation_request()[0], 401)
        self.auth.authenticate.return_value = {"id": 1}
        self.auth.has_permission.return_value = False
        self.assertEqual(
            self.invitation_request(raw=b"broken-json")[0], 403)
        self.invitation_factory.assert_not_called()

    def test_78_03_request_shape_and_invalid_ids(self):
        for issue in (False, True):
            for raw in (b"{broken", b"[]", b"null"):
                self.assertEqual(
                    self.invitation_request(issue, raw=raw)[0], 400)
            for payload in ({}, {"unexpected": True}):
                self.assertEqual(
                    self.invitation_request(issue, payload=payload)[0], 400)
        for uid in (None, True, 0, -1, "42"):
            self.assertEqual(self.invitation_request(
                payload={"user_id": uid})[0], 400)
        for payload in (
            {"user_id": 42, "active": True},
            {"invitation_token": CODE, "password": PASSWORD, "roles": ["admin"]},
        ):
            self.assertEqual(self.invitation_request(
                issue="user_id" in payload, payload=payload)[0], 400)
        self.invitation_factory.assert_not_called()

    def test_78_04_issue_returns_only_allowed_fields(self):
        status, data, headers = self.invitation_request()
        self.assertEqual(status, 201)
        self.assertEqual(data, {
            "status": "created",
            "invitation": {
                "id": 7, "user_id": 42, "invitation_token": CODE,
                "expires_at": "2026-12-24T12:00:00+00:00",
            },
        })
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.invitation_service.issue.assert_called_once_with(
            "fictional-v76-session", 42)

    def test_78_05_accept_without_session_does_not_activate(self):
        status, data, headers = self.invitation_request(False, token=None)
        self.assertEqual(status, 200)
        self.assertEqual(data, {
            "status": "ok",
            "user": {
                "id": 42, "active": False, "approval_required": True,
            },
        })
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.auth.authenticate.assert_not_called()
        self.invitation_service.accept.assert_called_once_with(CODE, PASSWORD)

    def test_78_06_domain_errors_are_mapped(self):
        self.invitation_service.issue.side_effect = v78.InvitationUnavailable()
        self.assertEqual(self.invitation_request()[0], 409)
        self.invitation_service.accept.side_effect = v78.InvitationUnavailable()
        self.assertEqual(self.invitation_request(False)[0], 400)
        self.invitation_service.accept.side_effect = v78.InvitationPasswordError()
        status, data, _ = self.invitation_request(False)
        self.assertEqual((status, data["code"]), (400, "password_policy"))
        for reason, expected in (("Invalid session", 401), ("Access denied", 403)):
            self.invitation_service.issue.side_effect = (
                v78.UserManagementForbidden(reason))
            self.assertEqual(self.invitation_request()[0], expected)

    def test_78_07_internal_failures_do_not_expose_details(self):
        for issue in (False, True):
            method = (self.invitation_service.issue if issue
                      else self.invitation_service.accept)
            for error in (
                psycopg.OperationalError("private-detail"),
                RuntimeError("private-detail"),
                ValueError("private-detail"),
            ):
                method.side_effect = error
                status, data, _ = self.invitation_request(issue)
                self.assertEqual(status, 503)
                self.assertNotIn("private-detail", json.dumps(data))

    def test_78_08_origin_and_json_requirements(self):
        for issue in (False, True):
            self.assertEqual(self.invitation_request(
                issue, origin="https://other.invalid")[0], 403)
            self.assertEqual(self.invitation_request(
                issue, content_type="text/plain")[0], 415)
        self.invitation_factory.assert_not_called()
        origin = "http://127.0.0.1:" + str(self.httpd.server_port)
        self.assertEqual(self.invitation_request(origin=origin)[0], 201)

    def test_78_09_previous_routes_are_preserved(self):
        with patch.object(v78.v77.Handler, "do_POST") as inherited:
            handler = object.__new__(v78.Handler)
            paths = (
                "/api/v1/users", "/api/v1/auth/login",
                "/api/v1/auth/logout", "/api/v1/users/rename",
                "/api/v1/users/deactivate", "/api/v1/users/reactivate",
                v78.ISSUE_PATH + "-extra",
            )
            for path in paths:
                handler.path = path
                handler.do_POST()
            self.assertEqual(inherited.call_count, len(paths))

    def test_78_10_logs_do_not_contain_code_or_password(self):
        with patch.object(v78.Handler, "log_message") as logged:
            status, _, _ = self.invitation_request(
                False, path=v78.ACCEPT_PATH + "?secret=PRIVATE-CODE")
        self.assertEqual(status, 200)
        self.assertTrue(logged.called)
        rendered = " ".join(
            str(call.args[0]) % call.args[1:]
            for call in logged.call_args_list
        )
        for secret in (CODE, PASSWORD, "PRIVATE-CODE"):
            self.assertNotIn(secret, rendered)


def main():
    names = [name for name in unittest.defaultTestLoader.getTestCaseNames(
        V78InvitationHTTPTests) if name.startswith("test_78_")]
    if len(names) != 10:
        raise RuntimeError("Expected ten V7.8 HTTP contract tests")
    suite = unittest.TestSuite(V78InvitationHTTPTests(name) for name in names)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    success = (result.wasSuccessful() and result.testsRun == 10
               and not result.skipped and not result.expectedFailures)
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
