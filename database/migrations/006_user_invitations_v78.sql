-- IFC Digital V7.8: Einladungen / Testumgebung
BEGIN;
CREATE TABLE ifc_user_invitations (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES ifc_users(id) ON DELETE CASCADE,
    issued_by BIGINT NOT NULL REFERENCES ifc_users(id),
    email TEXT NOT NULL,
    session_version BIGINT NOT NULL CHECK (session_version >= 0),
    token_digest TEXT NOT NULL UNIQUE
        CHECK (token_digest ~ '^[0-9a-f]{64}$'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    expires_at TIMESTAMPTZ NOT NULL,
    consumed_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ,
    CHECK (expires_at > created_at),
    CHECK (NOT (consumed_at IS NOT NULL AND revoked_at IS NOT NULL))
);
CREATE UNIQUE INDEX ifc_user_invitations_pending
    ON ifc_user_invitations(user_id)
    WHERE consumed_at IS NULL AND revoked_at IS NULL;
COMMIT;
