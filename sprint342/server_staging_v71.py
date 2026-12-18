"""IFC Digital V7.1 - Read-only user management API.
Local development and testing only.
"""

import logging
from urllib.parse import urlsplit

import psycopg

from sprint342 import server_staging_v69 as v69
from sprint342.user_management_service import (
    UserManagementService,
    UserManagementForbidden,
)


USERS_PATH = "/api/v1/users"


class Handler(v69.Handler):

    def do_GET(self):
        if urlsplit(self.path).path == USERS_PATH:
            return self.handle_users_list()

        return super().do_GET()

    def handle_users_list(self):
        token = self.bearer()

        if not token:
            return self.send_json(401, {
                "status": "error",
                "message": "Unauthorized",
            })

        try:
            auth = v69.authentication_service()
            service = UserManagementService(auth)
            users = service.list_users(token)

        except UserManagementForbidden as exc:
            code = 401 if str(exc) == "Invalid session" else 403

            return self.send_json(code, {
                "status": "error",
                "message": (
                    "Unauthorized" if code == 401
                    else "Forbidden"
                ),
            })

        except (psycopg.Error, RuntimeError, ValueError):
            logging.error("V7.1 user list unavailable")

            return self.send_json(503, {
                "status": "error",
                "message": "User management unavailable",
            })

        return self.send_json(200, {
            "status": "ok",
            "users": users,
        })
