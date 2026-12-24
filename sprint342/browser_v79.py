"""V7.9.4: 76 regression checks and 24 invitation browser checks."""

import argparse
import json
import os
import subprocess
import sys
import time
import unittest

import psycopg
from playwright.sync_api import expect, sync_playwright

from sprint342.browser_v75 import (
    BrowserFlows as LegacyBrowserFlows, LocalEnvironment, PROFILES, REPORT as LEGACY_REPORT, ROOT, docker_start,
)


REPORT = ROOT / 'browser-results-v79'


from sprint342.invitation_browser_flows_v78 import InvitationBrowserFlows
from sprint342.assignment_browser_flows_v79 import AssignmentBrowserFlows


def configure_ui(environment):
    if not getattr(environment, 'owns_fixture', False):
        raise RuntimeError('Fresh disposable database fixture required')
    os.environ['IFC_V78_INVITATIONS_TEST_ONLY'] = '1'
    os.environ['IFC_V79_ASSIGNMENTS_TEST_ONLY'] = '1'
    with environment.connect() as conn:
        conn.execute((ROOT / 'database/migrations/'
            '006_user_invitations_v78.sql').read_text())
    from sprint342 import server_staging_v74 as v74
    from sprint342 import server_staging_v79 as v76
    v74.v4.UI_FILE = ROOT / 'sprint342/ifc_premium_v79_staging.html'
    v74.v4.load_ui()
    environment.httpd.RequestHandlerClass = v76.Handler



class BrowserFlows(LegacyBrowserFlows):
    def users(self, expected_status=200):
        selector = ("#loadUsers" if self.page.locator("#users").is_visible()
                    else '#nav button[data-view="users"]')
        response = self.action(selector, "/api/v1/users", "GET",
                               expected_status)
        if expected_status == 200:
            expect(self.page.locator("#usersStatus")).to_have_text(
                str(len(response.json()["users"])) + " Benutzer geladen.")
            expect(self.page.locator("#openCreateUser")).to_be_enabled()
        else:
            expect(self.page.locator("#usersStatus")).to_have_text(
                "Keine Berechtigung.")
            expect(self.page.locator("#openCreateUser")).to_be_disabled()
            expect(self.page.locator("#usersList")).to_be_empty()
        return response


