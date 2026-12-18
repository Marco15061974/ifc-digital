"""IFC Digital V7.1.4 - Local Premium UI server."""

import os
from pathlib import Path
from http.server import ThreadingHTTPServer

from sprint342 import server_staging_v71 as v71
from sprint342 import server_staging_v69 as v69

v4 = v69.server_staging_v4

LOCAL_DATABASE = (
    "postgresql://ifc_test@127.0.0.1:55432/ifc_test"
)

UI_FILE = (
    Path(__file__).resolve().parent
    / "ifc_premium_v71_staging.html"
)


def main():
    if os.environ.get("IFC_V69_LOCAL_TEST_ONLY") != "1":
        raise RuntimeError("Local test mode required")

    if v69.server.DATABASE_URL != LOCAL_DATABASE:
        raise RuntimeError("Only local test database allowed")

    if v69.server.LEGACY_ENABLED:
        raise RuntimeError("Legacy authentication forbidden")

    v4.UI_FILE = UI_FILE
    v4.load_ui()

    v69.configure_authentication()

    port = int(os.environ.get("PORT", "8080"))

    with ThreadingHTTPServer(
        ("127.0.0.1", port), v71.Handler
    ) as httpd:
        print(
            f"IFC Digital V7.1.4: http://127.0.0.1:{port}/premium",
            flush=True
        )
        httpd.serve_forever()


if __name__ == "__main__":
    main()
