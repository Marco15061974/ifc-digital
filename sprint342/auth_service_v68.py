"""IFC Digital V6.8 - Versionierte Anmeldung.
Nur Entwicklungs- und Testumgebung.
"""

from auth_service import AuthenticationError
from sprint342.auth_service_v5 import AuthenticationServiceV5
from sprint342.session_tokens_v68 import (
    create_session_v68,
    verify_session_v68,
)


class AuthenticationServiceV68(AuthenticationServiceV5):

    def login(self, email, password):
        result = super().login(email, password)
        user_id = result["user"]["id"]

        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT session_version
                FROM ifc_users
                WHERE id = %s AND active = TRUE
                """,
                (user_id,),
            ).fetchone()

        if row is None:
            raise AuthenticationError("Invalid credentials")

        result["token"] = create_session_v68(
            user_id,
            self.session_secret,
            row[0],
            ttl_seconds=result["expires_in"],
        )

        return result

    def authenticate(self, token):
        claims = verify_session_v68(
            token, self.session_secret
        )

        if claims is None:
            return None

        user = super().authenticate(token)

        if user is None:
            return None

        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT session_version
                FROM ifc_users
                WHERE id = %s AND active = TRUE
                """,
                (user["id"],),
            ).fetchone()

        if row is None:
            return None

        if row[0] != claims["sv"]:
            return None

        return user

    def logout(self, token):
        if self.authenticate(token) is None:
            return False

        return super().logout(token)
