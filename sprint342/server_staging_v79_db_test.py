"""V7.9 real HTTP and PostgreSQL integration tests."""
import argparse
import json
import os
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from sprint342.user_assignments_v79_db_test import AssignmentDatabaseTests


class AssignmentHTTPDatabaseTests(AssignmentDatabaseTests):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(
            os.environ, {"IFC_V79_ASSIGNMENTS_TEST_ONLY": "1"}
        ))
        from sprint342 import server_staging_v79 as v79
        self.api = v79
        self.httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0), v79.Handler
        )
        self.thread = threading.Thread(
            target=self.httpd.serve_forever, daemon=True
        )
        self.thread.start()
        self.addCleanup(self.close_http)

    def close_http(self):
        self.httpd.shutdown()
        self.thread.join(timeout=5)
        self.httpd.server_close()

    def request_api(self, path, payload, token=None):
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        conn = HTTPConnection(
            "127.0.0.1", self.httpd.server_port, timeout=10
        )
        try:
            conn.request(
                "POST", path,
                body=json.dumps(payload).encode(),
                headers=headers,
            )
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def assign_role(self, role="installer"):
        return self.request_api(
            self.api.ROLE_PATH,
            {"user_id": self.uid, "role_code": role},
            self.admin,
        )

    def assign_project(self, role="viewer", project="PRJ-DEMO-001"):
        return self.request_api(
            self.api.PROJECT_PATH,
            {
                "user_id": self.uid,
                "project_id": project,
                "access_role": role,
                "expires_at": None,
            },
            self.admin,
        )

    def test_http_79_01_role_change_is_persisted(self):
        status, data = self.assign_role()
        self.assertEqual(status, 200)
        result = data["assignment"]
        self.assertTrue(result["changed"])
        self.assertTrue(result["login_required"])
        self.assertEqual(result["roles"], ["installer"])
        self.assertIsNone(self.auth.authenticate(self.user_token))

        version, roles, projects, audits = self.snapshot()
        self.assertEqual(version, self.initial_version + 1)
        self.assertEqual(roles, [("installer",)])
        self.assertEqual(projects, [])
        self.assertEqual(audits, 1)

        before = self.snapshot()
        status, data = self.assign_role()
        self.assertEqual(status, 200)
        self.assertFalse(data["assignment"]["changed"])
        self.assertEqual(self.snapshot(), before)

    def test_http_79_02_project_access_and_revocation(self):
        self.assertEqual(self.assign_role()[0], 200)
        self.assertFalse(self.assignments.projects.can_access(
            self.uid, "PRJ-DEMO-001", "projects.read"
        ))

        status, data = self.assign_project("editor")
        self.assertEqual(status, 200)
        self.assertTrue(data["assignment"]["changed"])
        self.assertTrue(self.assignments.projects.can_access(
            self.uid, "PRJ-DEMO-001", "reports.write"
        ))
        self.assertFalse(self.assignments.projects.can_access(
            self.uid, "PRJ-DEMO-002", "projects.read"
        ))

        before = self.snapshot()
        status, data = self.assign_project(project="PRJ-DEMO-002")
        self.assertEqual(status, 403)
        self.assertEqual(self.snapshot(), before)

        status, data = self.assign_project(None)
        self.assertEqual(status, 200)
        self.assertTrue(data["assignment"]["changed"])
        self.assertFalse(self.assignments.projects.can_access(
            self.uid, "PRJ-DEMO-001", "projects.read"
        ))
        self.assertEqual(self.snapshot()[3], 3)

    def test_http_79_03_unauthorized_requests_change_nothing(self):
        before = self.snapshot()
        payload = {"user_id": self.uid, "role_code": "installer"}

        for token, expected in (
            (None, 401),
            ("invalid-session", 401),
            (self.user_token, 403),
        ):
            status, data = self.request_api(
                self.api.ROLE_PATH, payload, token
            )
            self.assertEqual(status, expected)
            self.assertEqual(self.snapshot(), before)

        for role, expected in (("admin", 400), ("client_manager", 400)):
            status, data = self.assign_role(role)
            self.assertEqual(status, expected)
            self.assertEqual(self.snapshot(), before)

        status, data = self.request_api(
            self.api.ROLE_PATH,
            {
                "user_id": self.admin_user_id(),
                "role_code": "installer",
            },
            self.admin,
        )
        self.assertEqual(status, 403)
        self.assertEqual(self.snapshot(), before)

    def test_http_79_04_permission_withdrawal_is_immediate(self):
        with self.env.connect() as conn:
            conn.execute("""
                INSERT INTO ifc_user_permissions
                    (user_id, permission_id, allowed)
                SELECT %s, id, FALSE FROM ifc_permissions
                WHERE code IN ('roles.manage', 'assignments.manage')
                ON CONFLICT (user_id, permission_id)
                DO UPDATE SET allowed=FALSE
            """, (self.admin_user_id(),))

        before = self.snapshot()
        self.assertEqual(self.assign_role()[0], 403)
        self.assertEqual(self.assign_project()[0], 403)
        for path, payload in (
            (self.api.OPTIONS_PATH, {}),
            (self.api.DETAIL_PATH, {"user_id": self.uid}),
        ):
            status, data = self.request_api(
                path, payload, self.admin
            )
            self.assertEqual(status, 403)
        self.assertEqual(self.snapshot(), before)

    def test_http_79_05_overview_matches_database(self):
        self.assertEqual(self.assign_role()[0], 200)
        self.assertEqual(self.assign_project()[0], 200)

        status, data = self.request_api(
            self.api.OPTIONS_PATH, {}, self.admin
        )
        self.assertEqual(status, 200)
        options = data["assignment"]
        self.assertIn(
            "installer",
            {role["code"] for role in options["roles"]},
        )
        self.assertEqual(
            {project["id"] for project in options["projects"]},
            {"PRJ-DEMO-001"},
        )

        status, data = self.request_api(
            self.api.DETAIL_PATH,
            {"user_id": self.uid},
            self.admin,
        )
        self.assertEqual(status, 200)
        detail = data["assignment"]
        self.assertEqual(detail["user_id"], self.uid)
        self.assertEqual(detail["roles"], ["installer"])
        self.assertIn("projects.read", detail["permissions"])
        self.assertEqual(len(detail["projects"]), 1)
        project = detail["projects"][0]
        self.assertEqual(project["project_id"], "PRJ-DEMO-001")
        self.assertEqual(project["access_role"], "viewer")
        self.assertFalse(project["expired"])
        self.assertNotIn("password_hash", detail)
        self.assertNotIn("token", detail)
        self.assertEqual(
            detail["session_version"], self.snapshot()[0]
        )

    def test_http_79_06_audit_failure_rolls_back(self):
        before = self.snapshot()
        with self.env.connect() as conn:
            conn.execute("""
                CREATE FUNCTION ifc_v79_http_reject_audit()
                RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN
                    IF NEW.action IN (
                        'user.role_changed_v79',
                        'user.project_changed_v79'
                    ) THEN
                        RAISE EXCEPTION 'intentional HTTP audit failure';
                    END IF;
                    RETURN NEW;
                END;
                $$;
                CREATE TRIGGER ifc_v79_http_audit_failure
                BEFORE INSERT ON ifc_access_audit
                FOR EACH ROW
                EXECUTE FUNCTION ifc_v79_http_reject_audit();
            """)
        try:
            for status, data in (
                self.assign_role(),
                self.assign_project(),
            ):
                self.assertEqual(status, 503)
                self.assertEqual(data["code"], "unavailable")
                self.assertNotIn("intentional", json.dumps(data))
                self.assertEqual(self.snapshot(), before)
        finally:
            with self.env.connect() as conn:
                conn.execute(
                    "DROP TRIGGER ifc_v79_http_audit_failure "
                    "ON ifc_access_audit"
                )
                conn.execute(
                    "DROP FUNCTION ifc_v79_http_reject_audit()"
                )

        self.assertEqual(self.assign_role()[0], 200)
        self.assertEqual(self.assign_project()[0], 200)
        self.assertEqual(self.snapshot()[3], 2)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-ready", action="store_true")
    args = parser.parse_args()
    AssignmentHTTPDatabaseTests.database_ready = args.database_ready
    names = [
        name for name in unittest.defaultTestLoader.getTestCaseNames(
            AssignmentHTTPDatabaseTests
        )
        if name.startswith("test_http_79_")
    ]
    if len(names) != 6:
        raise RuntimeError("Expected six V7.9 integration tests")
    suite = unittest.TestSuite(
        AssignmentHTTPDatabaseTests(name) for name in names
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    success = (
        result.wasSuccessful() and result.testsRun == 6
        and not result.skipped and not result.expectedFailures
    )
    print(
        "V7.9.3 HTTP PostgreSQL: "
        + ("PASS (6/6)" if success else "FAIL")
    )
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
