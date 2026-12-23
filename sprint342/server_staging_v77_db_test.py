"""V7.7 real HTTP/PostgreSQL lifecycle tests in a fresh disposable database."""

import unittest

from sprint342.server_staging_v76_db_test import V76RenameDatabaseTests


class V77StatusDatabaseTests(V76RenameDatabaseTests):

    def status_action(self, reactivate, uid, token=None):
        return self.request('/api/v1/users/' + ('reactivate' if reactivate
                                              else 'deactivate'),
                            token, {'user_id': uid})

    def state(self, uid):
        with self.env.connect() as conn:
            state = conn.execute('SELECT active, session_version FROM ifc_users '
                                 'WHERE id=%s', (uid,)).fetchone()
            audit = conn.execute("SELECT action FROM ifc_access_audit "
                                 "WHERE target_user_id=%s AND action IN "
                                 "('user.deactivated_v68','user.reactivated_v68') "
                                 "ORDER BY id", (uid,)).fetchall()
        return state, [row[0] for row in audit]

    def test_77_01_complete_lifecycle_and_sessions(self):
        uid = self.env.ids['monteur']
        before = self.security_state(uid)
        old_token = self.login('monteur')
        status, data = self.status_action(False, uid, self.admin)
        self.assertEqual(status, 200)
        self.assertEqual(data['user'], {'id': uid, 'active': False, 'session_version': 1})
        self.assertEqual(self.request('/api/v1/auth/me', old_token, method='GET')[0], 401)
        status, _ = self.request('/api/v1/auth/login', data={
            'email': 'monteur-browser@ifc.example', 'password': self.env.password})
        self.assertEqual(status, 401)
        status, data = self.status_action(True, uid, self.admin)
        self.assertEqual(status, 200)
        self.assertEqual(data['user'], {'id': uid, 'active': True, 'session_version': 2})
        self.assertEqual(self.request('/api/v1/auth/me', old_token, method='GET')[0], 401)
        new_token = self.login('monteur')
        self.assertEqual(self.request('/api/v1/auth/me', new_token, method='GET')[0], 200)
        after = self.security_state(uid)
        self.assertEqual(after[0][:3], before[0][:3])
        self.assertEqual(after[1:], before[1:])
        self.assertEqual(self.state(uid), ((True, 2), [
            'user.deactivated_v68', 'user.reactivated_v68']))
        with self.env.connect() as conn:
            actors = conn.execute('SELECT actor_user_id FROM ifc_access_audit '
                                  'WHERE target_user_id=%s ORDER BY id', (uid,)).fetchall()
        self.assertEqual(actors, [(self.env.ids['admin'],)] * 2)

    def test_77_02_permissions_self_and_admin_protection(self):
        uid = self.env.ids['monteur']
        monteur = self.login('monteur')
        for action in (False, True):
            for token, expected in ((None, 401), ('not-a-session', 401), (monteur, 403)):
                self.assertEqual(self.status_action(action, uid, token)[0], expected)
        status, data = self.status_action(False, self.env.ids['admin'], self.admin)
        self.assertEqual((status, data['code']), (403, 'protected_account'))
        status, data = self.status_action(True, self.env.ids['inaktiv'], self.admin)
        self.assertEqual((status, data['code']), (403, 'protected_account'))
        with self.env.connect() as conn:
            conn.execute('UPDATE ifc_users SET active=TRUE WHERE id=%s',
                         (self.env.ids['inaktiv'],))
            conn.execute("INSERT INTO ifc_user_permissions "
                         "(user_id,permission_id,allowed) SELECT %s,id,TRUE "
                         "FROM ifc_permissions WHERE code='users.manage'", (uid,))
        for target in (uid, self.env.ids['inaktiv']):
            status, data = self.status_action(False, target, self.admin)
            self.assertEqual((status, data['code']), (403, 'protected_account'))
            self.assertEqual(self.state(target), ((True, 0), []))

    def test_77_03_invalid_inputs_and_state_conflicts(self):
        uid = self.env.ids['monteur']
        for action in (False, True):
            for invalid in (None, True, 0, -1, '2'):
                self.assertEqual(self.status_action(action, invalid, self.admin)[0], 400)
            path = '/api/v1/users/' + ('reactivate' if action else 'deactivate')
            for extra in ({'active': True}, {'roles': ['admin']}, {'password': 'fiktiv'}):
                self.assertEqual(self.request(path, self.admin,
                                 {'user_id': uid, **extra})[0], 400)
        for action, target in ((True, uid), (False, self.env.ids['inaktiv'])):
            status, data = self.status_action(action, target, self.admin)
            self.assertEqual((status, data['code']), (409, 'state_conflict'))
        self.assertEqual(self.state(uid), ((True, 0), []))

    def test_77_04_missing_credentials_and_missing_users(self):
        status, data = self.request('/api/v1/users', self.admin, {
            'email': 'new-v77@ifc.example', 'display_name': 'Fiktives neues Konto'})
        self.assertEqual(status, 201)
        uid = data['user']['id']
        status, data = self.status_action(True, uid, self.admin)
        self.assertEqual((status, data['code']), (409, 'credentials_missing'))
        self.assertEqual(self.state(uid), ((False, 0), []))
        for action in (False, True):
            for target in (999999, self.env.ids['extern']):
                self.assertEqual(self.status_action(action, target, self.admin)[0], 404)

    def test_77_05_logout_and_live_permission_withdrawal(self):
        uid = self.env.ids['monteur']
        self.assertEqual(self.request('/api/v1/auth/logout', self.admin)[0], 200)
        for action in (False, True):
            self.assertEqual(self.status_action(action, uid, self.admin)[0], 401)
        token = self.login('admin')
        with self.env.connect() as conn:
            conn.execute("INSERT INTO ifc_user_permissions "
                         "(user_id,permission_id,allowed) SELECT %s,id,FALSE "
                         "FROM ifc_permissions WHERE code='users.manage'",
                         (self.env.ids['admin'],))
        for action in (False, True):
            self.assertEqual(self.status_action(action, uid, token)[0], 403)
        self.assertEqual(self.state(uid), ((True, 0), []))

    def test_77_06_audit_failure_rolls_back_both_actions(self):
        uid = self.env.ids['monteur']
        with self.env.connect() as conn:
            conn.execute("""
                CREATE FUNCTION ifc_v77_reject_status_audit() RETURNS trigger
                LANGUAGE plpgsql AS $$
                BEGIN
                    IF NEW.action IN ('user.deactivated_v68','user.reactivated_v68') THEN
                        RAISE EXCEPTION 'intentional v77 audit failure';
                    END IF;
                    RETURN NEW;
                END;
                $$;
                CREATE TRIGGER ifc_v77_audit_failure BEFORE INSERT
                ON ifc_access_audit FOR EACH ROW
                EXECUTE FUNCTION ifc_v77_reject_status_audit();
            """)
        try:
            for action, active in ((False, True), (True, False)):
                with self.env.connect() as conn:
                    conn.execute('UPDATE ifc_users SET active=%s WHERE id=%s',
                                 (active, uid))
                status, data = self.status_action(action, uid, self.admin)
                self.assertEqual(status, 503)
                self.assertEqual(data['code'], 'unavailable')
                self.assertEqual(self.state(uid), ((active, 0), []))
        finally:
            with self.env.connect() as conn:
                conn.execute('DROP TRIGGER ifc_v77_audit_failure ON ifc_access_audit')
                conn.execute('DROP FUNCTION ifc_v77_reject_status_audit()')


