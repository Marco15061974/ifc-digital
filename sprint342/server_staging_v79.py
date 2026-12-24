"""V7.9 assignment API. Explicit test mode only."""
import logging
import os
from datetime import datetime
from urllib.parse import urlsplit

import psycopg

from sprint342 import server_staging_v78 as v78
from sprint342 import server_staging_v69 as v69
from sprint342.user_assignments_v79 import (
    UserAssignmentsV79, AssignmentInputError, AssignmentConflict,
    UserManagementForbidden,
)

ROLE_PATH = "/api/v1/users/assignments/role"
PROJECT_PATH = "/api/v1/users/assignments/project"
OPTIONS_PATH = "/api/v1/users/assignments/options"
DETAIL_PATH = "/api/v1/users/assignments/details"
ASSIGNMENT_PATHS = {
    ROLE_PATH, PROJECT_PATH, OPTIONS_PATH, DETAIL_PATH,
}


class Handler(v78.Handler):
    def log_request(self, code="-", size="-"):
        if urlsplit(self.path).path in ASSIGNMENT_PATHS:
            self.log_message("Assignment request: %s", str(code))
            return
        return super().log_request(code, size)

    def assignment_error(self, status, code):
        return self.send_json(status, {
            "status": "error",
            "code": code,
            "message": "Assignment request not completed",
        })

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in ASSIGNMENT_PATHS:
            return super().do_POST()
        return self.handle_assignment(path)

    def handle_assignment(self, path):
        if os.environ.get("IFC_V79_ASSIGNMENTS_TEST_ONLY") != "1":
            return self.assignment_error(404, "unavailable")

        origin = self.headers.get("Origin")
        host = self.headers.get("Host", "")
        if origin is not None and origin not in (
                "http://" + host, "https://" + host):
            return self.assignment_error(403, "forbidden_origin")

        content_type = self.headers.get("Content-Type", "")
        if content_type.split(";")[0].strip().lower() != "application/json":
            return self.assignment_error(415, "json_required")

        token = self.bearer()
        if not token:
            return self.assignment_error(401, "unauthorized")

        try:
            auth = v69.authentication_service()
            actor = auth.authenticate(token)
            if actor is None:
                return self.assignment_error(401, "unauthorized")

            permissions = (
                ("assignments.manage",) if path == PROJECT_PATH
                else ("roles.manage",) if path == ROLE_PATH
                else ("roles.manage", "assignments.manage")
            )
            if not all(
                auth.has_permission(actor["id"], permission)
                for permission in permissions
            ):
                return self.assignment_error(403, "forbidden")

            return self.dispatch_assignment(path, token, auth)

        except UserManagementForbidden as exc:
            unauthorized = str(exc) == "Invalid session"
            return self.assignment_error(
                401 if unauthorized else 403,
                "unauthorized" if unauthorized else "forbidden",
            )
        except AssignmentInputError:
            return self.assignment_error(400, "invalid_data")
        except AssignmentConflict:
            return self.assignment_error(409, "assignment_conflict")
        except (psycopg.Error, RuntimeError, ValueError, TypeError, KeyError):
            logging.error("V7.9 assignment service unavailable")
            return self.assignment_error(503, "unavailable")

    def dispatch_assignment(self, path, token, auth):
        data = self.read_json_object()
        if data is None:
            return

        expected = {
            OPTIONS_PATH: set(),
            DETAIL_PATH: {"user_id"},
            ROLE_PATH: {"user_id", "role_code"},
            PROJECT_PATH: {
                "user_id", "project_id", "access_role", "expires_at",
            },
        }[path]
        if set(data) != expected:
            return self.assignment_error(400, "invalid_data")

        if path != OPTIONS_PATH:
            if type(data["user_id"]) is not int or data["user_id"] <= 0:
                return self.assignment_error(400, "invalid_data")

        service = UserAssignmentsV79(auth)

        if path == OPTIONS_PATH:
            result = service.get_options(token)
        elif path == DETAIL_PATH:
            result = service.describe(token, data["user_id"])
        elif path == ROLE_PATH:
            result = service.set_role(
                token, data["user_id"], data["role_code"]
            )
        else:
            expires_at = data["expires_at"]
            if expires_at is not None:
                if not isinstance(expires_at, str):
                    return self.assignment_error(400, "invalid_data")
                if len(expires_at) > 64:
                    return self.assignment_error(400, "invalid_data")
                try:
                    expires_at = datetime.fromisoformat(
                        expires_at.replace("Z", "+00:00")
                    )
                except ValueError:
                    return self.assignment_error(400, "invalid_data")
                if (
                    expires_at.tzinfo is None
                    or expires_at.utcoffset() is None
                ):
                    return self.assignment_error(400, "invalid_data")

            result = service.set_project(
                token,
                data["user_id"],
                data["project_id"],
                data["access_role"],
                expires_at,
            )

        return self.send_json(200, {
            "status": "ok",
            "assignment": result,
        })
