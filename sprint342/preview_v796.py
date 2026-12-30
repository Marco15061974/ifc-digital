"""Persistent manual preview; fictional test data only."""
import argparse
import json
import os
import secrets
import signal
import socket
import subprocess
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
CONTAINER = "ifc-v79-manual-preview-db"
VOLUME = "ifc-v79-manual-preview-data"
OWNER_LABEL = "ifc.preview=manual-v796"
DATABASE = (
    "postgresql://ifc_preview@127.0.0.1:55434/ifc_manual_preview"
)
DB_PASSWORD = "ifc_manual_preview_test_only"
TEST_PASSWORD = "IFC-V79-Testkonto!"
STATE_DIR = ROOT / ".ifc-preview-v796"


def docker(*arguments):
    result = subprocess.run(
        ["docker", *arguments],
        capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


def connect():
    conn = psycopg.connect(
        DATABASE, password=DB_PASSWORD, connect_timeout=3
    )
    identity = conn.execute(
        "SELECT current_database(),current_user"
    ).fetchone()
    if identity != ("ifc_manual_preview", "ifc_preview"):
        conn.close()
        raise RuntimeError("Unexpected manual preview database")
    return conn


def configure_application():
    os.environ.update({
        "DATABASE_URL": DATABASE,
        "PGPASSWORD": DB_PASSWORD,
        "IFC_ENABLE_LEGACY_API_TOKEN": "false",
        "IFC_API_TOKEN": "",
        "IFC_V69_LOCAL_TEST_ONLY": "1",
        "IFC_V78_INVITATIONS_TEST_ONLY": "1",
        "IFC_V79_ASSIGNMENTS_TEST_ONLY": "1",
        "IFC_V710_MEASUREMENTS_TEST_ONLY": "1",
        "IFC_V711_MATERIAL_TEST_ONLY": "1",
        "IFC_V7111_SETTINGS_TEST_ONLY": "1",
        "IFC_V712_OPTIMIZATION_TEST_ONLY": "1",
        "IFC_V713_PLANS_TEST_ONLY": "1",
        "IFC_SESSION_SECRET_HEX": secrets.token_hex(32),
    })
    from sprint342 import server_staging_v713 as api
    from sprint342 import server_staging_v74 as ui
    if api.v69.server.DATABASE_URL != DATABASE:
        raise RuntimeError("Application database mismatch")
    if api.v69.server.LEGACY_ENABLED:
        raise RuntimeError("Legacy authentication must be disabled")
    ui.v4.UI_FILE = ROOT / "sprint342/ifc_premium_v710_staging.html"
    ui.v4.load_ui()
    api.v69.configure_authentication()
    return api.Handler


def ensure_database():
    volumes = docker("volume", "ls", "--format", "{{.Name}}").splitlines()
    if VOLUME not in volumes:
        docker("volume", "create", "--label", OWNER_LABEL, VOLUME)

    volume = json.loads(docker("volume", "inspect", VOLUME))[0]
    if (volume.get("Labels") or {}).get("ifc.preview") != "manual-v796":
        raise RuntimeError("Preview volume ownership mismatch")

    containers = docker("ps", "-a", "--format", "{{.Names}}").splitlines()
    if CONTAINER not in containers:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 55434))
        docker(
            "create",
            "--name", CONTAINER,
            "--label", OWNER_LABEL,
            "--restart", "unless-stopped",
            "-p", "127.0.0.1:55434:5432",
            "--mount",
            "type=volume,source=" + VOLUME +
            ",target=/var/lib/postgresql",
            "-e", "POSTGRES_USER=ifc_preview",
            "-e", "POSTGRES_PASSWORD=" + DB_PASSWORD,
            "-e", "POSTGRES_DB=ifc_manual_preview",
            "postgres:18",
        )

    container = json.loads(docker("inspect", CONTAINER))[0]
    config = container["Config"]
    host = container["HostConfig"]
    if (config.get("Labels") or {}).get("ifc.preview") != "manual-v796":
        raise RuntimeError("Preview container ownership mismatch")
    if config["Image"] != "postgres:18" or host.get("AutoRemove"):
        raise RuntimeError("Unexpected preview container configuration")
    expected = [{"HostIp": "127.0.0.1", "HostPort": "55434"}]
    if host.get("PortBindings", {}).get("5432/tcp") != expected:
        raise RuntimeError("Unexpected preview database port")
    mounts = container.get("Mounts", [])
    if not any(
        item.get("Type") == "volume"
        and item.get("Name") == VOLUME
        and item.get("Destination") == "/var/lib/postgresql"
        and item.get("RW") is True
        for item in mounts
    ):
        raise RuntimeError("Persistent preview volume missing")
    environment = set(config.get("Env") or [])
    required = {
        "POSTGRES_USER=ifc_preview",
        "POSTGRES_PASSWORD=" + DB_PASSWORD,
        "POSTGRES_DB=ifc_manual_preview",
    }
    if not required <= environment:
        raise RuntimeError("Unexpected preview database identity")

    if not container["State"]["Running"]:
        docker("start", CONTAINER)

    deadline = time.monotonic() + 60
    while True:
        try:
            with connect():
                return
        except psycopg.OperationalError:
            if time.monotonic() >= deadline:
                raise RuntimeError("Manual preview database not ready")
            time.sleep(0.5)


