"""IFC Digital V7.4 - Local Premium UI server.

Development and test environment only.
"""

import os
from pathlib import Path
from http.server import ThreadingHTTPServer

from sprint342 import server_staging_v73 as v73
from sprint342 import server_staging_v69 as v69

v4 = v69.server_staging_v4

LOCAL_DATABASE = (
    "postgresql://ifc_test@127.0.0.1:55432/ifc_test"
)

UI_FILE = (
    Path(__file__).resolve().parent
    / "ifc_premium_v74_staging.html"
)


def validate_configuration():
    if os.environ.get("IFC_V69_LOCAL_TEST_ONLY") != "1":
        raise RuntimeError("Local test mode required")

    if v69.server.DATABASE_URL != LOCAL_DATABASE:
        raise RuntimeError("Only local test database allowed")

    if v69.server.LEGACY_ENABLED:
        raise RuntimeError("Legacy authentication forbidden")

    port = int(os.environ.get("PORT", "8080"))

    if not 1 <= port <= 65535:
        raise RuntimeError("Invalid local server port")

    return port


def main():
    port = validate_configuration()

    v4.UI_FILE = UI_FILE
    v4.load_ui()

    auth = v69.configure_authentication()

    with auth.connect() as conn:
        identity = conn.execute(
            "SELECT current_database(), current_user"
        ).fetchone()

        if identity != ("ifc_test", "ifc_test"):
            raise RuntimeError("Unexpected database identity")

    with ThreadingHTTPServer(
        ("127.0.0.1", port), v73.Handler
    ) as httpd:

        print(
            f"IFC Digital V7.4: http://127.0.0.1:{port}/premium",
            flush=True,
        )

        httpd.serve_forever()


if __name__ == "__main__":
    main()
