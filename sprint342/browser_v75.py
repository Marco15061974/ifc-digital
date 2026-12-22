"""V7.5: real Chromium interactions with the unchanged V7.4.1 UI/API.

Default: create a disposable PostgreSQL 18 Docker container on 55433.
--database-ready: CI already provides a fresh dedicated database on 55433.
Never connects to the existing ifc_test database or an external server.
"""

import argparse
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
DATABASE = 'postgresql://ifc_browser@127.0.0.1:55433/ifc_browser_test'
DATABASE_PASSWORD = 'ifc_browser_test_only'  # Fictional disposable DB only.
PROFILES = (
    ('landscape', 1280, 800, False),
    ('tablet-touch', 800, 1280, True),
)
REPORT = ROOT / 'browser-results-v75'


class LocalEnvironment:
    def connect(self):
        conn = psycopg.connect(DATABASE, password=DATABASE_PASSWORD,
                               connect_timeout=3)
        identity = conn.execute(
            'SELECT current_database(), current_user'
        ).fetchone()
        if identity != ('ifc_browser_test', 'ifc_browser'):
            conn.close()
            raise RuntimeError('Unexpected browser test database identity')
        return conn

    def prepare(self):
        # Refuse even a partially initialized database. No migrations or resets
        # may run against a pre-existing schema.
        with self.connect() as conn:
            existing = conn.execute("""
                SELECT count(*) FROM information_schema.tables
                WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
            """).fetchone()[0]
            if existing:
                raise RuntimeError('Browser database must be fresh and empty')
            self.pg_version = conn.execute('SHOW server_version').fetchone()[0]
            for name in (
                '001_subcontractor_schema.sql',
                '002_users_roles_schema.sql',
                '003_project_assignments_schema.sql',
                '004_session_revocations_schema.sql',
                '005_user_session_version_v68.sql',
            ):
                conn.execute((ROOT / 'database/migrations' / name).read_text())
        self.owns_fixture = True

        # Set environment before importing the application. This is the real
        # authentication service and real handler, with no mocked API replies.
        os.environ.update({
            'DATABASE_URL': DATABASE,
            'PGPASSWORD': DATABASE_PASSWORD,
            'IFC_ENABLE_LEGACY_API_TOKEN': 'false',
            'IFC_API_TOKEN': '',
            'IFC_V69_LOCAL_TEST_ONLY': '1',
            'IFC_SESSION_SECRET_HEX': secrets.token_hex(32),
        })
        from sprint342 import server_staging_v74 as v74
        if v74.v69.server.DATABASE_URL != DATABASE:
            raise RuntimeError('Application was imported with another database')
        if v74.v69.server.LEGACY_ENABLED:
            raise RuntimeError('Legacy authentication must be disabled')
        v74.v4.UI_FILE = v74.UI_FILE
        v74.v4.load_ui()
        v74.v69.configure_authentication()
        # Deliberately use the existing handler rather than v74.main(), whose
        # own fixed 55432 guard belongs to the manual development server.
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), v74.v73.Handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever,
                                       daemon=True)
        self.thread.start()
        self.origin = 'http://127.0.0.1:' + str(self.httpd.server_port)

    def clear(self):
        if not getattr(self, 'owns_fixture', False):
            return
        # This connection is hard-coded to the freshly bootstrapped disposable
        # DB. It cannot reach the Codespace recovery/original databases.
        with self.connect() as conn:
            conn.execute('TRUNCATE ifc_access_audit, ifc_session_revocations, '
                         'ifc_users RESTART IDENTITY CASCADE')
            for table in ('ifc_users', 'ifc_user_roles', 'ifc_user_permissions',
                          'ifc_project_access', 'ifc_access_audit',
                          'ifc_session_revocations'):
                count = conn.execute(f'SELECT count(*) FROM {table}').fetchone()[0]
                if count != 0:
                    raise RuntimeError('Browser fixture cleanup failed: ' + table)

    def seed(self):
        self.clear()
        from auth import hash_password
        self.password = 'V75-Äöü!" ' + secrets.token_urlsafe(18)
        rows = (
            ('admin', 'Browser Admin', 'internal', True, 'admin'),
            ('monteur', 'Browser Monteur', 'internal', True, 'installer'),
            ('buero', 'Browser Buero', 'internal', True, 'office'),
            ('inaktiv', 'Browser Inaktiv', 'internal', False, 'admin'),
            ('extern', 'Browser Extern', 'external', True, 'client_manager'),
        )
        self.ids = {}
        hashed = hash_password(self.password)
        with self.connect() as conn:
            for code, name, kind, active, role in rows:
                uid = conn.execute("""
                    INSERT INTO ifc_users
                        (email, display_name, password_hash, account_type, active)
                    VALUES (%s, %s, %s, %s, %s) RETURNING id
                """, (code + '-browser@ifc.example', name, hashed, kind,
                      active)).fetchone()[0]
                self.ids[code] = uid
                conn.execute("""
                    INSERT INTO ifc_user_roles (user_id, role_id)
                    SELECT %s, id FROM ifc_roles WHERE code = %s
                """, (uid, role))
            # Admin only has project 001, installer only project 001/read.
            for code, role in (('admin', 'manager'), ('monteur', 'editor')):
                conn.execute("""
                    INSERT INTO ifc_project_access
                        (user_id, project_id, access_role)
                    VALUES (%s, 'PRJ-DEMO-001', %s)
                """, (self.ids[code], role))
            conn.execute("""
                INSERT INTO ifc_user_permissions
                    (user_id, permission_id, allowed)
                SELECT %s, id, TRUE FROM ifc_permissions
                WHERE code = 'projects.read'
            """, (self.ids['monteur'],))

    def close(self):
        if hasattr(self, 'httpd'):
            self.httpd.shutdown()
            self.httpd.server_close()
            self.thread.join(timeout=5)
        self.clear()


