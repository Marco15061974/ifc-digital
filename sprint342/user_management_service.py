
"""IFC Digital - User Management Service.

Sprint 342 - V6.1.
Read-only user administration.
Development only. Not production ready.
"""


class UserManagementForbidden(PermissionError):
    """Raised when user management access is denied."""


class UserManagementService:
    """Protected read-only access to user accounts."""

    def __init__(self, authentication_service):
        self.auth = authentication_service

    def list_users(self, token):
        """Return safe user information for authorized users."""

        actor = self.auth.authenticate(token)

        if actor is None:
            raise UserManagementForbidden(
                "Invalid session"
            )

        if not self.auth.has_permission(
            actor["id"], "users.manage"
        ):
            raise UserManagementForbidden(
                "User management access denied"
            )

        with self.auth.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT
                        u.id,
                        u.email,
                        u.display_name,
                        u.account_type,
                        u.active,
                        COALESCE(
                            array_agg(
                                DISTINCT r.code
                                ORDER BY r.code
                            ) FILTER (
                                WHERE r.code IS NOT NULL
                            ),
                            ARRAY[]::text[]
                        ) AS roles
                    FROM ifc_users u
                    LEFT JOIN ifc_user_roles ur
                        ON ur.user_id = u.id
                    LEFT JOIN ifc_roles r
                        ON r.id = ur.role_id
                        AND r.active = TRUE
                    GROUP BY
                        u.id,
                        u.email,
                        u.display_name,
                        u.account_type,
                        u.active
                    ORDER BY
                        lower(u.display_name),
                        u.id
                    """
                )

                rows = cursor.fetchall()

        return [
            {
                "id": row[0],
                "email": row[1],
                "display_name": row[2],
                "account_type": row[3],
                "active": row[4],
                "roles": row[5],
            }
            for row in rows
        ]
