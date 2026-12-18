"""IFC Digital V6.9 - Versionierte Serveranmeldung.
Nur lokale Entwicklungs- und Testumgebung.
Kein produktiver Server.
"""

import logging
import os

from http.server import ThreadingHTTPServer

import psycopg
import server

import sys
from pathlib import Path

STAGING_DIR = Path(__file__).resolve().parent
if str(STAGING_DIR) not in sys.path:
    sys.path.insert(0, str(STAGING_DIR))

import server_staging_v4
import server_staging_v5
from sprint342.auth_service_v68 import (
    AuthenticationServiceV68,
)


def authentication_service():
    """Nur V6.8-Sitzungsdienst verwenden."""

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

    return AuthenticationServiceV68(
        database_url=server.DATABASE_URL,
        session_secret=secret,
    )


def configure_authentication():
    """Sitzungsdienst zentral einrichten."""

    if server.LEGACY_ENABLED:
        raise RuntimeError(
            "Legacy authentication forbidden"
        )

    service = authentication_service()

    with service.connect() as conn:
        conn.execute(
            """SELECT session_version
               FROM public.ifc_users LIMIT 0"""
        )
        conn.execute(
            """SELECT nonce
               FROM public.ifc_session_revocations
               LIMIT 0"""
        )

    # Wird auch von den geerbten API-Routen
    # fuer Login und Berechtigungen genutzt.
    server.authentication_service = (
        authentication_service
    )

    return service


class Handler(server_staging_v5.Handler):
    """V5-Routen mit V6.8-Authentifizierung."""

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
                "V6.9 logout failed"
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


def main():
    """Nur ausdruecklich lokal starten."""

    if os.environ.get(
        "IFC_V69_LOCAL_TEST_ONLY"
    ) != "1":
        raise RuntimeError(
            "Local test mode required"
        )

    configure_authentication()
    server_staging_v4.load_ui()
    server.initialize_database()

    port = int(
        os.environ.get("PORT", "8080")
    )

    print(
        "IFC Digital V6.9 local test server",
        flush=True,
    )

    ThreadingHTTPServer(
        ("127.0.0.1", port),
        Handler,
    ).serve_forever()


if __name__ == "__main__":
    main()
