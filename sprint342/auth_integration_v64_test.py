"""IFC Digital - Authentication Tests V6.4.
Local fictional test database only.
"""

import secrets
import unittest

from auth import hash_password, verify_password, create_session
from auth_service import AuthenticationError
from sprint342.auth_service_v5 import AuthenticationServiceV5
from sprint342.user_management_service import (
    UserManagementService,
    UserManagementForbidden,
)


class AuthenticationV64Tests(unittest.TestCase):

    def setUp(self):
        self.secret = secrets.token_bytes(32)
        self.url = (
            "postgresql://ifc_test@127.0.0.1:55432/ifc_test"
        )
        self.auth = AuthenticationServiceV5(
            database_url=self.url,
            session_secret=self.secret
        )

    def test_01_password_hash(self):
        password = secrets.token_urlsafe(32)
        hashed = hash_password(password)
        self.assertNotEqual(password, hashed)
        self.assertTrue(verify_password(password, hashed))
        self.assertFalse(verify_password(password + "X", hashed))
        self.assertNotEqual(hash_password(password), hashed)

    def test_02_logout(self):
        service = UserManagementService(self.auth)
        token = create_session(1, self.secret)

        self.assertEqual(len(service.list_users(token)), 5)
        self.assertTrue(self.auth.logout(token))
        self.assertIsNone(self.auth.authenticate(token))

        with self.assertRaises(UserManagementForbidden):
            service.list_users(token)

    def test_03_persistent_revocation(self):
        token = create_session(1, self.secret)
        self.assertIsNotNone(self.auth.authenticate(token))
        self.assertTrue(self.auth.logout(token))

        auth2 = AuthenticationServiceV5(
            database_url=self.url,
            session_secret=self.secret
        )

        self.assertIsNone(auth2.authenticate(token))
        service = UserManagementService(auth2)

        with self.assertRaises(UserManagementForbidden):
            service.list_users(token)

        new_token = create_session(1, self.secret)
        self.assertEqual(len(service.list_users(new_token)), 5)

    def test_04_real_login(self):
        email = (
            "login-test-" + secrets.token_hex(8)
            + "@ifc.example"
        )
        password = secrets.token_urlsafe(32)

        with self.auth.connect() as conn:
            uid = conn.execute(
                """INSERT INTO ifc_users
                (email, display_name, password_hash, active)
                VALUES (%s, %s, %s, TRUE)
                RETURNING id""",
                (email, "V6.4 Login Test", hash_password(password))
            ).fetchone()[0]

        try:
            result = self.auth.login(email, password)
            token = result["token"]
            self.assertEqual(
                self.auth.authenticate(token)["id"], uid
            )

            with self.assertRaises(AuthenticationError):
                self.auth.login(email, password + "X")

            with self.auth.connect() as conn:
                conn.execute(
                    "UPDATE ifc_users SET active = FALSE WHERE id = %s",
                    (uid,)
                )

            with self.assertRaises(AuthenticationError):
                self.auth.login(email, password)

            self.assertIsNone(self.auth.authenticate(token))

        finally:
            with self.auth.connect() as conn:
                conn.execute(
                    "DELETE FROM ifc_users WHERE id = %s AND email = %s",
                    (uid, email)
                )


if __name__ == "__main__":
    unittest.main()