def initialize_database():
    os.environ["DATABASE_URL"] = DATABASE
    os.environ["PGPASSWORD"] = DB_PASSWORD
    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(79655434)")
        marker = conn.execute(
            "SELECT to_regclass('public.ifc_manual_preview_metadata')"
        ).fetchone()[0]
        if marker is not None:
            rows = conn.execute(
                "SELECT version FROM ifc_manual_preview_metadata"
            ).fetchall()
            if rows != [(1,)]:
                raise RuntimeError("Unknown manual preview schema")
            return False

        existing = conn.execute(
            "SELECT count(*) FROM information_schema.tables "
            "WHERE table_schema NOT IN "
            "('pg_catalog','information_schema')"
        ).fetchone()[0]
        if existing:
            raise RuntimeError("Unmarked database must not be modified")

        for name in (
            "001_subcontractor_schema.sql",
            "002_users_roles_schema.sql",
            "003_project_assignments_schema.sql",
            "004_session_revocations_schema.sql",
            "005_user_session_version_v68.sql",
            "006_user_invitations_v78.sql",
        ):
            conn.execute(
                (ROOT / "database/migrations" / name).read_text()
            )

        from auth import hash_password
        from sprint342.installer_profile_v795 import INSTALLER_PERMISSIONS
        permissions = conn.execute(
            "SELECT id,code FROM ifc_permissions WHERE code=ANY(%s)",
            (sorted(INSTALLER_PERMISSIONS),)
        ).fetchall()
        if {row[1] for row in permissions} != INSTALLER_PERMISSIONS:
            raise RuntimeError("Installer permissions unavailable")
        role_id = conn.execute(
            "SELECT id FROM ifc_roles WHERE code='installer'"
        ).fetchone()[0]
        for permission_id, code in permissions:
            conn.execute(
                "INSERT INTO ifc_role_permissions(role_id,permission_id) "
                "VALUES(%s,%s) ON CONFLICT DO NOTHING",
                (role_id, permission_id)
            )

        hashed = hash_password(TEST_PASSWORD)
        ids = {}
        for code, name, kind, active, role in (
            ("admin", "Browser Admin", "internal", True, "admin"),
            ("monteur", "Browser Monteur", "internal", True, "installer"),
            ("buero", "Browser Buero", "internal", True, "office"),
            ("inaktiv", "Browser Inaktiv", "internal", False, "admin"),
            ("extern", "Browser Extern", "external", True, "client_manager"),
        ):
            uid = conn.execute(
                "INSERT INTO ifc_users "
                "(email,display_name,password_hash,account_type,active) "
                "VALUES(%s,%s,%s,%s,%s) RETURNING id",
                (code + "-browser@ifc.example", name, hashed, kind, active)
            ).fetchone()[0]
            ids[code] = uid
            conn.execute(
                "INSERT INTO ifc_user_roles(user_id,role_id) "
                "SELECT %s,id FROM ifc_roles WHERE code=%s",
                (uid, role)
            )

        for account, access in (("admin", "manager"), ("monteur", "editor")):
            conn.execute(
                "INSERT INTO ifc_project_access "
                "(user_id,project_id,access_role) "
                "VALUES(%s,'PRJ-DEMO-001',%s)",
                (ids[account], access)
            )
        conn.execute(
            "CREATE TABLE ifc_manual_preview_metadata("
            "singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK(singleton),"
            "version INTEGER NOT NULL CHECK(version=1))"
        )
        conn.execute(
            "INSERT INTO ifc_manual_preview_metadata(version) VALUES(1)"
        )
    return True



