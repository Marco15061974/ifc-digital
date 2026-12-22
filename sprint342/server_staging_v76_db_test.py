"""V7.6 real HTTP/PostgreSQL tests in the disposable browser database.

Default: own disposable Docker database. --database-ready: CI fixture.
No mocks, no access to the existing ifc_test database on port 55432.
"""

import json
import unittest
from http.client import HTTPConnection
from urllib.parse import urlsplit


class V76RenameDatabaseTests(unittest.TestCase):

    def setUp(self):
        self.env.seed()
        self.addCleanup(self.env.clear)
        self.admin = self.login("admin")

    def request(self, path, token=None, data=None, method="POST"):
        origin = urlsplit(self.env.origin)
        conn = HTTPConnection(origin.hostname, origin.port, timeout=10)
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        body = json.dumps(data).encode() if data is not None else None
        try:
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def login(self, account):
        status, data = self.request("/api/v1/auth/login", data={
            "email": account + "-browser@ifc.example",
            "password": self.env.password,
        })
        self.assertEqual(status, 200)
        return data["token"]

    def rename(self, token, uid, name):
        return self.request("/api/v1/users/rename", token, {
            "user_id": uid, "display_name": name,
        })

    def name_and_audits(self, uid):
        with self.env.connect() as conn:
            name = conn.execute("SELECT display_name FROM ifc_users WHERE id=%s",
                                (uid,)).fetchone()[0]
            audits = conn.execute("SELECT count(*) FROM ifc_access_audit "
                                  "WHERE action='user.renamed_v66'").fetchone()[0]
        return name, audits

    def security_state(self, uid):
        with self.env.connect() as conn:
            user = conn.execute("SELECT email, password_hash, account_type, "
                                "active, session_version FROM ifc_users WHERE id=%s",
                                (uid,)).fetchone()
            roles = conn.execute("SELECT role_id FROM ifc_user_roles "
                                 "WHERE user_id=%s ORDER BY role_id", (uid,)).fetchall()
            permissions = conn.execute("SELECT permission_id, allowed "
                                       "FROM ifc_user_permissions WHERE user_id=%s "
                                       "ORDER BY permission_id", (uid,)).fetchall()
            projects = conn.execute("SELECT project_id, access_role, expires_at, "
                                    "revoked_at FROM ifc_project_access "
                                    "WHERE user_id=%s ORDER BY project_id",
                                    (uid,)).fetchall()
        return user, roles, permissions, projects

    def test_01_rename_and_audit_preserve_security_state(self):
        uid = self.env.ids["monteur"]
        before = self.security_state(uid)
        status, data = self.rename(self.admin, uid, "  Fiktiver Monteur Neu  ")
        self.assertEqual(status, 200)
        self.assertEqual(data, {"status": "ok", "user": {
            "id": uid, "email": "monteur-browser@ifc.example",
            "display_name": "Fiktiver Monteur Neu", "active": True,
        }})
        self.assertEqual(self.name_and_audits(uid), ("Fiktiver Monteur Neu", 1))
        self.assertEqual(self.security_state(uid), before)
        with self.env.connect() as conn:
            audit = conn.execute("SELECT actor_user_id, target_user_id "
                                 "FROM ifc_access_audit "
                                 "WHERE action='user.renamed_v66'").fetchall()
        self.assertEqual(audit, [(self.env.ids["admin"], uid)])

    def test_02_new_inactive_account_can_be_renamed(self):
        status, data = self.request("/api/v1/users", self.admin, {
            "email": "neu-v76@ifc.example", "display_name": "Fiktiv Alt",
        })
        self.assertEqual(status, 201)
        uid = data["user"]["id"]
        before = self.security_state(uid)
        status, data = self.rename(self.admin, uid, "Fiktiv Neu")
        self.assertEqual(status, 200)
        self.assertFalse(data["user"]["active"])
        self.assertEqual(self.security_state(uid), before)
        self.assertEqual(self.name_and_audits(uid), ("Fiktiv Neu", 1))
        status, data = self.request("/api/v1/users", self.admin, method="GET")
        self.assertEqual(status, 200)
        matches = [u for u in data["users"] if u["id"] == uid]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["display_name"], "Fiktiv Neu")

    def test_03_unauthorized_requests_do_not_change_user(self):
        uid = self.env.ids["monteur"]
        before = self.name_and_audits(uid)
        for token, expected in ((None, 401), ("not-a-session", 401),
                                (self.login("monteur"), 403)):
            with self.subTest(expected=expected):
                status, _ = self.rename(token, uid, "Verbotene Aenderung")
                self.assertEqual(status, expected)
                self.assertEqual(self.name_and_audits(uid), before)

    def test_04_invalid_inputs_and_external_accounts(self):
        uid = self.env.ids["monteur"]
        before = self.name_and_audits(uid)
        for invalid in (None, True, 0, -1, "2"):
            status, _ = self.rename(self.admin, invalid, "Fiktiv")
            self.assertEqual(status, 400)
        for invalid in (None, "", "   ", 42, "x" * 121):
            status, _ = self.rename(self.admin, uid, invalid)
            self.assertEqual(status, 400)
        for target in (999999, self.env.ids["extern"]):
            status, _ = self.rename(self.admin, target, "Fiktiv")
            self.assertEqual(status, 404)
        for extra in ({"active": False}, {"roles": ["admin"]},
                      {"password": "fictional"}, {"email": "other@ifc.example"}):
            status, _ = self.request("/api/v1/users/rename", self.admin, {
                "user_id": uid, "display_name": "Fiktiv", **extra,
            })
            self.assertEqual(status, 400)
        self.assertEqual(self.name_and_audits(uid), before)

    def test_05_logout_and_live_permission_withdrawal(self):
        uid = self.env.ids["monteur"]
        before = self.name_and_audits(uid)
        status, _ = self.request("/api/v1/auth/logout", self.admin)
        self.assertEqual(status, 200)
        status, _ = self.rename(self.admin, uid, "Fiktiv")
        self.assertEqual(status, 401)
        token = self.login("admin")
        with self.env.connect() as conn:
            conn.execute("INSERT INTO ifc_user_permissions "
                         "(user_id, permission_id, allowed) "
                         "SELECT %s, id, FALSE FROM ifc_permissions "
                         "WHERE code='users.manage'", (self.env.ids["admin"],))
        status, _ = self.rename(token, uid, "Fiktiv")
        self.assertEqual(status, 403)
        self.assertEqual(self.name_and_audits(uid), before)

    def test_06_audit_failure_rolls_back_name(self):
        uid = self.env.ids["monteur"]
        before = self.name_and_audits(uid)
        with self.env.connect() as conn:
            conn.execute("""
                CREATE FUNCTION ifc_v76_reject_rename_audit() RETURNS trigger
                LANGUAGE plpgsql AS $$
                BEGIN
                    IF NEW.action = 'user.renamed_v66' THEN
                        RAISE EXCEPTION 'intentional v76 audit failure';
                    END IF;
                    RETURN NEW;
                END;
                $$;
                CREATE TRIGGER ifc_v76_audit_failure BEFORE INSERT
                ON ifc_access_audit FOR EACH ROW
                EXECUTE FUNCTION ifc_v76_reject_rename_audit();
            """)
        try:
            status, data = self.rename(self.admin, uid, "Darf nicht bleiben")
            self.assertEqual(status, 503)
            self.assertEqual(data["message"], "User management unavailable")
            self.assertEqual(self.name_and_audits(uid), before)
        finally:
            with self.env.connect() as conn:
                conn.execute("DROP TRIGGER ifc_v76_audit_failure ON ifc_access_audit")
                conn.execute("DROP FUNCTION ifc_v76_reject_rename_audit()")


