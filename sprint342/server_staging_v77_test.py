"""V7.7 isolated HTTP contracts; services/authentication are simulated."""

from unittest.mock import patch

import psycopg

from sprint342 import server_staging_v77 as v77
from sprint342.server_staging_v76_test import V76RenameHTTPTests


class V77StatusHTTPTests(V76RenameHTTPTests):

    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(v77.v69, 'authentication_service',
                                      return_value=self.auth))
        self.factories = {
            False: self.enterContext(patch.object(v77, 'UserManagementDeactivateV68')),
            True: self.enterContext(patch.object(v77, 'UserManagementReactivateV68')),
        }
        self.httpd.RequestHandlerClass = v77.Handler
        self.status_payload = {'user_id': 42}

    def call(self, reactivate, **kwargs):
        kwargs.setdefault("payload", self.status_payload)
        return self.request(path=(v77.REACTIVATE_PATH if reactivate
                                  else v77.DEACTIVATE_PATH), **kwargs)

    def method(self, reactivate):
        factory = self.factories[reactivate]
        return (factory.return_value.reactivate_internal_user if reactivate
                else factory.return_value.deactivate_internal_user)

    def test_77_01_authentication_and_permission(self):
        for action in (False, True):
            with self.subTest(reactivate=action):
                self.assertEqual(self.call(action, token=None)[0], 401)
                self.auth.authenticate.return_value = None
                self.assertEqual(self.call(action)[0], 401)
                self.auth.authenticate.return_value = {'id': 1}
                self.auth.has_permission.return_value = False
                self.assertEqual(self.call(action, raw=b'broken-json')[0], 403)
                self.auth.has_permission.return_value = True
        for factory in self.factories.values():
            factory.assert_not_called()

    def test_77_02_request_shape_and_id_validation(self):
        for action in (False, True):
            for payload in ({}, {'user_id': True}, {'user_id': None},
                            {'user_id': 0}, {'user_id': -1}, {'user_id': '42'},
                            {'user_id': 42, 'active': True},
                            {'user_id': 42, 'roles': ['admin']}):
                with self.subTest(reactivate=action, payload=payload):
                    self.assertEqual(self.call(action, payload=payload)[0], 400)
            for raw in (b'{broken', b'[]', b'null'):
                self.assertEqual(self.call(action, raw=raw)[0], 400)
        for factory in self.factories.values():
            factory.assert_not_called()

    def test_77_03_success_and_response_whitelist(self):
        for action in (False, True):
            self.method(action).return_value = {
                'id': 42, 'active': action, 'session_version': 7,
                'password_hash': 'must-not-be-returned',
            }
            status, data = self.call(action)
            self.assertEqual(status, 200)
            self.assertEqual(data, {'status': 'ok', 'user': {
                'id': 42, 'active': action, 'session_version': 7,
            }})
            self.factories[action].assert_called_once_with(self.auth)
            self.method(action).assert_called_once_with('fictional-v76-session', 42)

    def test_77_04_session_and_permission_rejected_by_service(self):
        for action in (False, True):
            for reason, expected in (('Invalid session', 401), ('Access denied', 403)):
                self.method(action).side_effect = v77.UserManagementForbidden(reason)
                self.assertEqual(self.call(action)[0], expected)

    def test_77_05_protected_accounts(self):
        for action, reasons in ((False, ('Self-deactivation forbidden',
                                        'Admin account protected')),
                                (True, ('Privileged account protected',))):
            for reason in reasons:
                self.method(action).side_effect = v77.UserManagementForbidden(reason)
                status, data = self.call(action)
                self.assertEqual(status, 403)
                self.assertEqual(data['code'], 'protected_account')

    def test_77_06_conflicts_credentials_and_missing_users(self):
        cases = (
            (False, v77.UserDeactivationError('User already inactive'), 409, 'state_conflict'),
            (True, v77.UserReactivationError('User already active'), 409, 'state_conflict'),
            (True, v77.UserReactivationError('Account credentials missing'), 409, 'credentials_missing'),
            (False, v77.UserDeactivationNotFound(), 404, 'not_found'),
            (True, v77.UserReactivationNotFound(), 404, 'not_found'),
        )
        for action, error, expected, code in cases:
            self.method(action).side_effect = error
            status, data = self.call(action)
            self.assertEqual(status, expected)
            self.assertEqual(data['code'], code)

    def test_77_07_service_failures_are_generic(self):
        for action in (False, True):
            for error in (psycopg.OperationalError('private detail'),
                          RuntimeError('private detail'), TypeError('private detail')):
                self.method(action).side_effect = error
                status, data = self.call(action)
                self.assertEqual(status, 503)
                self.assertNotIn('private detail', str(data))

    def test_77_08_existing_post_routes_are_preserved(self):
        with patch.object(v77.v76.Handler, 'do_POST') as inherited:
            handler = object.__new__(v77.Handler)
            for path in ('/api/v1/users', '/api/v1/auth/login', '/api/v1/auth/logout',
                         '/api/v1/users/rename', '/api/v1/users/deactivate-extra'):
                handler.path = path
                handler.do_POST()
            self.assertEqual(inherited.call_count, 5)


def suite():
    import unittest
    names = [name for name in unittest.defaultTestLoader.getTestCaseNames(
        V77StatusHTTPTests) if name.startswith('test_77_')]
    if len(names) != 8:
        raise RuntimeError('Expected exactly eight V7.7 HTTP contract tests')
    return unittest.TestSuite(V77StatusHTTPTests(name) for name in names)


def main():
    import unittest
    result = unittest.TextTestRunner(verbosity=2).run(suite())
    return 0 if (result.wasSuccessful() and result.testsRun == 8
                 and not result.skipped and not result.expectedFailures) else 1


if __name__ == '__main__':
    raise SystemExit(main())
