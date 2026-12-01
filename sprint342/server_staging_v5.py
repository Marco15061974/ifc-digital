"""IFC Digital - Staging Server V5.

Sprint 342.
Persistent server-side session revocation.
Development only. Not production ready.
"""

import logging
import os
import sys

from pathlib import Path
from http.server import ThreadingHTTPServer
from urllib.parse import urlsplit

import psycopg


ROOT = Path(__file__).resolve().parent.parent

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


import server_staging_v4

from sprint342.auth_service_v5 import (
    AuthenticationServiceV5,
)


server = server_staging_v4.server

LOGOUT_PATH = "/api/v1/auth/logout"
MEASUREMENTS_PATH = "/api/v1/measurements"


def authentication_service():
    """Create the V5 authentication service."""

    try:
        secret = bytes.fromhex(
            os.environ.get(
                "IFC_SESSION_SECRET_HEX", ""
            )
        )
    except ValueError as exc:
        raise RuntimeError(
            "Invalid session secret"
        ) from exc

    return AuthenticationServiceV5(
        database_url=server.DATABASE_URL,
        session_secret=secret,
    )


def configure_authentication():
    """Install V5 authentication in this process."""

    if server.LEGACY_ENABLED:
        raise RuntimeError(
            "Legacy API token must be disabled for V5"
        )

    service = authentication_service()

    server.authentication_service = (
        authentication_service
    )

    return service


class Handler(server_staging_v4.Handler):
    """V4 API and Premium UI with V5 logout."""

    def handle_user_logout(self):
        token = self.bearer()

        if not token:
            return self.send_json(
                401,
                {
                    "status": "error",
                    "message": "Unauthorized",
                },
            )

        try:
            service = authentication_service()

            if not service.logout(token):
                return self.send_json(
                    401,
                    {
                        "status": "error",
                        "message": "Unauthorized",
                    },
                )

        except (
            psycopg.Error,
            RuntimeError,
            ValueError,
        ):
            logging.exception(
                "Session revocation failed"
            )

            return self.send_json(
                503,
                {
                    "status": "error",
                    "message": "Authentication unavailable",
                },
            )

        return self.send_json(
            200,
            {
                "status": "ok",
                "message": "Logged out",
            },
        )

    def measurements_disabled(self):
        return self.send_json(
            403,
            {
                "status": "error",
                "message": "Measurements unavailable",
            },
        )

    def do_POST(self):
        path = urlsplit(self.path).path

        if path == LOGOUT_PATH:
            return self.handle_user_logout()

        if path == MEASUREMENTS_PATH:
            return self.measurements_disabled()

        return super().do_POST()

    def do_GET(self):
        path = urlsplit(self.path).path

        if path == MEASUREMENTS_PATH:
            return self.measurements_disabled()

        return super().do_GET()


def main():
    service = configure_authentication()

    server_staging_v4.load_ui()

    server.initialize_database()

    # Verify that migration 004 is available.
    with service.connect() as connection:
        connection.execute(
            """
            SELECT nonce, user_id, expires_at
            FROM public.ifc_session_revocations
            LIMIT 0
            """
        )

    port = int(
        os.environ.get("PORT", "8080")
    )

    print(
        "IFC Digital Staging V5 starting",
        flush=True,
    )

    ThreadingHTTPServer(
        ("0.0.0.0", port),
        Handler,
    ).serve_forever()


if __name__ == "__main__":
    main()