def run_suite(environment):
    if not getattr(environment, "owns_fixture", False):
        raise RuntimeError("Fresh disposable database fixture required")
    with environment.connect() as conn:
        identity = conn.execute("SELECT current_database(), current_user").fetchone()
        if identity != ("ifc_browser_test", "ifc_browser"):
            raise RuntimeError("Unexpected integration-test database")
    from sprint342 import server_staging_v76 as v76
    environment.httpd.RequestHandlerClass = v76.Handler
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(V76RenameDatabaseTests)
    if suite.countTestCases() != 6:
        raise RuntimeError("Expected exactly six V7.6 database tests")
    for test in suite:
        test.env = environment
    return unittest.TextTestRunner(verbosity=2).run(suite)


def main():
    import argparse
    import subprocess
    import time
    import psycopg
    from sprint342.browser_v75 import LocalEnvironment, docker_start

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-ready", action="store_true")
    args = parser.parse_args()
    env = LocalEnvironment()
    container_id = None
    code = 1
    try:
        if not args.database_ready:
            container_id = docker_start()
        deadline = time.monotonic() + 60
        while True:
            try:
                with env.connect():
                    break
            except psycopg.OperationalError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("Disposable database did not become ready")
                time.sleep(0.5)
        env.prepare()
        result = run_suite(env)
        if (result.wasSuccessful() and result.testsRun == 6
                and not result.skipped and not result.expectedFailures):
            code = 0
    except Exception as exc:
        print("V7.6 database verification failed:", type(exc).__name__, str(exc))
    finally:
        try:
            env.close()
        except Exception as exc:
            print("V7.6 fixture cleanup failed:", str(exc))
            code = 1
        if container_id:
            stopped = subprocess.run(["docker", "stop", "--time", "5", container_id],
                                     capture_output=True, text=True)
            if stopped.returncode:
                print("Could not stop own container:", container_id)
                code = 1
    print("V7.6 database tests:", "PASS (6/6), cleanup OK" if code == 0 else "FAIL")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