class RenameBrowserFlows(BrowserFlows):

    def ready_to_edit(self, account='monteur'):
        self.login()
        self.users()
        self.press('[data-edit-user="' + str(self.env.ids[account]) + '"]')
        expect(self.page.locator('#renameUserForm')).to_be_visible()

    def save_name(self, name, status=200):
        self.page.locator('#editUserName').fill(name)
        return self.action('#saveUserName', '/api/v1/users/rename', 'POST', status)

    def assert_name_and_audit(self, name='Browser Monteur', count=0,
                              account='monteur'):
        with self.env.connect() as conn:
            actual = conn.execute('SELECT display_name FROM ifc_users WHERE id=%s',
                                  (self.env.ids[account],)).fetchone()[0]
            audits = conn.execute("SELECT count(*) FROM ifc_access_audit "
                                  "WHERE action='user.renamed_v66'").fetchone()[0]
        self.assertEqual(actual, name)
        self.assertEqual(audits, count)

    def test_76_01_save_and_refresh_list(self):
        self.ready_to_edit()
        expect(self.page.locator('#editUserName')).to_have_value('Browser Monteur')
        expect(self.page.locator('#editUserEmail')).to_have_text(
            'monteur-browser@ifc.example')
        self.save_name('  Fiktiver Monteur ÄÖÜ  ')
        expect(self.page.locator('#renameUserStatus')).to_have_text(
            'Name erfolgreich geändert.')
        expect(self.page.locator('#renameUserForm')).to_be_hidden()
        expect(self.page.locator('#usersList')).to_contain_text('Fiktiver Monteur ÄÖÜ')
        expect(self.page.locator('#usersList tbody tr')).to_have_count(5)
        self.assert_name_and_audit('Fiktiver Monteur ÄÖÜ', 1)

    def test_76_02_cancel_discards_input(self):
        self.ready_to_edit()
        self.page.locator('#editUserName').fill('Diesen Namen verwerfen')
        self.press('#cancelRenameUser')
        expect(self.page.locator('#renameUserForm')).to_be_hidden()
        expect(self.page.locator('#editUserName')).to_have_value('')
        expect(self.page.locator('#editUserEmail')).to_be_empty()
        self.assert_name_and_audit()

    def test_76_03_whitespace_name_does_not_send_request(self):
        self.ready_to_edit()
        requests = []
        self.page.on('request', lambda request: requests.append(request.url)
                     if request.method == 'POST' and
                     request.url.endswith('/api/v1/users/rename') else None)
        self.page.locator('#editUserName').fill('   ')
        self.press('#saveUserName')
        expect(self.page.locator('#renameUserStatus')).to_have_text(
            'Bitte einen Namen mit 1 bis 120 Zeichen eingeben.')
        self.assertEqual(requests, [])
        self.assert_name_and_audit()

    def test_76_04_name_is_rendered_as_text(self):
        self.ready_to_edit()
        name = '<b>Fiktiv & Ä</b>'
        self.save_name(name)
        row = self.page.locator('#usersList tbody tr').filter(
            has_text='monteur-browser@ifc.example')
        expect(row).to_contain_text(name)
        expect(row.locator('b')).to_have_count(0)
        self.assert_name_and_audit(name, 1)

    def test_76_05_installer_has_no_edit_controls(self):
        self.login('monteur')
        self.users(403)
        expect(self.page.locator('[data-edit-user]')).to_have_count(0)
        expect(self.page.locator('#saveUserName')).to_be_disabled()
        expect(self.page.locator('#renameUserForm')).to_be_hidden()
        self.assert_name_and_audit()

    def test_76_06_external_account_has_no_edit_button(self):
        self.login()
        self.users()
        row = self.page.locator('#usersList tbody tr').filter(
            has_text='extern-browser@ifc.example')
        expect(row.locator('button')).to_have_count(0)
        expect(self.page.locator('[data-edit-user]')).to_have_count(4)

    def test_76_07_permission_withdrawal_closes_editor(self):
        self.ready_to_edit()
        with self.env.connect() as conn:
            conn.execute("INSERT INTO ifc_user_permissions "
                         "(user_id, permission_id, allowed) "
                         "SELECT %s, id, FALSE FROM ifc_permissions "
                         "WHERE code='users.manage'", (self.env.ids['admin'],))
        self.save_name('Nicht erlaubt', 403)
        expect(self.page.locator('#usersStatus')).to_have_text('Keine Berechtigung.')
        expect(self.page.locator('#renameUserForm')).to_be_hidden()
        expect(self.page.locator('#editUserName')).to_have_value('')
        expect(self.page.locator('#usersList')).to_be_empty()
        expect(self.page.locator('#openCreateUser')).to_be_disabled()
        self.assert_name_and_audit()

    def test_76_08_logout_clears_rename_editor(self):
        self.ready_to_edit()
        self.page.locator('#editUserName').fill('Nicht speichern')
        self.nav('login')
        self.action('#signOut', '/api/v1/auth/logout', 'POST', 200)
        expect(self.page.locator('#loginStatus')).to_have_text(
            'Erfolgreich und serverseitig abgemeldet.')
        expect(self.page.locator('#renameUserForm')).to_be_hidden()
        expect(self.page.locator('#editUserName')).to_have_value('')
        expect(self.page.locator('#editUserEmail')).to_be_empty()
        expect(self.page.locator('#renameUserStatus')).to_be_hidden()
        self.assert_name_and_audit()

    def test_76_09_own_name_updates_session_display(self):
        self.ready_to_edit('admin')
        self.save_name('Fiktive Projektleitung')
        expect(self.page.locator('#userTag')).to_have_text('Fiktive Projektleitung')
        expect(self.page.locator('#sessionInfo')).to_contain_text(
            'Fiktive Projektleitung')
        expect(self.page.locator('#usersList')).to_contain_text('Fiktive Projektleitung')
        self.assert_name_and_audit('Fiktive Projektleitung', 1, 'admin')

    def test_76_10_inactive_account_stays_inactive(self):
        self.ready_to_edit('inaktiv')
        self.save_name('Fiktives ruhendes Konto')
        row = self.page.locator('#usersList tbody tr').filter(
            has_text='inaktiv-browser@ifc.example')
        expect(row).to_contain_text('Fiktives ruhendes Konto')
        expect(row).to_contain_text('Deaktiviert')
        with self.env.connect() as conn:
            active = conn.execute('SELECT active FROM ifc_users WHERE id=%s',
                                  (self.env.ids['inaktiv'],)).fetchone()[0]
        self.assertFalse(active)

    def test_76_11_deleted_account_requires_refresh(self):
        self.ready_to_edit()
        with self.env.connect() as conn:
            conn.execute('DELETE FROM ifc_users WHERE id=%s',
                         (self.env.ids['monteur'],))
        self.save_name('Nicht vorhanden', 404)
        expect(self.page.locator('#renameUserStatus')).to_have_text(
            'Benutzer nicht mehr verfügbar. Bitte Benutzerliste aktualisieren.')
        expect(self.page.locator('#renameUserForm')).to_be_hidden()
        expect(self.page.locator('#usersList')).to_be_empty()
        expect(self.page.locator('#openCreateUser')).to_be_disabled()
        self.users()
        expect(self.page.locator('#usersList tbody tr')).to_have_count(4)

    def test_76_12_storage_error_has_no_success_message(self):
        self.ready_to_edit()
        with self.env.connect() as conn:
            conn.execute("""
                CREATE FUNCTION ifc_v763_reject_audit() RETURNS trigger
                LANGUAGE plpgsql AS $$
                BEGIN
                    IF NEW.action = 'user.renamed_v66' THEN
                        RAISE EXCEPTION 'intentional v763 audit failure';
                    END IF;
                    RETURN NEW;
                END;
                $$;
                CREATE TRIGGER ifc_v763_audit_failure BEFORE INSERT
                ON ifc_access_audit FOR EACH ROW
                EXECUTE FUNCTION ifc_v763_reject_audit();
            """)
        try:
            self.save_name('Darf nicht bleiben', 503)
            expect(self.page.locator('#renameUserStatus')).to_have_text(
                'Änderung nicht bestätigt. Bitte Benutzerliste aktualisieren.')
            expect(self.page.locator('#renameUserForm')).to_be_hidden()
            expect(self.page.locator('#usersList')).to_be_empty()
            expect(self.page.locator('#openCreateUser')).to_be_disabled()
            expect(self.page.locator('#loadUsers')).to_be_enabled()
            self.assert_name_and_audit()
        finally:
            with self.env.connect() as conn:
                conn.execute('DROP TRIGGER ifc_v763_audit_failure ON ifc_access_audit')
                conn.execute('DROP FUNCTION ifc_v763_reject_audit()')