class BrowserFlows(unittest.TestCase):
    def __str__(self):
        return self.profile[0] + ' / ' + self._testMethodName

    def setUp(self):
        self.env.seed()
        self.addCleanup(self.env.clear)
        _, width, height, touch = self.profile
        self.context = self.browser.new_context(
            viewport={'width': width, 'height': height},
            has_touch=touch, service_workers='block',
        )
        self.addCleanup(self.context.close)
        # All navigation and fetches must stay on the local test server.
        self.external_requests = []

        def local_only(route):
            if urlsplit(route.request.url).netloc == urlsplit(self.env.origin).netloc:
                route.continue_()
            else:
                self.external_requests.append(route.request.url)
                route.abort()

        self.context.route('**/*', local_only)
        self.page = self.context.new_page()
        self.page.set_default_timeout(10000)
        self.js_errors = []
        self.page.on('pageerror', lambda error: self.js_errors.append(str(error)))
        self.page.goto(self.env.origin + '/premium')
        expect(self.page.locator('#signIn')).to_be_enabled()

    def tearDown(self):
        self.assertEqual(self.js_errors, [], 'Browser JavaScript error')
        self.assertEqual(self.external_requests, [], 'Unexpected external request')

    def press(self, selector):
        target = self.page.locator(selector)
        if self.profile[3]:
            target.tap()
        else:
            target.click()

    def nav(self, view):
        self.press('#nav button[data-view="' + view + '"]')

    def action(self, selector, path, method, expected_status):
        with self.page.expect_response(lambda response:
                urlsplit(response.url).path == path and
                response.request.method == method) as event:
            self.press(selector)
        response = event.value
        self.assertEqual(response.status, expected_status)
        return response

    def login(self, account='admin', password=None, expected_status=200):
        self.nav('login')
        self.page.locator('#email').fill(account + '-browser@ifc.example')
        self.page.locator('#password').fill(
            self.env.password if password is None else password)
        response = self.action('#signIn', '/api/v1/auth/login', 'POST',
                               expected_status)
        expect(self.page.locator('#password')).to_have_value('')
        if expected_status == 200:
            expect(self.page.locator('#loginStatus')).to_have_text(
                'Staging-Anmeldung erfolgreich.')
            expect(self.page.locator('#signIn')).to_be_disabled()
            expect(self.page.locator('#signOut')).to_be_enabled()
            return response.json()['token']
        expect(self.page.locator('#loginStatus')).to_have_text(
            'Anmeldung abgelehnt (401).')
        expect(self.page.locator('#signIn')).to_be_enabled()
        self.assertNotIn('token', response.json())

    def users(self, expected_status=200):
        self.nav('users')
        response = self.action('#loadUsers', '/api/v1/users', 'GET',
                               expected_status)
        if expected_status == 200:
            expect(self.page.locator('#usersStatus')).to_have_text(
                str(len(response.json()['users'])) + ' Benutzer geladen.')
            expect(self.page.locator('#openCreateUser')).to_be_enabled()
        else:
            expect(self.page.locator('#usersStatus')).to_have_text(
                'Keine Berechtigung.')
            expect(self.page.locator('#openCreateUser')).to_be_disabled()
            expect(self.page.locator('#usersList')).to_be_empty()
        return response

    def form(self, email='neu-browser@ifc.example', name='Browser Neuanlage'):
        self.press('#openCreateUser')
        expect(self.page.locator('#createUserForm')).to_be_visible()
        self.page.locator('#newUserName').fill(name)
        self.page.locator('#newUserEmail').fill(email)

    def count_users(self):
        with self.env.connect() as conn:
            return conn.execute('SELECT count(*) FROM ifc_users').fetchone()[0]

    def permission(self, project, permission, status):
        self.nav('projects')
        self.page.locator('#projectSelect').select_option(project)
        self.page.locator('#permissionSelect').select_option(permission)
        response = self.action('#checkAccess',
                               '/api/v1/project-permissions/check', 'GET', status)
        if status == 200:
            self.assertTrue(response.json()['allowed'])
            self.assertEqual(response.json()['project_id'], project)
            expect(self.page.locator('#permissionStatus')).to_contain_text(
                'Server bestätigt Zugriff (200)')
        else:
            expect(self.page.locator('#permissionStatus')).to_have_text(
                'Zugriff vom Server verweigert (403).')

    def test_01_anonymous_controls_and_api(self):
        self.nav('users')
        for selector in ('#loadUsers', '#openCreateUser', '#saveNewUser'):
            expect(self.page.locator(selector)).to_be_disabled()
        for method in ('GET', 'POST'):
            response = self.context.request.fetch(
                self.env.origin + '/api/v1/users', method=method,
                data={'email': 'anonymous@ifc.example', 'display_name': 'Fiktiv'}
                if method == 'POST' else None)
            self.assertEqual(response.status, 401)
        self.assertEqual(self.count_users(), 5)

    def test_02_login_with_special_characters(self):
        self.login()
        expect(self.page.locator('#userTag')).to_have_text('Browser Admin')
        expect(self.page.locator('#sessionInfo')).to_contain_text('Browser Admin')

    def test_03_wrong_password(self):
        self.login(password=self.env.password + '-wrong', expected_status=401)
        expect(self.page.locator('#signOut')).to_be_disabled()

    def test_04_inactive_account(self):
        self.login('inaktiv', expected_status=401)
        expect(self.page.locator('#signOut')).to_be_disabled()

    def test_05_admin_user_list(self):
        self.login()
        response = self.users()
        expect(self.page.locator('#usersList tbody tr')).to_have_count(5)
        for user in response.json()['users']:
            self.assertNotIn('password_hash', user)
            self.assertNotIn('password', user)
        expect(self.page.locator('#usersList')).to_contain_text(
            'monteur-browser@ifc.example')

    def test_06_installer_cannot_manage_or_create_users(self):
        token = self.login('monteur')
        self.users(403)
        response = self.context.request.post(
            self.env.origin + '/api/v1/users',
            headers={'Authorization': 'Bearer ' + token},
            data={'email': 'forbidden@ifc.example', 'display_name': 'Fiktiv'})
        self.assertEqual(response.status, 403)
        self.assertEqual(self.count_users(), 5)

    def test_07_cancel_creation(self):
        self.login()
        self.users()
        self.form()
        self.press('#cancelCreateUser')
        expect(self.page.locator('#createUserForm')).to_be_hidden()
        expect(self.page.locator('#newUserName')).to_have_value('')
        expect(self.page.locator('#newUserEmail')).to_have_value('')
        self.assertEqual(self.count_users(), 5)

    def test_08_create_inactive_user_and_audit(self):
        self.login()
        self.users()
        self.form()
        response = self.action('#saveNewUser', '/api/v1/users', 'POST', 201)
        new_user = response.json()['user']
        self.assertIs(new_user['active'], False)
        self.assertEqual(new_user['roles'], [])
        self.assertNotIn('password_hash', new_user)
        expect(self.page.locator('#createUserStatus')).to_have_text(
            'Benutzer erfolgreich angelegt. Konto ist inaktiv.')
        expect(self.page.locator('#usersList tbody tr')).to_have_count(6)
        row = self.page.locator('#usersList tbody tr').filter(
            has_text='neu-browser@ifc.example')
        expect(row).to_contain_text('Deaktiviert')
        expect(self.page.locator('#createUserForm')).to_be_hidden()
        with self.env.connect() as conn:
            row = conn.execute('SELECT password_hash, active, account_type '
                               'FROM ifc_users WHERE id = %s',
                               (new_user['id'],)).fetchone()
            self.assertEqual(row, (None, False, 'internal'))
            count = conn.execute('SELECT count(*) FROM ifc_user_roles '
                                 'WHERE user_id = %s',
                                 (new_user['id'],)).fetchone()[0]
            self.assertEqual(count, 0)
            audit = conn.execute("SELECT count(*) FROM ifc_access_audit "
                                 "WHERE target_user_id = %s AND actor_user_id = %s "
                                 "AND action = 'user.created_v65'",
                                 (new_user['id'], self.env.ids['admin'])).fetchone()[0]
            self.assertEqual(audit, 1)

    def test_09_duplicate_email(self):
        self.login()
        self.users()
        self.form(email='ADMIN-BROWSER@ifc.example')
        self.action('#saveNewUser', '/api/v1/users', 'POST', 409)
        expect(self.page.locator('#createUserStatus')).to_have_text(
            'Diese E-Mail-Adresse existiert bereits.')
        expect(self.page.locator('#createUserForm')).to_be_visible()
        self.assertEqual(self.count_users(), 5)

    def test_10_blank_name(self):
        self.login()
        self.users()
        self.form(name='   ')
        self.press('#saveNewUser')
        expect(self.page.locator('#createUserStatus')).to_have_text(
            'Bitte Name und E-Mail eingeben.')
        self.assertEqual(self.count_users(), 5)

    def test_11_invalid_email_native_validation(self):
        self.login()
        self.users()
        self.form(email='keine-email')
        self.press('#saveNewUser')
        # Native validation prevents the form's submit event.
        self.assertFalse(self.page.locator('#newUserEmail').evaluate(
            'el => el.validity.valid'))
        expect(self.page.locator('#createUserForm')).to_be_visible()
        self.assertEqual(self.count_users(), 5)

    def test_12_assigned_project_allowed(self):
        self.login('monteur')
        self.permission('PRJ-DEMO-001', 'projects.read', 200)

    def test_13_unassigned_project_denied_even_for_admin(self):
        self.login()
        self.permission('PRJ-DEMO-002', 'projects.read', 403)

    def test_14_installer_finance_denied(self):
        self.login('monteur')
        self.permission('PRJ-DEMO-001', 'finance.read', 403)

    def test_15_live_permission_revocation(self):
        self.login()
        self.users()
        self.form()
        with self.env.connect() as conn:
            conn.execute("""
                INSERT INTO ifc_user_permissions
                    (user_id, permission_id, allowed)
                SELECT %s, id, FALSE FROM ifc_permissions
                WHERE code = 'users.manage'
            """, (self.env.ids['admin'],))
        self.users(403)
        expect(self.page.locator('#createUserForm')).to_be_hidden()

    def test_16_logout_clears_ui_and_revokes_session(self):
        token = self.login()
        self.users()
        self.form()
        self.nav('login')
        self.action('#signOut', '/api/v1/auth/logout', 'POST', 200)
        expect(self.page.locator('#loginStatus')).to_have_text(
            'Erfolgreich und serverseitig abgemeldet.')
        expect(self.page.locator('#signIn')).to_be_enabled()
        expect(self.page.locator('#signOut')).to_be_disabled()
        expect(self.page.locator('#userTag')).to_have_text('Nicht angemeldet')
        self.nav('users')
        expect(self.page.locator('#usersList')).to_be_empty()
        expect(self.page.locator('#createUserForm')).to_be_hidden()
        expect(self.page.locator('#newUserName')).to_have_value('')
        for selector in ('#loadUsers', '#openCreateUser'):
            expect(self.page.locator(selector)).to_be_disabled()
        response = self.context.request.get(
            self.env.origin + '/api/v1/users',
            headers={'Authorization': 'Bearer ' + token})
        self.assertEqual(response.status, 401)

    def test_17_reload_requires_new_login(self):
        self.login()
        self.users()
        self.page.reload()
        expect(self.page.locator('#userTag')).to_have_text('Nicht angemeldet')
        expect(self.page.locator('#signIn')).to_be_enabled()
        self.nav('users')
        expect(self.page.locator('#usersList')).to_be_empty()
        expect(self.page.locator('#loadUsers')).to_be_disabled()