def upgrade_measurements():
    migration = (
        ROOT / "database/migrations/007_measurements_v710.sql"
    ).read_text()
    if migration.count("BEGIN;") != 1 or migration.count("COMMIT;") != 1:
        raise RuntimeError("Unexpected measurement migration boundaries")
    migration = migration.replace("BEGIN;", "", 1)
    migration = migration.replace("COMMIT;", "", 1)

    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(79655434)")
        marker = conn.execute(
            "SELECT version FROM ifc_manual_preview_metadata"
        ).fetchall()
        if marker != [(1,)]:
            raise RuntimeError("Unknown manual preview schema")

        conn.execute(
            "CREATE TABLE IF NOT EXISTS ifc_manual_preview_features("
            "feature TEXT PRIMARY KEY,"
            "applied_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp())"
        )
        applied = conn.execute(
            "SELECT feature FROM ifc_manual_preview_features "
            "WHERE feature='measurements_v710'"
        ).fetchone()
        tables = conn.execute(
            "SELECT to_regclass('public.ifc_measurements'),"
            "to_regclass('public.ifc_measurement_history')"
        ).fetchone()
        if applied is not None:
            if any(table is None for table in tables):
                raise RuntimeError("Measurement schema incomplete")
            return False
        if any(table is not None for table in tables):
            raise RuntimeError("Unmarked measurement schema; review required")

        conn.execute(migration)
        conn.execute(
            "INSERT INTO ifc_manual_preview_features(feature) "
            "VALUES('measurements_v710')"
        )
    return True



def upgrade_measurement_film():
    migration = (
        ROOT / "database/migrations/008_measurement_film_v7108.sql"
    ).read_text()
    if migration.count("BEGIN;") != 1 or migration.count("COMMIT;") != 1:
        raise RuntimeError("Unexpected film migration boundaries")
    migration = migration.replace("BEGIN;", "", 1).replace("COMMIT;", "", 1)

    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(79655434)")
        if conn.execute(
            "SELECT version FROM ifc_manual_preview_metadata"
        ).fetchall() != [(1,)]:
            raise RuntimeError("Unknown manual preview schema")
        if conn.execute(
            "SELECT feature FROM ifc_manual_preview_features "
            "WHERE feature='measurements_v710'"
        ).fetchone() is None:
            raise RuntimeError("Measurement schema required")

        columns = conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema='public' AND table_name='ifc_measurements' "
            "AND column_name IN ('film_name','mounting_side')"
        ).fetchall()
        applied = conn.execute(
            "SELECT feature FROM ifc_manual_preview_features "
            "WHERE feature='measurement_film_v7108'"
        ).fetchone()
        if applied is not None:
            if {row[0] for row in columns} != {"film_name","mounting_side"}:
                raise RuntimeError("Film schema incomplete")
            return False
        if columns:
            raise RuntimeError("Unmarked film schema; review required")

        old_columns = (
            "id,project_id,window_ref,location_label,width_mm,height_mm,"
            "quantity,version,created_by,updated_by,created_at,updated_at"
        )
        query = "SELECT " + old_columns + " FROM ifc_measurements ORDER BY id"
        before = conn.execute(query).fetchall()
        history_query = "SELECT * FROM ifc_measurement_history ORDER BY id"
        history_before = conn.execute(history_query).fetchall()

        conn.execute(migration)

        if conn.execute(query).fetchall() != before:
            raise RuntimeError("Existing measurements changed unexpectedly")
        if conn.execute(history_query).fetchall() != history_before:
            raise RuntimeError("Existing history changed unexpectedly")
        conn.execute(
            "INSERT INTO ifc_manual_preview_features(feature) "
            "VALUES('measurement_film_v7108')"
        )
    return True



