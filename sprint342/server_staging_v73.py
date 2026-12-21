"""IFC Digital V7.3 - Protected user creation API.

Development and test environment only.
"""

import logging
from urllib.parse import urlsplit

import psycopg

from sprint342 import server_staging_v71 as v71
from sprint342 import server_staging_v69 as v69

from sprint342.user_management_service import (
    UserManagementForbidden,
)

from sprint342.user_management_write_v65 import (
    UserManagementWriteV65,
    UserManagementInputError,
    UserManagementConflictError,
)


class Handler(v71.Handler):

    def do_POST(self):
        if urlsplit(self.path).path == v71.USERS_PATH:
            return self.handle_users_create()

        return super().do_POST()

    def handle_users_create(self):
        token = self.bearer()

        if not token:
            return self.send_json(401, {
                "status": "error",
                "message": "Unauthorized",
            })

        try:
            auth = v69.authentication_service()
            actor = auth.authenticate(token)

            if actor is None:
                return self.send_json(401, {
                    "status": "error",
                    "message": "Unauthorized",
                })

            if not auth.has_permission(
                actor["id"], "users.manage"
            ):
                return self.send_json(403, {
                    "status": "error",
                    "message": "Forbidden",
                })

            data = self.read_json_object()

            if data is None:
                return

            if set(data) != {"email", "display_name"}:
                return self.send_json(400, {
                    "status": "error",
                    "message": "Invalid user data",
                })

            service = UserManagementWriteV65(auth)

            user = service.create_inactive_user(
                token,
                data["email"],
                data["display_name"],
            )

        except UserManagementForbidden as exc:
            code = (
                401 if str(exc) == "Invalid session"
                else 403
            )
            return self.send_json(code, {
                "status": "error",
                "message": (
                    "Unauthorized" if code == 401
                    else "Forbidden"
                ),
            })

        except UserManagementInputError:
            return self.send_json(400, {
                "status": "error",
                "message": "Invalid user data",
            })

        except UserManagementConflictError:
            return self.send_json(409, {
                "status": "error",
                "message": "Email already exists",
            })

        except (psycopg.Error, RuntimeError, ValueError):
            logging.error("V7.3 user creation unavailable")

            return self.send_json(503, {
                "status": "error",
                "message": "User management unavailable",
            })

        return self.send_json(201, {
            "status": "created",
            "user": {
                "id": user["id"],
                "email": user["email"],
                "display_name": user["display_name"],
                "account_type": "internal",
                "active": user["active"],
                "roles": user["roles"],
            },
        })
