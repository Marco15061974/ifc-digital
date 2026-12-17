"""IFC Digital V6.9 - Isolated server security tests."""

import os
import unittest
from unittest.mock import Mock, patch

from sprint342 import server_staging_v69 as v69


class ServerV69Tests(unittest.TestCase):

    def test_01_local_mode_required(self):
        with patch.dict(os.environ, {
            "IFC_V69_LOCAL_TEST_ONLY": "0"
        }):
            with patch.object(
                v69, "configure_authentication"
            ) as configure:
                with self.assertRaises(RuntimeError):
                    v69.main()
                configure.assert_not_called()

    def test_02_legacy_authentication_forbidden(self):
        with patch.object(
            v69.server, "LEGACY_ENABLED", True
        ):
            with patch.object(
                v69, "authentication_service"
            ) as service:
                with self.assertRaises(RuntimeError):
                    v69.configure_authentication()
                service.assert_not_called()

    def test_03_invalid_session_secret(self):
        with patch.dict(os.environ, {
            "IFC_SESSION_SECRET_HEX": "invalid-hex"
        }):
            with self.assertRaises(RuntimeError):
                v69.authentication_service()

    def test_04_v68_authentication_service(self):
        secret = "ab" * 32

        with patch.dict(os.environ, {
            "IFC_SESSION_SECRET_HEX": secret
        }):
            with patch.object(
                v69, "AuthenticationServiceV68"
            ) as factory:
                result = v69.authentication_service()

                factory.assert_called_once_with(
                    database_url=v69.server.DATABASE_URL,
                    session_secret=bytes.fromhex(secret),
                )

                self.assertIs(
                    result, factory.return_value
                )

    def make_handler(self, token):
        handler = Mock()
        handler.bearer.return_value = token
        return handler

    def assert_status(self, handler, expected):
        handler.send_json.assert_called_once()
        args = handler.send_json.call_args.args
        self.assertEqual(args[0], expected)

    def test_05_logout_without_token(self):
        handler = self.make_handler(None)

        with patch.object(
            v69, "authentication_service"
        ) as service:
            v69.Handler.handle_user_logout(handler)
            self.assert_status(handler, 401)
            service.assert_not_called()

    def test_06_logout_rejected_token(self):
        handler = self.make_handler("test-token")

        with patch.object(
            v69, "authentication_service"
        ) as factory:
            service = factory.return_value
            service.logout.return_value = False

            v69.Handler.handle_user_logout(handler)

            service.logout.assert_called_once_with(
                "test-token"
            )
            self.assert_status(handler, 401)

    def test_07_logout_service_failure(self):
        handler = self.make_handler("test-token")

        with patch.object(
            v69, "authentication_service"
        ) as factory:
            factory.return_value.logout.side_effect = (
                RuntimeError("Simulated service failure")
            )

            with patch.object(v69.logging, "exception"):
                v69.Handler.handle_user_logout(handler)

            self.assert_status(handler, 503)

    def test_08_successful_logout(self):
        handler = self.make_handler("test-token")

        with patch.object(
            v69, "authentication_service"
        ) as factory:
            service = factory.return_value
            service.logout.return_value = True

            v69.Handler.handle_user_logout(handler)

            service.logout.assert_called_once_with(
                "test-token"
            )
            self.assert_status(handler, 200)

            payload = handler.send_json.call_args.args[1]
            self.assertEqual(payload["status"], "ok")


if __name__ == "__main__":
    unittest.main()
