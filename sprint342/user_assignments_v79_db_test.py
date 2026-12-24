"""V7.9 assignments: isolated PostgreSQL integration tests."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import unittest
import psycopg

from sprint342.user_invitations_v78_db_test import (
    InvitationDatabaseTests, PASSWORD,
)
from sprint342.user_management_reactivate_v68 import (
    UserManagementReactivateV68,
)
from sprint342.user_assignments_v79 import (
    UserAssignmentsV79, AssignmentInputError, AssignmentConflict,
    UserManagementForbidden,
)


class AssignmentDatabaseTests(InvitationDatabaseTests):
    def setUp(self):
        super().setUp()
        self.service.accept(self.issue(), PASSWORD)
        UserManagementReactivateV68(self.auth).reactivate_internal_user(
            self.admin, self.uid)
        self.assignments = UserAssignmentsV79(self.auth)
        self.initial_version = self.state()[2]
        self.user_token = self.auth.login(
            "einladung@ifc.example", PASSWORD)["token"]
        self.test_role_pairs = []
        self.addCleanup(self.clear_test_role_permissions)
        self.grant_test_permission("projects.read")
        self.grant_test_permission("reports.write")

    def grant_test_permission(self, code):
        with self.env.connect() as conn:
            row = conn.execute("""
                INSERT INTO ifc_role_permissions (role_id,permission_id)
                SELECT r.id,p.id FROM ifc_roles r
                CROSS JOIN ifc_permissions p
                WHERE r.code='installer' AND p.code=%s
                ON CONFLICT DO NOTHING
                RETURNING role_id,permission_id
            """, (code,)).fetchone()
        if row is not None:
            self.test_role_pairs.append(row)

    def clear_test_role_permissions(self):
        with self.env.connect() as conn:
            for pair in self.test_role_pairs:
                conn.execute("""
                    DELETE FROM ifc_role_permissions
                    WHERE role_id=%s AND permission_id=%s
                """, pair)

    def snapshot(self):
        with self.env.connect() as conn:
            version = conn.execute(
                "SELECT session_version FROM ifc_users WHERE id=%s",
                (self.uid,)).fetchone()[0]
            roles = conn.execute("""
                SELECT r.code FROM ifc_user_roles ur
                JOIN ifc_roles r ON r.id=ur.role_id
                WHERE ur.user_id=%s ORDER BY r.code
            """, (self.uid,)).fetchall()
            projects = conn.execute("""
                SELECT project_id,access_role,expires_at,revoked_at
                FROM ifc_project_access WHERE user_id=%s
                ORDER BY project_id,id
            """, (self.uid,)).fetchall()
            audits = conn.execute("""
                SELECT count(*) FROM ifc_access_audit
                WHERE target_user_id=%s AND action IN (
                    'user.role_changed_v79','user.project_changed_v79')
            """, (self.uid,)).fetchone()[0]
        return version, roles, projects, audits

    def test_79_01_role_change_revokes_old_session(self):
        result = self.assignments.set_role(
            self.admin, self.uid, "installer")
        self.assertEqual(result["roles"], ["installer"])
        self.assertTrue(result["changed"])
        self.assertTrue(result["login_required"])
        self.assertEqual(
            result["session_version"], self.initial_version + 1)
        self.assertIsNone(self.auth.authenticate(self.user_token))
        version, roles, projects, audits = self.snapshot()
        self.assertEqual(roles, [("installer",)])
        self.assertEqual(projects, [])
        self.assertEqual(audits, 1)
        self.assertEqual(version, self.initial_version + 1)

    def test_79_02_role_and_project_are_both_required(self):
        self.assignments.set_project(
            self.admin, self.uid, "PRJ-DEMO-001", "viewer")
        self.assertFalse(self.assignments.projects.can_access(
            self.uid, "PRJ-DEMO-001", "projects.read"))

        self.assignments.set_role(self.admin, self.uid, "installer")
        self.assertTrue(self.assignments.projects.can_access(
            self.uid, "PRJ-DEMO-001", "projects.read"))
        self.assertFalse(self.assignments.projects.can_access(
            self.uid, "PRJ-DEMO-001", "reports.write"))
        self.assertFalse(self.assignments.projects.can_access(
            self.uid, "PRJ-DEMO-002", "projects.read"))

        self.assignments.set_project(
            self.admin, self.uid, "PRJ-DEMO-001", "editor")
        self.assertTrue(self.assignments.projects.can_access(
            self.uid, "PRJ-DEMO-001", "reports.write"))
        self.assertFalse(self.auth.has_permission(self.uid, "roles.manage"))
        self.assertFalse(self.auth.has_permission(self.uid, "assignments.manage"))

    def test_79_03_revocation_and_role_removal(self):
        self.assignments.set_role(self.admin, self.uid, "installer")
        self.assignments.set_project(
            self.admin, self.uid, "PRJ-DEMO-001", "editor")
        session = self.auth.login(
            "einladung@ifc.example", PASSWORD)["token"]

        self.assignments.set_project(
            self.admin, self.uid, "PRJ-DEMO-001", None)
        self.assertFalse(self.assignments.projects.can_access(
            self.uid, "PRJ-DEMO-001", "projects.read"))
        self.assertIsNone(self.auth.authenticate(session))

        self.assignments.set_project(
            self.admin, self.uid, "PRJ-DEMO-001", "viewer")
        self.assertTrue(self.assignments.projects.can_access(
            self.uid, "PRJ-DEMO-001", "projects.read"))
        result = self.assignments.set_role(self.admin, self.uid, None)
        self.assertEqual(result["roles"], [])
        self.assertFalse(self.assignments.projects.can_access(
            self.uid, "PRJ-DEMO-001", "projects.read"))
        with self.env.connect() as conn:
            total, revoked = conn.execute("""
                SELECT count(*),
                    count(*) FILTER (WHERE revoked_at IS NOT NULL)
                FROM ifc_project_access
                WHERE user_id=%s AND project_id='PRJ-DEMO-001'
            """, (self.uid,)).fetchone()
        self.assertEqual((total, revoked), (2, 1))

    def test_79_04_unauthorized_changes_are_rejected(self):
        before = self.snapshot()
        installer = self.auth.login(
            "monteur-browser@ifc.example", self.env.password)["token"]
        for token in (None, "invalid-session", self.user_token, installer):
            with self.assertRaises(UserManagementForbidden):
                self.assignments.set_role(token, self.uid, "installer")
            with self.assertRaises(UserManagementForbidden):
                self.assignments.set_project(
                    token, self.uid, "PRJ-DEMO-001", "viewer")
        with self.assertRaises(UserManagementForbidden):
            self.assignments.set_project(
                self.admin, self.uid, "PRJ-DEMO-002", "viewer")
        with self.assertRaises(AssignmentInputError):
            self.assignments.set_project(
                self.admin, self.uid, "UNKNOWN-PROJECT", "viewer")
        self.assertEqual(self.snapshot(), before)

    def test_79_05_invalid_inputs_and_protected_accounts(self):
        before = self.snapshot()
        for uid in (None, True, 0, -1, "42"):
            with self.assertRaises(AssignmentInputError):
                self.assignments.set_role(self.admin, uid, "installer")
        for role in ("admin", "client_manager", "", True, {}):
            with self.assertRaises(AssignmentInputError):
                self.assignments.set_role(self.admin, self.uid, role)
        for role in ("manager", "", True, {}):
            with self.assertRaises(AssignmentInputError):
                self.assignments.set_project(
                    self.admin, self.uid, "PRJ-DEMO-001", role)
        with self.assertRaises(UserManagementForbidden):
            self.assignments.set_role(
                self.admin, self.env.ids["admin"], "installer")
        for uid in (999999, self.env.ids["extern"], self.env.ids["inaktiv"]):
            with self.assertRaises(AssignmentConflict):
                self.assignments.set_role(self.admin, uid, "installer")
        self.assertEqual(self.snapshot(), before)

        with self.env.connect() as conn:
            conn.execute("""
                INSERT INTO ifc_user_roles (user_id,role_id)
                SELECT %s,id FROM ifc_roles WHERE code='admin'
            """, (self.uid,))
        protected = self.snapshot()
        with self.assertRaises(UserManagementForbidden):
            self.assignments.set_role(self.admin, self.uid, "installer")
        with self.assertRaises(UserManagementForbidden):
            self.assignments.set_project(
                self.admin, self.uid, "PRJ-DEMO-001", "viewer")
        self.assertEqual(self.snapshot(), protected)

    def test_79_06_expiration_and_renewal(self):
        self.assignments.set_role(self.admin, self.uid, "installer")
        future = datetime.now(timezone.utc) + timedelta(days=1)
        self.assignments.set_project(
            self.admin, self.uid, "PRJ-DEMO-001", "viewer", future)
        self.assertTrue(self.assignments.projects.can_access(
            self.uid, "PRJ-DEMO-001", "projects.read"))

        with self.env.connect() as conn:
            conn.execute("""
                UPDATE ifc_project_access
                SET granted_at=clock_timestamp()-INTERVAL '2 hours',
                    expires_at=clock_timestamp()-INTERVAL '1 hour'
                WHERE user_id=%s AND project_id='PRJ-DEMO-001'
                  AND revoked_at IS NULL
            """, (self.uid,))
        self.assertFalse(self.assignments.projects.can_access(
            self.uid, "PRJ-DEMO-001", "projects.read"))
        overview = self.assignments.describe(self.admin, self.uid)
        self.assertTrue(overview["projects"][0]["expired"])

        self.assignments.set_project(
            self.admin, self.uid, "PRJ-DEMO-001", "viewer", future)
        self.assertTrue(self.assignments.projects.can_access(
            self.uid, "PRJ-DEMO-001", "projects.read"))
        with self.env.connect() as conn:
            count = conn.execute("""
                SELECT count(*) FROM ifc_project_access
                WHERE user_id=%s AND project_id='PRJ-DEMO-001'
                  AND revoked_at IS NULL
            """, (self.uid,)).fetchone()[0]
        self.assertEqual(count, 1)

        for invalid in (
            datetime.now(), datetime.now(timezone.utc)-timedelta(days=1),
            "morgen", True,
        ):
            with self.assertRaises(AssignmentInputError):
                self.assignments.set_project(
                    self.admin, self.uid, "PRJ-DEMO-001", "viewer", invalid)

    def test_79_07_identical_operations_do_not_change_state(self):
        self.assignments.set_role(self.admin, self.uid, "installer")
        before = self.snapshot()
        result = self.assignments.set_role(self.admin, self.uid, "installer")
        self.assertFalse(result["changed"])
        self.assertEqual(self.snapshot(), before)

        future = datetime.now(timezone.utc) + timedelta(days=2)
        self.assignments.set_project(
            self.admin, self.uid, "PRJ-DEMO-001", "viewer", future)
        before = self.snapshot()
        result = self.assignments.set_project(
            self.admin, self.uid, "PRJ-DEMO-001", "viewer", future)
        self.assertFalse(result["changed"])
        self.assertEqual(self.snapshot(), before)

        self.assignments.set_project(
            self.admin, self.uid, "PRJ-DEMO-001", None)
        before = self.snapshot()
        result = self.assignments.set_project(
            self.admin, self.uid, "PRJ-DEMO-001", None)
        self.assertFalse(result["changed"])
        self.assertEqual(self.snapshot(), before)

    def test_79_08_failures_roll_back_every_change(self):
        self.assignments.set_role(self.admin, self.uid, "office")
        self.assignments.set_project(
            self.admin, self.uid, "PRJ-DEMO-001", "viewer")
        before = self.snapshot()

        with self.env.connect() as conn:
            conn.execute("""
                CREATE FUNCTION ifc_v79_reject_audit() RETURNS trigger
                LANGUAGE plpgsql AS $$
                BEGIN
                    IF NEW.action IN (
                        'user.role_changed_v79','user.project_changed_v79'
                    ) THEN
                        RAISE EXCEPTION 'intentional v79 audit failure';
                    END IF;
                    RETURN NEW;
                END;
                $$;
                CREATE TRIGGER ifc_v79_audit_failure BEFORE INSERT
                ON ifc_access_audit FOR EACH ROW
                EXECUTE FUNCTION ifc_v79_reject_audit();
            """)
        try:
            with self.assertRaises(psycopg.Error):
                self.assignments.set_role(
                    self.admin, self.uid, "installer")
            self.assertEqual(self.snapshot(), before)
            with self.assertRaises(psycopg.Error):
                self.assignments.set_project(
                    self.admin, self.uid, "PRJ-DEMO-001", "editor")
            self.assertEqual(self.snapshot(), before)
        finally:
            with self.env.connect() as conn:
                conn.execute(
                    "DROP TRIGGER ifc_v79_audit_failure ON ifc_access_audit")
                conn.execute("DROP FUNCTION ifc_v79_reject_audit()")

        result = self.assignments.set_role(
            self.admin, self.uid, "installer")
        self.assertTrue(result["changed"])

        with self.env.connect() as conn:
            conn.execute(
                "UPDATE ifc_users SET session_version=9223372036854775807 "
                "WHERE id=%s", (self.uid,))
        maximum = self.snapshot()
        with self.assertRaises(AssignmentConflict):
            self.assignments.set_role(self.admin, self.uid, None)
        self.assertEqual(self.snapshot(), maximum)
        with self.assertRaises(AssignmentConflict):
            self.assignments.set_project(
                self.admin, self.uid, "PRJ-DEMO-001", "editor")
        self.assertEqual(self.snapshot(), maximum)

    def test_79_09_permission_withdrawal_blocks_changes(self):
        before = self.snapshot()
        with self.env.connect() as conn:
            conn.execute("""
                INSERT INTO ifc_user_permissions
                    (user_id, permission_id, allowed)
                SELECT %s, id, FALSE FROM ifc_permissions
                WHERE code='roles.manage'
                ON CONFLICT (user_id, permission_id)
                DO UPDATE SET allowed=FALSE
            """, (self.admin_user_id(),))

        with self.assertRaises(UserManagementForbidden):
            self.assignments.set_role(
                self.admin, self.uid, "installer"
            )
        self.assertEqual(self.snapshot(), before)

        self.assignments.set_project(
            self.admin, self.uid, "PRJ-DEMO-001", "viewer"
        )
        before = self.snapshot()

        with self.env.connect() as conn:
            conn.execute("""
                INSERT INTO ifc_user_permissions
                    (user_id, permission_id, allowed)
                SELECT %s, id, FALSE FROM ifc_permissions
                WHERE code='assignments.manage'
                ON CONFLICT (user_id, permission_id)
                DO UPDATE SET allowed=FALSE
            """, (self.admin_user_id(),))

        with self.assertRaises(UserManagementForbidden):
            self.assignments.set_project(
                self.admin, self.uid, "PRJ-DEMO-001", "editor"
            )
        with self.assertRaises(UserManagementForbidden):
            self.assignments.get_options(self.admin)
        with self.assertRaises(UserManagementForbidden):
            self.assignments.describe(self.admin, self.uid)
        self.assertEqual(self.snapshot(), before)

    def admin_user_id(self):
        actor = self.auth.authenticate(self.admin)
        self.assertIsNotNone(actor)
        return actor["id"]

    def test_79_10_overview_respects_project_scope(self):
        options = self.assignments.get_options(self.admin)
        codes = {role["code"] for role in options["roles"]}
        self.assertIn("installer", codes)
        self.assertTrue(codes <= {"installer", "surveyor", "office"})
        self.assertEqual(
            {project["id"] for project in options["projects"]},
            {"PRJ-DEMO-001"},
        )
        self.assertEqual(
            set(options["project_roles"]),
            {"viewer", "editor", "approver"},
        )
        installer = next(
            role for role in options["roles"]
            if role["code"] == "installer"
        )
        self.assertIn("projects.read", installer["permissions"])
        self.assertIn("reports.write", installer["permissions"])

        self.assignments.set_role(
            self.admin, self.uid, "installer"
        )
        self.assignments.set_project(
            self.admin, self.uid, "PRJ-DEMO-001", "viewer"
        )
        with self.env.connect() as conn:
            conn.execute("""
                INSERT INTO ifc_project_access
                    (user_id, project_id, access_role)
                VALUES (%s, 'PRJ-DEMO-002', 'viewer')
            """, (self.uid,))

        result = self.assignments.describe(self.admin, self.uid)
        self.assertEqual(result["user_id"], self.uid)
        self.assertEqual(result["roles"], ["installer"])
        self.assertEqual(
            [project["project_id"] for project in result["projects"]],
            ["PRJ-DEMO-001"],
        )
        self.assertNotIn("password_hash", result)
        self.assertNotIn("token", result)

        token = self.auth.login(
            "einladung@ifc.example", PASSWORD
        )["token"]
        with self.assertRaises(UserManagementForbidden):
            self.assignments.get_options(token)
        with self.assertRaises(UserManagementForbidden):
            self.assignments.describe(token, self.uid)

    def test_79_11_concurrent_assignments_change_once(self):
        def assign():
            return self.assignments.set_project(
                self.admin, self.uid, "PRJ-DEMO-001", "viewer"
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(assign) for _ in range(2)]
            results = [future.result(timeout=30) for future in futures]

        self.assertEqual(
            sorted(result["changed"] for result in results),
            [False, True],
        )
        version, roles, projects, audits = self.snapshot()
        self.assertEqual(version, self.initial_version + 1)
        self.assertEqual(roles, [])
        self.assertEqual(len(projects), 1)
        self.assertEqual(audits, 1)

    def test_79_12_privileged_role_configuration_is_protected(self):
        self.grant_test_permission("users.manage")
        before = self.snapshot()

        options = self.assignments.get_options(self.admin)
        self.assertNotIn(
            "installer",
            {role["code"] for role in options["roles"]},
        )
        with self.assertRaises(UserManagementForbidden):
            self.assignments.set_role(
                self.admin, self.uid, "installer"
            )
        self.assertEqual(self.snapshot(), before)

        with self.env.connect() as conn:
            conn.execute("""
                INSERT INTO ifc_user_roles (user_id, role_id)
                SELECT %s, id FROM ifc_roles
                WHERE code='installer'
            """, (self.uid,))

        protected = self.snapshot()
        with self.assertRaises(UserManagementForbidden):
            self.assignments.set_role(
                self.admin, self.uid, None
            )
        with self.assertRaises(UserManagementForbidden):
            self.assignments.set_project(
                self.admin, self.uid, "PRJ-DEMO-001", "viewer"
            )
        self.assertEqual(self.snapshot(), protected)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-ready", action="store_true")
    args = parser.parse_args()
    AssignmentDatabaseTests.database_ready = args.database_ready

    names = [
        name for name in unittest.defaultTestLoader.getTestCaseNames(
            AssignmentDatabaseTests
        )
        if name.startswith("test_79_")
    ]
    if len(names) != 12:
        raise SystemExit(
            f"Abbruch: 12 Tests erwartet, {len(names)} gefunden."
        )

    suite = unittest.TestSuite(
        AssignmentDatabaseTests(name) for name in names
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    passed = (
        result.wasSuccessful()
        and result.testsRun == 12
        and not result.skipped
        and not result.expectedFailures
    )
    print(
        "V7.9.1 assignments PostgreSQL: "
        + ("PASS (12/12)" if passed else "FAIL")
    )
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
