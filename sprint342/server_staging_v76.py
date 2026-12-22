"""IFC Digital V7.6 - Protected internal-user rename API.

Development and fictional test data only.
"""

import logging
from urllib.parse import urlsplit

import psycopg

from sprint342 import server_staging_v73 as v73
from sprint342 import server_staging_v69 as v69
from sprint342.user_management_service import UserManagementForbidden
from sprint342.user_management_write_v66 import (
    UserManagementWriteV66,
    UserManagementUpdateError,
    UserManagementNotFound,
)


RENAME_PATH = "/api/v1/users/rename"


class Handler(v73.Handler):

    def do_POST(self):
        if urlsplit(self.path).path == RENAME_PATH:
            return self.handle_users_rename()
        return super().do_POST()

    def handle_users_rename(self):
        token = self.bearer()
        if not token:
            return self.send_json(401, {
                "status": "error", "message": "Unauthorized",
            })

        try:
            auth = v69.authentication_service()
            actor = auth.authenticate(token)
            if actor is None:
                return self.send_json(401, {
                    "status": "error", "message": "Unauthorized",
                })
            if not auth.has_permission(actor["id"], "users.manage"):
                return self.send_json(403, {
                    "status": "error", "message": "Forbidden",
                })

            data = self.read_json_object()
            if data is None:
                return
            if set(data) != {"user_id", "display_name"}:
                return self.send_json(400, {
                    "status": "error", "message": "Invalid user data",
                })

            user = UserManagementWriteV66(auth).rename_internal_user(
                token, data["user_id"], data["display_name"],
            )

        except UserManagementForbidden as exc:
            code = 401 if str(exc) == "Invalid session" else 403
            return self.send_json(code, {
                "status": "error",
                "message": "Unauthorized" if code == 401 else "Forbidden",
            })
        except UserManagementUpdateError:
            return self.send_json(400, {
                "status": "error", "message": "Invalid user data",
            })
        except UserManagementNotFound:
            return self.send_json(404, {
                "status": "error", "message": "User not found",
            })
        except (psycopg.Error, RuntimeError, ValueError):
            logging.error("V7.6 user rename unavailable")
            return self.send_json(503, {
                "status": "error", "message": "User management unavailable",
            })

        return self.send_json(200, {
            "status": "ok",
            "user": {
                "id": user["id"],
                "email": user["email"],
                "display_name": user["display_name"],
                "active": user["active"],
            },
        })