def docker_start():
    if not shutil.which('docker'):
        raise RuntimeError('Docker is required for the local disposable database')
    # Refuse an occupied port before creating a container.
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 55433))
    result = subprocess.run([
        'docker', 'run', '--detach', '--rm',
        '--label', 'ifc-purpose=v75-browser-tests',
        '--publish', '127.0.0.1:55433:5432',
        '--env', 'POSTGRES_USER=ifc_browser',
        '--env', 'POSTGRES_PASSWORD=' + DATABASE_PASSWORD,
        '--env', 'POSTGRES_DB=ifc_browser_test',
        'postgres:18',
    ], check=True, text=True, capture_output=True)
    container_id = result.stdout.strip()
    if not container_id or any(c not in '0123456789abcdef' for c in container_id):
        raise RuntimeError('Docker did not return a valid container ID')
    return container_id


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database-ready', action='store_true',
                        help='Use a fresh dedicated DB on 55433 (CI only)')
    parser.add_argument('--chromium-executable',
                        help='Optional installed Chromium for local verification')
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
            print('Starting disposable PostgreSQL 18 browser database', flush=True)
            container_id = docker_start()
        deadline = time.monotonic() + 60
        while True:
            try:
                with environment.connect():
                    break
            except psycopg.OperationalError:
                if time.monotonic() >= deadline:
                    raise RuntimeError('Browser database did not become ready')
                time.sleep(0.5)
        environment.prepare()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True, executable_path=args.chromium_executable)
            try:
                names = unittest.defaultTestLoader.getTestCaseNames(BrowserFlows)
                if len(names) != 17:
                    raise RuntimeError('Expected exactly 17 browser scenarios')
                tests = []
                for profile in PROFILES:
                    for name in names:
                        test = BrowserFlows(name)
                        test.env = environment
                        test.browser = browser
                        test.profile = profile
                        tests.append(test)
                with (REPORT / 'tests.txt').open('w', encoding='utf-8') as log:
                    result = unittest.TextTestRunner(stream=log, verbosity=2).run(
                        unittest.TestSuite(tests))
                print((REPORT / 'tests.txt').read_text(), flush=True)
                code = 0 if (result.wasSuccessful() and result.testsRun == 34
                             and not result.skipped
                             and not result.expectedFailures) else 1
            finally:
                browser.close()
    except Exception as exc:
        # Never log application credentials or session tokens.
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
            'status': 'PASS' if code == 0 else 'FAIL',
            'expected': 34,
            'run': result.testsRun if result else 0,
            'failures': len(result.failures) if result else 0,
            'errors': len(result.errors) if result else 0,
            'skipped': len(result.skipped) if result else 0,
            'postgres': getattr(environment, 'pg_version', None),
            'chromium_executable': args.chromium_executable or 'playwright-bundled',
            'profiles': [p[0] for p in PROFILES],
            'fixture_cleanup': not errors and environment.owns_fixture
                if hasattr(environment, 'owns_fixture') else False,
            'setup_or_cleanup_errors': errors,
        }
        (REPORT / 'summary.json').write_text(
            json.dumps(summary, indent=2, ensure_ascii=False) + '\n')
        print(json.dumps(summary, ensure_ascii=False), flush=True)
        if os.environ.get('GITHUB_STEP_SUMMARY'):
            with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as out:
                out.write('## V7.5 browser tests\n\n' + summary['status'] + ': '
                          + str(summary['run']) + '/34 executed.\n\n'
                          '17 scenarios in landscape and tablet touch.\n')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
