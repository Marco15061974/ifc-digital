"""Installer profile checks in a disposable PostgreSQL fixture."""
import argparse
import unittest

from sprint342.user_assignments_v79_db_test import AssignmentDatabaseTests
from sprint342.installer_profile_v795 import (
    INSTALLER_PERMISSIONS, configure_installer_profile,
)


class InstallerProfileDatabaseTests(AssignmentDatabaseTests):
    def setUp(self):
        super().setUp()
        with self.env.connect() as conn:
            before = set(conn.execute(
                "SELECT rp.role_id,rp.permission_id "
                "FROM ifc_role_permissions rp "
                "JOIN ifc_roles r ON r.id=rp.role_id "
                "WHERE r.code='installer'"
            ).fetchall())
        try:
            configure_installer_profile(self.env)
        finally:
            with self.env.connect() as conn:
                after = set(conn.execute(
                    "SELECT rp.role_id,rp.permission_id "
                    "FROM ifc_role_permissions rp "
                    "JOIN ifc_roles r ON r.id=rp.role_id "
                    "WHERE r.code='installer'"
                ).fetchall())
            self.test_role_pairs.extend(sorted(after - before))

    def test_profile_01_exact_permissions_and_repeat_setup(self):
        configure_installer_profile(self.env)
        self.assignments.set_role(self.admin, self.uid, "installer")
        self.assertEqual(
            set(self.auth.get_permissions(self.uid)),
            INSTALLER_PERMISSIONS,
        )
        for permission in (
            "users.manage", "roles.manage", "assignments.manage",
            "finance.read", "reports.approve", "documents.review",
        ):
            self.assertFalse(
                self.auth.has_permission(self.uid, permission)
            )

    def test_profile_02_viewer_cannot_edit_measurements(self):
        self.assignments.set_role(self.admin, self.uid, "installer")
        self.assignments.set_project(
            self.admin, self.uid, "PRJ-DEMO-001", "viewer"
        )
        for permission in (
            "projects.read", "measurements.read", "reports.read",
            "photos.read", "documents.read",
        ):
            self.assertTrue(self.assignments.projects.can_access(
                self.uid, "PRJ-DEMO-001", permission
            ), permission)
        for permission in (
            "measurements.write", "reports.write", "documents.upload",
        ):
            self.assertFalse(self.assignments.projects.can_access(
                self.uid, "PRJ-DEMO-001", permission
            ), permission)

        self.assignments.set_project(
            self.admin, self.uid, "PRJ-DEMO-001", "editor"
        )
        for permission in INSTALLER_PERMISSIONS:
            self.assertTrue(self.assignments.projects.can_access(
                self.uid, "PRJ-DEMO-001", permission
            ), permission)
            self.assertFalse(self.assignments.projects.can_access(
                self.uid, "PRJ-DEMO-002", permission
            ), permission)

    def test_profile_03_role_and_project_revocation_block_writes(self):
        self.assignments.set_role(self.admin, self.uid, "installer")
        self.assignments.set_project(
            self.admin, self.uid, "PRJ-DEMO-001", "editor"
        )
        self.assertTrue(self.assignments.projects.can_access(
            self.uid, "PRJ-DEMO-001", "measurements.write"
        ))
        self.assignments.set_role(self.admin, self.uid, None)
        self.assertFalse(self.assignments.projects.can_access(
            self.uid, "PRJ-DEMO-001", "measurements.write"
        ))
        self.assignments.set_role(self.admin, self.uid, "installer")
        self.assertTrue(self.assignments.projects.can_access(
            self.uid, "PRJ-DEMO-001", "measurements.write"
        ))
        self.assignments.set_project(
            self.admin, self.uid, "PRJ-DEMO-001", None
        )
        for permission in INSTALLER_PERMISSIONS:
            self.assertFalse(self.assignments.projects.can_access(
                self.uid, "PRJ-DEMO-001", permission
            ), permission)

    def test_profile_04_requires_owned_disposable_fixture(self):
        from unittest.mock import Mock
        environment = Mock()
        environment.owns_fixture = False
        with self.assertRaises(RuntimeError):
            configure_installer_profile(environment)
        environment.connect.assert_not_called()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-ready", action="store_true")
    args = parser.parse_args()
    InstallerProfileDatabaseTests.database_ready = args.database_ready
    names = [
        name for name in unittest.defaultTestLoader.getTestCaseNames(
            InstallerProfileDatabaseTests
        )
        if name.startswith("test_profile_")
    ]
    if len(names) != 4:
        raise RuntimeError("Expected four installer profile tests")
    suite = unittest.TestSuite(
        InstallerProfileDatabaseTests(name) for name in names
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    success = (
        result.wasSuccessful() and result.testsRun == 4
        and not result.skipped and not result.expectedFailures
    )
    print("V7.9.5 installer profile: " +
          ("PASS (4/4)" if success else "FAIL"))
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
