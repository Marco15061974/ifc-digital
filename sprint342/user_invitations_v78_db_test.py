"""V7.8 invitations: isolated PostgreSQL integration tests."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import subprocess
import time
import unittest

import psycopg

from auth import verify_password
from auth_service import AuthenticationError
from sprint342.browser_v75 import LocalEnvironment, ROOT, docker_start
from sprint342.user_invitations_v78 import (
    UserInvitationsV78, InvitationUnavailable, InvitationPasswordError,
)
from sprint342.user_management_service import UserManagementForbidden
from sprint342.user_management_write_v65 import UserManagementWriteV65
from sprint342.user_management_reactivate_v68 import UserManagementReactivateV68


PASSWORD = "Fiktives-V78-Passwort!"


class InvitationDatabaseTests(unittest.TestCase):
    database_ready = False

    @classmethod
    def stop_container(cls, container_id):
        subprocess.run(
            ["docker", "stop", "--time", "5", container_id],
            check=True, capture_output=True, text=True,
        )

    @classmethod
    def setUpClass(cls):
        if not cls.database_ready:
            container_id = docker_start()
            cls.addClassCleanup(cls.stop_container, container_id)
        cls.env = LocalEnvironment()
        cls.addClassCleanup(cls.env.close)
        deadline = time.monotonic() + 60
        while True:
            try:
                with cls.env.connect():
                    break
            except psycopg.OperationalError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("Test database not ready")
                time.sleep(0.5)
        cls.env.prepare()
        with cls.env.connect() as conn:
            conn.execute(
                (ROOT / "database/migrations/"
                 "006_user_invitations_v78.sql").read_text()
            )

    def setUp(self):
        self.env.seed()
        self.addCleanup(self.env.clear)
        from sprint342.server_staging_v69 import authentication_service
        self.auth = authentication_service()
        self.admin = self.auth.login(
            "admin-browser@ifc.example", self.env.password)["token"]
        self.service = UserInvitationsV78(self.auth)
        self.writer = UserManagementWriteV65(self.auth)
        self.uid = self.writer.create_inactive_user(
            self.admin, "einladung@ifc.example", "Fiktives Einladungskonto"
        )["id"]

    def state(self):
        with self.env.connect() as conn:
            return conn.execute(
                "SELECT password_hash,active,session_version "
                "FROM ifc_users WHERE id=%s", (self.uid,)
            ).fetchone()

    def issue(self):
        return self.service.issue(self.admin, self.uid)["invitation_token"]

    def test_01_issue_stores_digest_and_expiry(self):
        invitation = self.service.issue(self.admin, self.uid)
        raw = invitation["invitation_token"]
        self.assertEqual(len(raw), 43)
        with self.env.connect() as conn:
            digest, duration = conn.execute(
                "SELECT token_digest, "
                "extract(epoch FROM expires_at-created_at) "
                "FROM ifc_user_invitations WHERE user_id=%s",
                (self.uid,)
            ).fetchone()
        self.assertEqual(digest, hashlib.sha256(raw.encode("ascii")).hexdigest())
        self.assertNotEqual(digest, raw)
        self.assertAlmostEqual(float(duration), 86400, delta=2)
        self.assertEqual(self.state(), (None, False, 0))

    def test_02_accept_then_explicit_activation_and_login(self):
        raw = self.issue()
        result = self.service.accept(raw, PASSWORD)
        self.assertEqual(result, {
            "user_id": self.uid, "active": False, "approval_required": True,
        })
        stored, active, version = self.state()
        self.assertTrue(verify_password(PASSWORD, stored))
        self.assertFalse(active)
        self.assertEqual(version, 1)
        with self.assertRaises(InvitationUnavailable):
            self.service.accept(raw, PASSWORD)
        with self.assertRaises(AuthenticationError):
            self.auth.login("einladung@ifc.example", PASSWORD)
        UserManagementReactivateV68(self.auth).reactivate_internal_user(
            self.admin, self.uid)
        session = self.auth.login("einladung@ifc.example", PASSWORD)
        self.assertEqual(self.auth.authenticate(session["token"])["id"], self.uid)
        self.assertEqual(self.auth.get_roles(self.uid), [])
        self.assertEqual(self.auth.get_permissions(self.uid), [])
        self.assertFalse(self.auth.can_access_project(
            self.uid, "PRJ-DEMO-001", "projects.read"))
        with self.env.connect() as conn:
            count = conn.execute(
                "SELECT count(*) FROM ifc_access_audit "
                "WHERE target_user_id=%s "
                "AND action='user.invitation_accepted_v78'",
                (self.uid,)
            ).fetchone()[0]
        self.assertEqual(count, 1)

    def test_03_new_invitation_replaces_previous(self):
        old = self.issue()
        new = self.issue()
        self.assertNotEqual(old, new)
        with self.assertRaises(InvitationUnavailable):
            self.service.accept(old, PASSWORD)
        self.service.accept(new, PASSWORD)
        with self.env.connect() as conn:
            revoked, consumed = conn.execute(
                "SELECT count(*) FILTER (WHERE revoked_at IS NOT NULL), "
                "count(*) FILTER (WHERE consumed_at IS NOT NULL) "
                "FROM ifc_user_invitations WHERE user_id=%s",
                (self.uid,)
            ).fetchone()
        self.assertEqual((revoked, consumed), (1, 1))

    def test_04_expired_invitation_is_rejected(self):
        raw = self.issue()
        with self.env.connect() as conn:
            conn.execute(
                "UPDATE ifc_user_invitations "
                "SET created_at=clock_timestamp()-INTERVAL '48 hours', "
                "expires_at=clock_timestamp()-INTERVAL '24 hours' "
                "WHERE user_id=%s", (self.uid,))
        with self.assertRaises(InvitationUnavailable):
            self.service.accept(raw, PASSWORD)
        self.assertEqual(self.state(), (None, False, 0))

    def test_05_permissions_and_existing_accounts(self):
        installer = self.auth.login(
            "monteur-browser@ifc.example", self.env.password)["token"]
        for token in (None, "invalid-session", installer):
            with self.subTest(token_kind=type(token).__name__):
                with self.assertRaises(UserManagementForbidden):
                    self.service.issue(token, self.uid)
        for uid in self.env.ids.values():
            with self.assertRaises(InvitationUnavailable):
                self.service.issue(self.admin, uid)
        with self.env.connect() as conn:
            conn.execute(
                "INSERT INTO ifc_user_roles (user_id,role_id) "
                "SELECT %s,id FROM ifc_roles WHERE code='installer'",
                (self.uid,))
        with self.assertRaises(InvitationUnavailable):
            self.issue()
        self.assertEqual(self.state(), (None, False, 0))

    def test_06_invalid_inputs_do_not_consume_invitation(self):
        for uid in (None, True, 0, -1, "1"):
            with self.assertRaises(InvitationUnavailable):
                self.service.issue(self.admin, uid)
        raw = self.issue()
        for invalid in (None, "", "x"*42, "!"*43, "x"*44):
            with self.assertRaises(InvitationUnavailable):
                self.service.accept(invalid, PASSWORD)
        for invalid in (None, "", "kurz", "x"*129):
            with self.assertRaises(InvitationPasswordError):
                self.service.accept(raw, invalid)
        self.assertEqual(self.state(), (None, False, 0))
        self.service.accept(raw, PASSWORD)

    def test_07_issuer_permission_withdrawal_invalidates_invitation(self):
        raw = self.issue()
        with self.env.connect() as conn:
            conn.execute(
                "INSERT INTO ifc_user_permissions "
                "(user_id,permission_id,allowed) "
                "SELECT %s,id,FALSE FROM ifc_permissions "
                "WHERE code='users.manage'", (self.env.ids["admin"],))
        with self.assertRaises(InvitationUnavailable):
            self.service.accept(raw, PASSWORD)
        self.assertEqual(self.state(), (None, False, 0))

    def test_08_audit_failure_rolls_back_issue_and_acceptance(self):
        raw = self.issue()
        with self.env.connect() as conn:
            conn.execute("""
                CREATE FUNCTION ifc_v78_reject_audit() RETURNS trigger
                LANGUAGE plpgsql AS $$
                BEGIN
                    IF NEW.action IN (
                        'user.invited_v78',
                        'user.invitation_accepted_v78'
                    ) THEN
                        RAISE EXCEPTION 'intentional v78 audit failure';
                    END IF;
                    RETURN NEW;
                END;
                $$;
                CREATE TRIGGER ifc_v78_audit_failure BEFORE INSERT
                ON ifc_access_audit FOR EACH ROW
                EXECUTE FUNCTION ifc_v78_reject_audit();
            """)
        try:
            with self.assertRaises(psycopg.Error):
                self.issue()
            with self.assertRaises(psycopg.Error):
                self.service.accept(raw, PASSWORD)
            self.assertEqual(self.state(), (None, False, 0))
            with self.env.connect() as conn:
                rows = conn.execute(
                    "SELECT consumed_at,revoked_at FROM ifc_user_invitations "
                    "WHERE user_id=%s", (self.uid,)
                ).fetchall()
            self.assertEqual(rows, [(None, None)])
        finally:
            with self.env.connect() as conn:
                conn.execute(
                    "DROP TRIGGER ifc_v78_audit_failure ON ifc_access_audit")
                conn.execute("DROP FUNCTION ifc_v78_reject_audit()")
        self.service.accept(raw, PASSWORD)

    def test_09_concurrent_acceptance_succeeds_once(self):
        raw = self.issue()

        def accept_once(_):
            try:
                self.service.accept(raw, PASSWORD)
                return True
            except InvitationUnavailable:
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(accept_once, range(2)))
        self.assertEqual(sorted(outcomes), [False, True])
        self.assertEqual(self.state()[1:], (False, 1))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-ready", action="store_true")
    args = parser.parse_args()
    InvitationDatabaseTests.database_ready = args.database_ready
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(
        InvitationDatabaseTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    success = (result.wasSuccessful() and result.testsRun == 9
               and not result.skipped and not result.expectedFailures)
    print("V7.8.1 invitation database tests:", "PASS (9/9)" if success else "FAIL")
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
