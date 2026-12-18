"""IFC Digital V6.8 - Versionierte Sitzungen.
Nur Entwicklungs- und Testumgebung.
"""

import json

from auth import (
    create_session,
    verify_session,
    _encode,
    _sign,
)


def create_session_v68(
    user_id, secret, session_version,
    ttl_seconds=3600
):
    if (
        type(session_version) is not int
        or session_version < 0
        or session_version > 9223372036854775807
    ):
        raise ValueError("Invalid session version")

    token = create_session(
        user_id, secret, ttl_seconds=ttl_seconds
    )

    claims = verify_session(token, secret)
    if claims is None:
        raise ValueError("Invalid base session")

    claims["sv"] = session_version

    body = _encode(
        json.dumps(
            claims,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    )

    signature = _encode(_sign(body, secret))
    return body + "." + signature


def verify_session_v68(token, secret):
    claims = verify_session(token, secret)

    if claims is None:
        return None

    version = claims.get("sv")

    if (
        type(version) is not int
        or version < 0
        or version > 9223372036854775807
    ):
        return None

    return claims