class StatusBrowserFlows(BrowserFlows):

    def state(self):
        with self.env.connect() as conn:
            return conn.execute(
                "SELECT active, session_version FROM ifc_users WHERE id=%s",
                (self.env.ids["monteur"],)
            ).fetchone()

    def open_status(self):
        self.press('[data-user-status="' +
                   str(self.env.ids["monteur"]) + '"]')
        expect(self.page.locator("#statusUserForm")).to_be_visible()

    def test_77_01_deactivate_and_reactivate(self):
        self.login()
        self.users()
        before = self.state()
        self.assertTrue(before[0])
        self.open_status()
        self.action("#confirmUserStatus", "/api/v1/users/deactivate",
                    "POST", 200)
        expect(self.page.locator("#statusUserForm")).to_be_hidden()
        self.assertFalse(self.state()[0])
        self.assertGreater(self.state()[1], before[1])
        self.users()
        button = self.page.locator(
            '[data-user-status="' + str(self.env.ids["monteur"]) + '"]')
        expect(button).to_have_text("Wieder aktivieren")
        self.open_status()
        self.action("#confirmUserStatus", "/api/v1/users/reactivate",
                    "POST", 200)
        expect(self.page.locator("#statusUserForm")).to_be_hidden()
        self.assertTrue(self.state()[0])
        self.users()
        expect(button).to_have_text("Deaktivieren")

    def test_77_02_cancel_sends_no_status_request(self):
        self.login()
        self.users()
        before = self.state()
        requests = []
        self.page.on("request", lambda r: requests.append(r.url)
                     if r.method == "POST" and
                     r.url.endswith(("/users/deactivate",
                                     "/users/reactivate")) else None)
        self.open_status()
        self.press("#cancelUserStatus")
        expect(self.page.locator("#statusUserForm")).to_be_hidden()
        self.assertEqual(self.state(), before)
        self.assertEqual(requests, [])

    def test_77_03_installer_has_no_status_controls(self):
        self.login("monteur")
        self.users(403)
        expect(self.page.locator("[data-user-status]")).to_have_count(0)
        expect(self.page.locator("#statusUserForm")).to_be_hidden()
        expect(self.page.locator("#confirmUserStatus")).to_be_disabled()