def run_suite(environment):
    if not getattr(environment, 'owns_fixture', False):
        raise RuntimeError('Fresh disposable database fixture required')
    with environment.connect() as conn:
        if conn.execute('SELECT current_database(), current_user').fetchone() != (
                'ifc_browser_test', 'ifc_browser'):
            raise RuntimeError('Unexpected integration-test database')
    from sprint342 import server_staging_v77 as v77
    environment.httpd.RequestHandlerClass = v77.Handler
    names = [name for name in unittest.defaultTestLoader.getTestCaseNames(
        V77StatusDatabaseTests) if name.startswith('test_77_')]
    if len(names) != 6:
        raise RuntimeError('Expected exactly six V7.7 database tests')
    tests = [V77StatusDatabaseTests(name) for name in names]
    for test in tests:
        test.env = environment
    return unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(tests))


def main():
    import argparse
    import subprocess
    import time
    import psycopg
    from sprint342.browser_v75 import LocalEnvironment, docker_start

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database-ready', action='store_true')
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
                    raise RuntimeError('Disposable database did not become ready')
                time.sleep(0.5)
        env.prepare()
        result = run_suite(env)
        if (result.wasSuccessful() and result.testsRun == 6
                and not result.skipped and not result.expectedFailures):
            code = 0
    except Exception as exc:
        print('V7.7 database verification failed:', type(exc).__name__, str(exc))
    finally:
        try:
            env.close()
        except Exception as exc:
            print('V7.7 fixture cleanup failed:', str(exc))
            code = 1
        if container_id:
            stopped = subprocess.run(['docker', 'stop', '--time', '5', container_id],
                                     capture_output=True, text=True)
            if stopped.returncode:
                print('Could not stop own container:', container_id)
                code = 1
    print('V7.7 database tests:', 'PASS (6/6), cleanup OK' if code == 0 else 'FAIL')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