def upgrade_material_settings():
    sql = (
        ROOT / "database/migrations/009_material_settings_v7111.sql"
    ).read_text()
    if sql.count("BEGIN;") != 1 or sql.count("COMMIT;") != 1:
        raise RuntimeError("Unexpected settings migration boundaries")
    sql = sql.replace("BEGIN;", "", 1).replace("COMMIT;", "", 1)
    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(79655434)")
        if conn.execute(
            "SELECT version FROM ifc_manual_preview_metadata"
        ).fetchall() != [(1,)]:
            raise RuntimeError("Unknown preview schema")
        if conn.execute(
            "SELECT feature FROM ifc_manual_preview_features "
            "WHERE feature='measurement_film_v7108'"
        ).fetchone() is None:
            raise RuntimeError("Film schema required")
        tables = conn.execute(
            "SELECT to_regclass('public.ifc_material_settings'),"
            "to_regclass('public.ifc_material_settings_history')"
        ).fetchone()
        applied = conn.execute(
            "SELECT feature FROM ifc_manual_preview_features "
            "WHERE feature='material_settings_v7111'"
        ).fetchone()
        if applied is not None:
            if any(table is None for table in tables):
                raise RuntimeError("Settings schema incomplete")
            return False
        if any(table is not None for table in tables):
            raise RuntimeError("Unmarked settings schema; review required")
        conn.execute(sql)
        conn.execute(
            "INSERT INTO ifc_manual_preview_features(feature) "
            "VALUES('material_settings_v7111')"
        )
    return True



def upgrade_material_plans():
    sql = (
        ROOT / "database/migrations/010_material_plans_v713.sql"
    ).read_text()
    if sql.count("BEGIN;") != 1 or sql.count("COMMIT;") != 1:
        raise RuntimeError("Unexpected saved plan migration boundaries")
    sql = sql.replace("BEGIN;", "", 1).replace("COMMIT;", "", 1)

    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(79655434)")
        if conn.execute(
            "SELECT version FROM ifc_manual_preview_metadata"
        ).fetchall() != [(1,)]:
            raise RuntimeError("Unknown preview schema")
        if conn.execute(
            "SELECT feature FROM ifc_manual_preview_features "
            "WHERE feature='material_settings_v7111'"
        ).fetchone() is None:
            raise RuntimeError("Material settings schema required")

        table = conn.execute(
            "SELECT to_regclass('public.ifc_material_plan_versions')"
        ).fetchone()[0]
        applied = conn.execute(
            "SELECT feature FROM ifc_manual_preview_features "
            "WHERE feature='material_plans_v713'"
        ).fetchone()
        if applied is not None:
            if table is None:
                raise RuntimeError("Saved plan schema incomplete")
            return False
        if table is not None:
            raise RuntimeError("Unmarked saved plan schema; review required")

        conn.execute(sql)
        conn.execute(
            "INSERT INTO ifc_manual_preview_features(feature) "
            "VALUES('material_plans_v713')"
        )
    return True


