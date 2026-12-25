"""Private V7.9.5 UI preview with a disposable fictional database."""

import argparse
import json
import os
import signal
import socket
import subprocess
import threading
import time
from http.server import ThreadingHTTPServer

import psycopg

from sprint342.browser_v75 import LocalEnvironment, docker_start
from sprint342.browser_v79 import configure_ui, REPORT


STATE = REPORT / 'v79-preview.json'
PASSWORD = 'IFC-V79-Testkonto!'


def stop_preview():
    if not STATE.exists():
        print('Keine V7.9.5-Vorschau vermerkt.')
        return 0
    pid = json.loads(STATE.read_text())['pid']
    from pathlib import Path
    command = Path(f'/proc/{pid}/cmdline')
    if not command.exists():
        STATE.unlink()
        print('Vorschau bereits beendet.')
        return 0
    if b'sprint342.preview_v79' not in command.read_bytes().split(b'\0'):
        raise RuntimeError('PID gehört nicht zur V7.9.5-Vorschau')
    os.kill(pid, signal.SIGINT)
    print('V7.9.5-Vorschau wird beendet und ihre Testdatenbank entfernt.')
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stop', action='store_true')
    args = parser.parse_args()
    if args.stop:
        return stop_preview()
    if STATE.exists():
        raise RuntimeError('Vorschau bereits vermerkt; zuerst --stop ausführen')
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 8080))

    def interrupt(signum, frame):
        raise KeyboardInterrupt

    for kind in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(kind, interrupt)
    env = LocalEnvironment()
    container_id = None
    recorded = False
    code = 0
    try:
        container_id = docker_start()
        deadline = time.monotonic() + 60
        while True:
            try:
                with env.connect():
                    break
            except psycopg.OperationalError:
                if time.monotonic() >= deadline:
                    raise RuntimeError('Testdatenbank nicht bereit')
                time.sleep(0.5)
        env.prepare()
        configure_ui(env)
        handler = env.httpd.RequestHandlerClass
        env.httpd.shutdown()
        env.httpd.server_close()
        env.thread.join(timeout=5)
        env.httpd = ThreadingHTTPServer(('127.0.0.1', 8080), handler)
        env.httpd.daemon_threads = True
        env.thread = threading.Thread(target=env.httpd.serve_forever, daemon=True)
        env.thread.start()
        from sprint342.installer_profile_v795 import configure_installer_profile
        configure_installer_profile(env)
        env.seed()
        from auth import hash_password
        with env.connect() as conn:
            conn.execute('UPDATE ifc_users SET password_hash=%s',
                         (hash_password(PASSWORD),))
        REPORT.mkdir(exist_ok=True)
        with STATE.open('x', encoding='utf-8') as output:
            json.dump({'pid': os.getpid()}, output)
        recorded = True
        print('V7.9.5-Vorschau bereit: http://127.0.0.1:8080/premium', flush=True)
        print('Fiktiver Admin: admin-browser@ifc.example', flush=True)
        print('Fiktiver Monteur: monteur-browser@ifc.example', flush=True)
        print('Testpasswort: ' + PASSWORD, flush=True)
        print('Beenden in einem zweiten Terminal: '
              '.venv-browser-v75/bin/python -B -m sprint342.preview_v79 --stop',
              flush=True)
        while env.thread.is_alive():
            env.thread.join(timeout=1)
    except KeyboardInterrupt:
        print('V7.9.5-Vorschau wird beendet.', flush=True)
    except Exception as exc:
        print(type(exc).__name__ + ': ' + str(exc), flush=True)
        code = 1
    finally:
        try:
            env.close()
        except Exception as exc:
            print('Bereinigung fehlgeschlagen: ' + str(exc), flush=True)
            code = 1
        if container_id:
            stopped = subprocess.run(['docker', 'stop', '--time', '5', container_id],
                                     capture_output=True, text=True)
            if stopped.returncode:
                print('Eigener Testcontainer nicht gestoppt: ' + container_id, flush=True)
                code = 1
        if recorded:
            STATE.unlink(missing_ok=True)
    return code


if __name__ == '__main__':
    raise SystemExit(main())
