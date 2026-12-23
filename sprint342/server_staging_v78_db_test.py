"""V7.8: real HTTP/PostgreSQL integration tests."""
import argparse
import json
import os
import unittest
from http.client import HTTPConnection
from unittest.mock import patch
from sprint342.user_invitations_v78_db_test import (
    InvitationDatabaseTests, PASSWORD,
)

ISSUE = "/api/v1/users/invitations"
ACCEPT = "/api/v1/invitations/accept"


class V78HTTPDatabaseTests(InvitationDatabaseTests):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(
            os.environ, {"IFC_V78_INVITATIONS_TEST_ONLY": "1"}))
        from sprint342.server_staging_v78 import Handler
        self.env.httpd.RequestHandlerClass = Handler

    def request_api(self, path, payload=None, token=None, method="POST"):
        conn = HTTPConnection(
            "127.0.0.1", self.env.httpd.server_port, timeout=10)
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        body = None if payload is None else json.dumps(payload).encode()
        try:
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def invite_api(self):
        status, data = self.request_api(
            ISSUE, {"user_id": self.uid}, self.admin)
        self.assertEqual(status, 201)
        return data["invitation"]["invitation_token"]

    def accept_api(self, code, password=PASSWORD):
        return self.request_api(ACCEPT, {
            "invitation_token": code, "password": password,
        })

    def test_http_01_complete_invitation_and_first_login(self):
        code = self.invite_api()
        status, data = self.accept_api(code)
        self.assertEqual(status, 200)
        self.assertEqual(data["user"], {
            "id": self.uid, "active": False, "approval_required": True,
        })
        login = {"email": "einladung@ifc.example", "password": PASSWORD}
        self.assertEqual(
            self.request_api("/api/v1/auth/login", login)[0], 401)
        self.assertEqual(self.request_api(
            "/api/v1/users/reactivate",
            {"user_id": self.uid}, self.admin)[0], 200)
        status, session = self.request_api("/api/v1/auth/login", login)
        self.assertEqual(status, 200)
        self.assertEqual(self.request_api(
            "/api/v1/auth/me", token=session["token"], method="GET")[0], 200)
        self.assertEqual(self.auth.get_roles(self.uid), [])
        self.assertEqual(self.auth.get_permissions(self.uid), [])
        self.assertEqual(self.accept_api(code)[0], 400)

    def test_http_02_renewal_invalidates_old_code(self):
        old = self.invite_api()
        new = self.invite_api()
        self.assertEqual(self.accept_api(old)[0], 400)
        self.assertEqual(self.state(), (None, False, 0))
        self.assertEqual(self.accept_api(new)[0], 200)

    def test_http_03_expired_code_and_password_validation(self):
        code = self.invite_api()
        status, data = self.accept_api(code, "kurz")
        self.assertEqual((status, data["code"]), (400, "password_policy"))
        self.assertEqual(self.state(), (None, False, 0))
        with self.env.connect() as conn:
            conn.execute(
                "UPDATE ifc_user_invitations "
                "SET created_at=clock_timestamp()-INTERVAL '48 hours', "
                "expires_at=clock_timestamp()-INTERVAL '24 hours' "
                "WHERE user_id=%s", (self.uid,))
        status, data = self.accept_api(code)
        self.assertEqual(
            (status, data["code"]), (400, "invitation_unavailable"))
        self.assertEqual(self.state(), (None, False, 0))

    def test_http_04_permissions_and_test_mode(self):
        payload = {"user_id": self.uid}
        self.assertEqual(self.request_api(ISSUE, payload)[0], 401)
        installer = self.auth.login(
            "monteur-browser@ifc.example", self.env.password)["token"]
        self.assertEqual(
            self.request_api(ISSUE, payload, installer)[0], 403)
        self.assertEqual(self.request_api(
            ISSUE, {"user_id": self.env.ids["admin"]}, self.admin)[0], 409)
        with patch.dict(os.environ, {"IFC_V78_INVITATIONS_TEST_ONLY": "0"}):
            self.assertEqual(
                self.request_api(ISSUE, payload, self.admin)[0], 404)
            self.assertEqual(self.accept_api("A"*43)[0], 404)
        with self.env.connect() as conn:
            count = conn.execute(
                "SELECT count(*) FROM ifc_user_invitations").fetchone()[0]
        self.assertEqual(count, 0)

    def test_http_05_invalid_shapes_and_unknown_code(self):
        for path, payload in (
            (ISSUE, {"user_id": True}),
            (ISSUE, {"user_id": self.uid, "roles": ["admin"]}),
            (ACCEPT, {"invitation_token": "A"*43}),
            (ACCEPT, {"invitation_token": "A"*43,
                      "password": PASSWORD, "active": True}),
        ):
            self.assertEqual(
                self.request_api(path, payload, self.admin)[0], 400)
        self.assertEqual(self.accept_api("A"*43)[0], 400)
        self.assertEqual(self.state(), (None, False, 0))

    def test_http_06_audit_failure_has_no_partial_success(self):
        code = self.invite_api()
        with self.env.connect() as conn:
            conn.execute("""
                CREATE FUNCTION ifc_v78_http_reject_audit() RETURNS trigger
                LANGUAGE plpgsql AS $$
                BEGIN
                    IF NEW.action='user.invitation_accepted_v78' THEN
                        RAISE EXCEPTION 'intentional v78 HTTP audit failure';
                    END IF;
                    RETURN NEW;
                END;
                $$;
                CREATE TRIGGER ifc_v78_http_audit_failure BEFORE INSERT
                ON ifc_access_audit FOR EACH ROW
                EXECUTE FUNCTION ifc_v78_http_reject_audit();
            """)
        try:
            status, data = self.accept_api(code)
            self.assertEqual((status, data["code"]), (503, "unavailable"))
            self.assertNotIn("intentional", json.dumps(data))
            self.assertEqual(self.state(), (None, False, 0))
            with self.env.connect() as conn:
                consumed = conn.execute(
                    "SELECT consumed_at FROM ifc_user_invitations "
                    "WHERE user_id=%s", (self.uid,)
                ).fetchone()[0]
            self.assertIsNone(consumed)
        finally:
            with self.env.connect() as conn:
                conn.execute(
                    "DROP TRIGGER ifc_v78_http_audit_failure ON ifc_access_audit")
                conn.execute("DROP FUNCTION ifc_v78_http_reject_audit()")
        self.assertEqual(self.accept_api(code)[0], 200)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-ready", action="store_true")
    args = parser.parse_args()
    V78HTTPDatabaseTests.database_ready = args.database_ready
    names = [name for name in unittest.defaultTestLoader.getTestCaseNames(
        V78HTTPDatabaseTests) if name.startswith("test_http_")]
    if len(names) != 6:
        raise RuntimeError("Expected six V7.8 HTTP/PostgreSQL tests")
    suite = unittest.TestSuite(V78HTTPDatabaseTests(name) for name in names)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    success = (result.wasSuccessful() and result.testsRun == 6
               and not result.skipped and not result.expectedFailures)
    print("V7.8.2 HTTP/PostgreSQL:", "PASS (6/6)" if success else "FAIL")
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
