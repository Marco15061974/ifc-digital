"""IFC Digital V6.6 - Benutzer bearbeiten.
Nur Entwicklungs- und Testumgebung.
"""

from sprint342.user_management_service import (
    UserManagementForbidden,
)


class UserManagementUpdateError(ValueError):
    pass


class UserManagementNotFound(LookupError):
    pass


class UserManagementWriteV66:
    def __init__(self, authentication_service):
        self.auth = authentication_service

    def rename_internal_user(self, token, user_id, new_name):
        actor = self.auth.authenticate(token)

        if actor is None:
            raise UserManagementForbidden("Invalid session")

        if not self.auth.has_permission(
            actor["id"], "users.manage"
        ):
            raise UserManagementForbidden("Access denied")

        if type(user_id) is not int or user_id <= 0:
            raise UserManagementUpdateError("Invalid user ID")

        if not isinstance(new_name, str):
            raise UserManagementUpdateError("Invalid name")

        new_name = new_name.strip()
        if not 1 <= len(new_name) <= 120:
            raise UserManagementUpdateError("Invalid name")

        with self.auth.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE ifc_users
                    SET display_name = %s,
                        updated_at = NOW()
                    WHERE id = %s
                      AND account_type = 'internal'
                    RETURNING id, email, active
                    """,
                    (new_name, user_id),
                )

                row = cur.fetchone()
                if row is None:
                    raise UserManagementNotFound(
                        "Internal user not found"
                    )

                cur.execute(
                    """
                    INSERT INTO ifc_access_audit
                    (actor_user_id, target_user_id, action)
                    VALUES (%s, %s, %s)
                    """,
                    (
                        actor["id"],
                        user_id,
                        "user.renamed_v66",
                    ),
                )

        return {
            "id": row[0],
            "email": row[1],
            "display_name": new_name,
            "active": row[2],
        }