class AutoloadBrowserFlows(BrowserFlows):
    def test_773_01_open_and_manual_refresh(self):
        self.login()
        requests = []
        self.page.on("request", lambda r: requests.append(r.url)
                     if r.method == "GET" and
                     r.url.endswith("/api/v1/users") else None)
        self.nav("users")
        expect(self.page.locator("#usersList tbody tr")).to_have_count(5)
        expect(self.page.locator("#usersStatus")).to_have_text(
            "5 Benutzer geladen.")
        self.assertEqual(len(requests), 1)
        self.users()
        self.assertEqual(len(requests), 2)

    def test_773_02_return_loads_current_names(self):
        self.login()
        self.users()
        self.nav("projects")
        with self.env.connect() as conn:
            conn.execute("UPDATE ifc_users SET display_name=%s WHERE id=%s",
                         ("Aktualisierter Testname", self.env.ids["monteur"]))
        self.nav("users")
        expect(self.page.locator("#usersList")).to_contain_text(
            "Aktualisierter Testname")

    def test_773_03_anonymous_sends_no_request(self):
        requests = []
        self.page.on("request", lambda r: requests.append(r.url)
                     if r.url.endswith("/api/v1/users") else None)
        self.nav("users")
        expect(self.page.locator("#usersStatus")).to_have_text(
            "Bitte zuerst anmelden.")
        expect(self.page.locator("#loadUsers")).to_be_disabled()
        expect(self.page.locator("#usersList")).to_be_empty()
        self.assertEqual(requests, [])

    def test_773_04_installer_denied_automatically(self):
        self.login("monteur")
        self.action('#nav button[data-view="users"]',
                    "/api/v1/users", "GET", 403)
        expect(self.page.locator("#usersStatus")).to_have_text(
            "Keine Berechtigung.")
        expect(self.page.locator("#usersList")).to_be_empty()
        expect(self.page.locator("#openCreateUser")).to_be_disabled()

    def test_773_05_pending_load_not_duplicated(self):
        self.login()
        held = []
        self.page.route("**/api/v1/users", lambda route: held.append(route))
        self.nav("users")
        expect(self.page.locator("#usersStatus")).to_have_text(
            "Benutzer werden geladen ...")
        expect(self.page.locator("#loadUsers")).to_be_disabled()
        self.nav("projects")
        self.nav("users")
        self.assertEqual(len(held), 1)
        held[0].fulfill(json={"status": "ok", "users": []})
        expect(self.page.locator("#usersStatus")).to_have_text(
            "0 Benutzer geladen.")
        self.assertEqual(len(held), 1)

    def test_773_06_logout_ignores_delayed_response(self):
        self.login()
        held = []
        self.page.route("**/api/v1/users", lambda route: held.append(route))
        self.nav("users")
        expect(self.page.locator("#usersStatus")).to_have_text(
            "Benutzer werden geladen ...")
        self.assertEqual(len(held), 1)
        self.nav("login")
        self.action("#signOut", "/api/v1/auth/logout", "POST", 200)
        expect(self.page.locator("#loginStatus")).to_have_text(
            "Erfolgreich und serverseitig abgemeldet.")
        with self.page.expect_response(
                lambda r: r.url.endswith("/api/v1/users")):
            held[0].fulfill(json={"status": "ok", "users": []})
        self.nav("users")
        expect(self.page.locator("#usersList")).to_be_empty()
        expect(self.page.locator("#usersStatus")).to_have_text(
            "Bitte zuerst anmelden.")
        expect(self.page.locator("#loadUsers")).to_be_disabled()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database-ready', action='store_true')
    parser.add_argument('--chromium-executable')
    args = parser.parse_args()
    os.chdir(ROOT)
    REPORT.mkdir(exist_ok=True)
    environment = LocalEnvironment()
    container_id = None
    result = None
    errors = []
    code = 1
    try:
        if not args.database_ready:
            container_id = docker_start()
        deadline = time.monotonic() + 60
        while True:
            try:
                with environment.connect():
                    break
            except psycopg.OperationalError:
                if time.monotonic() >= deadline:
                    raise RuntimeError('Disposable database did not become ready')
                time.sleep(0.5)
        environment.prepare()
        configure_ui(environment)


        assignment_names = [
            name for name in unittest.defaultTestLoader.getTestCaseNames(
                AssignmentBrowserFlows) if name.startswith("test_79_")
        ]
        if len(assignment_names) != 8:
            raise RuntimeError("Expected eight assignment browser scenarios")

        invitation_names = [
            name for name in unittest.defaultTestLoader.getTestCaseNames(
                InvitationBrowserFlows) if name.startswith("test_78_")]
        if len(invitation_names) != 12:
            raise RuntimeError("Expected twelve invitation browser scenarios")
        original = unittest.defaultTestLoader.getTestCaseNames(BrowserFlows)
        new = [name for name in unittest.defaultTestLoader.getTestCaseNames(
            RenameBrowserFlows) if name.startswith('test_76_')]
        if len(original) != 17 or len(new) != 12:
            raise RuntimeError('Expected 17 original and 12 new browser scenarios')
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True, executable_path=args.chromium_executable)
            try:
                tests = []
                for case, names in (
                    (BrowserFlows, original),
                    (AssignmentBrowserFlows, assignment_names),
                    (InvitationBrowserFlows, invitation_names),
                    (AutoloadBrowserFlows, [
                        n for n in unittest.defaultTestLoader.getTestCaseNames(
                            AutoloadBrowserFlows) if n.startswith("test_773_")]),

                    (RenameBrowserFlows, new),
                    (StatusBrowserFlows, unittest.defaultTestLoader.getTestCaseNames(
                        StatusBrowserFlows) and [
                            n for n in unittest.defaultTestLoader.getTestCaseNames(
                                StatusBrowserFlows) if n.startswith('test_77_')]),
                ):
                    for profile in PROFILES:
                        for name in names:
                            test = case(name)
                            test.env = environment
                            test.browser = browser
                            test.profile = profile
                            tests.append(test)
                with (REPORT / 'tests.txt').open('w', encoding='utf-8') as output:
                    result = unittest.TextTestRunner(stream=output, verbosity=2).run(
                        unittest.TestSuite(tests))
                print((REPORT / 'tests.txt').read_text(), flush=True)
                if (result.wasSuccessful() and result.testsRun == 116
                        and not result.skipped and not result.expectedFailures):
                    code = 0
            finally:
                browser.close()
    except Exception as exc:
        errors.append(type(exc).__name__ + ': ' + str(exc))
        print(errors[-1], file=sys.stderr)
    finally:
        try:
            environment.close()
        except Exception as exc:
            errors.append('Fixture cleanup: ' + str(exc))
            code = 1
        if container_id:
            stopped = subprocess.run(['docker', 'stop', '--time', '5', container_id],
                                     capture_output=True, text=True)
            if stopped.returncode:
                errors.append('Could not stop own container: ' + container_id)
                code = 1
        summary = {
            'version': 'V7.9.4', 'status': 'PASS' if code == 0 else 'FAIL',
            'expected': 116, 'run': result.testsRun if result else 0,
            'original_tests': 34, 'new_rename_tests': 24, 'new_status_tests': 6, 'new_autoload_tests': 12, 'new_invitation_tests': 24, 'new_assignment_tests': 16,
            'failures': len(result.failures) if result else 0,
            'errors': len(result.errors) if result else 0,
            'skipped': len(result.skipped) if result else 0,
            'postgres': getattr(environment, 'pg_version', None),
            'chromium_executable': args.chromium_executable or 'playwright-bundled',
            'profiles': [profile[0] for profile in PROFILES],
            'fixture_cleanup': not errors and getattr(environment, 'owns_fixture', False),
            'setup_or_cleanup_errors': errors,
        }
        (REPORT / 'summary.json').write_text(
            json.dumps(summary, indent=2, ensure_ascii=False) + '\n')
        print(json.dumps(summary, ensure_ascii=False), flush=True)
        if os.environ.get('GITHUB_STEP_SUMMARY'):
            with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as output:
                output.write('## V7.9.4 browser tests\n\n' + summary['status'] + ': '
                             + str(summary['run']) + '/116 executed.\n\n'
                             '100 previous checks and 16 assignment checks.\n')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