def preview_process():
    state = STATE_DIR / "process.json"
    if not state.exists():
        return None
    record = json.loads(state.read_text())
    pid = record["pid"]
    command = Path(f"/proc/{pid}/cmdline")
    if not command.exists():
        return None
    arguments = command.read_bytes().split(b"\0")
    if (b"sprint342.preview_v796" not in arguments
            or b"--serve" not in arguments):
        return None
    return pid


def serve_preview():
    import fcntl

    STATE_DIR.mkdir(mode=0o700, exist_ok=True)
    lock = (STATE_DIR / "server.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise RuntimeError("Manual preview already running")

    server = None
    recorded = False
    state = STATE_DIR / "process.json"

    def interrupt(signum, frame):
        raise KeyboardInterrupt

    for kind in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(kind, interrupt)

    try:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 8080))
        ensure_database()
        fresh = initialize_database()
        upgrade_measurements()
        upgrade_measurement_film()
        upgrade_material_settings()
        upgrade_material_plans()
        handler = configure_application()
        server = ThreadingHTTPServer(("127.0.0.1", 8080), handler)
        server.daemon_threads = True

        temporary = STATE_DIR / "process.tmp"
        temporary.write_text(json.dumps({"pid": os.getpid()}))
        temporary.replace(state)
        recorded = True

        print("V7.13-Vorschau bereit: http://127.0.0.1:8080/premium",
              flush=True)
        print("Testdaten neu eingerichtet." if fresh
              else "Vorhandene Testdaten weiterverwendet.", flush=True)
        print("Admin: admin-browser@ifc.example", flush=True)
        print("Testpasswort: " + TEST_PASSWORD, flush=True)
        server.serve_forever()
    except KeyboardInterrupt:
        print("Webvorschau beendet. Testdaten bleiben erhalten.", flush=True)
    finally:
        if server is not None:
            server.server_close()
        if recorded:
            state.unlink(missing_ok=True)
        lock.close()


def show_log():
    log = STATE_DIR / "server.log"
    if log.exists():
        print("\n".join(log.read_text(errors="replace").splitlines()[-15:]))


def start_preview():
    import sys

    STATE_DIR.mkdir(mode=0o700, exist_ok=True)
    if preview_process() is not None:
        print("Dauerhafte Testvorschau läuft bereits.")
        return 0
    with (STATE_DIR / "server.log").open("a") as output:
        child = subprocess.Popen(
            [
                sys.executable, "-u", "-B", "-m",
                "sprint342.preview_v796", "--serve",
            ],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if child.poll() is not None:
            show_log()
            return 1
        if preview_process() is not None:
            show_log()
            print("Hintergrundstart bestätigt. Terminal wieder frei.")
            return 0
        time.sleep(0.25)
    print("Start läuft noch. Bitte --status aufrufen.")
    show_log()
    return 0


def stop_preview():
    pid = preview_process()
    if pid is None:
        print("Kein laufender Vorschau-Webserver gefunden.")
        return 0
    os.kill(pid, signal.SIGTERM)
    deadline = time.monotonic() + 10
    while preview_process() is not None and time.monotonic() < deadline:
        time.sleep(0.2)
    if preview_process() is not None:
        raise RuntimeError("Webserver hat noch nicht beendet")
    print("Webserver beendet. Datenbank und Testdaten bleiben erhalten.")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--serve", action="store_true")
    mode.add_argument("--stop", action="store_true")
    mode.add_argument("--status", action="store_true")
    args = parser.parse_args()
    if args.serve:
        serve_preview()
        return 0
    if args.stop:
        return stop_preview()
    if args.status:
        print("Vorschau-Webserver läuft:", preview_process() is not None)
        for port in (8080, 55434):
            with socket.socket() as connection:
                connection.settimeout(2)
                print(
                    f"Port {port} erreichbar:",
                    connection.connect_ex(("127.0.0.1", port)) == 0,
                )
        show_log()
        return 0
    return start_preview()


if __name__ == "__main__":
    raise SystemExit(main())
