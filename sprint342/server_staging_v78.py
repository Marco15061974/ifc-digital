"""V7.8 invitation API. Explicit test mode only."""
import logging
import os
from urllib.parse import urlsplit

import psycopg

from sprint342 import server_staging_v77 as v77
from sprint342 import server_staging_v69 as v69
from sprint342.user_management_service import UserManagementForbidden
from sprint342.user_invitations_v78 import (
    UserInvitationsV78, InvitationUnavailable, InvitationPasswordError,
)


ISSUE_PATH = "/api/v1/users/invitations"
ACCEPT_PATH = "/api/v1/invitations/accept"


class Handler(v77.Handler):
    def log_request(self, code="-", size="-"):
        if urlsplit(self.path).path in (ISSUE_PATH, ACCEPT_PATH):
            self.log_message("Invitation request: %s", str(code))
            return
        return super().log_request(code, size)

    def invitation_error(self, status, code):
        return self.send_json(status, {
            "status": "error",
            "code": code,
            "message": "Invitation request not completed",
        })

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in (ISSUE_PATH, ACCEPT_PATH):
            return super().do_POST()
        return self.handle_invitation(path == ISSUE_PATH)

    def handle_invitation(self, issue):
        if os.environ.get("IFC_V78_INVITATIONS_TEST_ONLY") != "1":
            return self.invitation_error(404, "unavailable")

        origin = self.headers.get("Origin")
        host = self.headers.get("Host", "")
        if origin is not None and origin not in (
                "http://" + host, "https://" + host):
            return self.invitation_error(403, "forbidden_origin")

        content_type = self.headers.get("Content-Type", "")
        if content_type.split(";")[0].strip().lower() != "application/json":
            return self.invitation_error(415, "json_required")

        token = self.bearer()
        if issue and not token:
            return self.invitation_error(401, "unauthorized")

        try:
            auth = v69.authentication_service()
            if issue:
                actor = auth.authenticate(token)
                if actor is None:
                    return self.invitation_error(401, "unauthorized")
                if not auth.has_permission(actor["id"], "users.manage"):
                    return self.invitation_error(403, "forbidden")

            data = self.read_json_object()
            if data is None:
                return

            expected = {"user_id"} if issue else {
                "invitation_token", "password",
            }
            if set(data) != expected:
                return self.invitation_error(400, "invalid_data")
            if issue and (
                    type(data["user_id"]) is not int or data["user_id"] <= 0):
                return self.invitation_error(400, "invalid_data")

            service = UserInvitationsV78(auth)
            if issue:
                result = service.issue(token, data["user_id"])
                return self.send_json(201, {
                    "status": "created",
                    "invitation": {
                        "id": result["id"],
                        "user_id": result["user_id"],
                        "invitation_token": result["invitation_token"],
                        "expires_at": result["expires_at"],
                    },
                })

            result = service.accept(
                data["invitation_token"], data["password"])
            return self.send_json(200, {
                "status": "ok",
                "user": {
                    "id": result["user_id"],
                    "active": False,
                    "approval_required": True,
                },
            })

        except UserManagementForbidden as exc:
            unauthorized = str(exc) == "Invalid session"
            return self.invitation_error(
                401 if unauthorized else 403,
                "unauthorized" if unauthorized else "forbidden",
            )
        except InvitationPasswordError:
            return self.invitation_error(400, "password_policy")
        except InvitationUnavailable:
            return self.invitation_error(
                409 if issue else 400, "invitation_unavailable")
        except (psycopg.Error, RuntimeError, ValueError, TypeError, KeyError):
            logging.error("V7.8 invitation service unavailable")
            return self.invitation_error(503, "unavailable")
