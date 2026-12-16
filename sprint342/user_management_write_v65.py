"""IFC Digital V6.5 - Benutzeranlage.
Nur Entwicklungs- und Testumgebung.
"""

import re
from psycopg.errors import UniqueViolation
from sprint342.user_management_service import UserManagementForbidden


class UserManagementInputError(ValueError):
    pass


class UserManagementConflictError(ValueError):
    pass


class UserManagementWriteV65:
    def __init__(self, authentication_service):
        self.auth = authentication_service

    def create_inactive_user(self, token, email, display_name):
        actor = self.auth.authenticate(token)

        if actor is None:
            raise UserManagementForbidden("Invalid session")

        if not self.auth.has_permission(actor["id"], "users.manage"):
            raise UserManagementForbidden("Access denied")

        if not isinstance(email, str):
            raise UserManagementInputError("Invalid email")

        email = email.strip().lower()
        if len(email) > 254 or not re.fullmatch(
            r"[^@\s]+@[^@\s]+\.[^@\s]+", email
        ):
            raise UserManagementInputError("Invalid email")

        if not isinstance(display_name, str):
            raise UserManagementInputError("Invalid name")

        display_name = display_name.strip()
        if not 1 <= len(display_name) <= 120:
            raise UserManagementInputError("Invalid name")

        try:
            with self.auth.connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO ifc_users
                        (email, display_name, password_hash,
                         account_type, active)
                        VALUES (%s, %s, NULL, 'internal', FALSE)
                        RETURNING id
                        """,
                        (email, display_name),
                    )
                    new_id = cur.fetchone()[0]

                    cur.execute(
                        """
                        INSERT INTO ifc_access_audit
                        (actor_user_id, target_user_id, action)
                        VALUES (%s, %s, %s)
                        """,
                        (actor["id"], new_id, "user.created_v65"),
                    )
        except UniqueViolation as exc:
            raise UserManagementConflictError(
                "Email already exists"
            ) from exc

        return {
            "id": new_id,
            "email": email,
            "display_name": display_name,
            "active": False,
            "roles": [],
        }
