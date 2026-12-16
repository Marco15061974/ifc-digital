-- IFC Digital V6.8 - Sitzungsversion
-- Entwicklungs- und Testumgebung

BEGIN;

ALTER TABLE ifc_users
ADD COLUMN IF NOT EXISTS session_version
BIGINT NOT NULL DEFAULT 0
CHECK (session_version >= 0);

COMMIT;
