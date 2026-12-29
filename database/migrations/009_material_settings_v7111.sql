-- IFC Digital V7.11.1: persistent material planning settings.
-- Apply only through the selected development/test setup.

BEGIN;

CREATE TABLE ifc_material_settings (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id TEXT NOT NULL
        CHECK (length(trim(project_id)) BETWEEN 1 AND 120),
    film_name TEXT NOT NULL
        CHECK (length(trim(film_name)) BETWEEN 1 AND 160),
    mounting_side TEXT NOT NULL
        CHECK (mounting_side IN ('inside', 'outside')),
    roll_width_mm INTEGER NOT NULL
        CHECK (roll_width_mm IN (915, 1520, 1810)),
    roll_length_mm INTEGER NOT NULL
        CHECK (roll_length_mm BETWEEN 1 AND 1000000),
    allowance_mm INTEGER NOT NULL
        CHECK (allowance_mm BETWEEN 0 AND 100),
    orientation_state JSONB NOT NULL
        CHECK (jsonb_typeof(orientation_state) = 'object'),
    version BIGINT NOT NULL DEFAULT 1 CHECK (version > 0),
    updated_by BIGINT NOT NULL REFERENCES ifc_users(id),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (project_id, film_name, mounting_side)
);

CREATE TABLE ifc_material_settings_history (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    settings_id BIGINT NOT NULL REFERENCES ifc_material_settings(id),
    version BIGINT NOT NULL CHECK (version > 0),
    snapshot JSONB NOT NULL CHECK (jsonb_typeof(snapshot) = 'object'),
    actor_user_id BIGINT NOT NULL REFERENCES ifc_users(id),
    changed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (settings_id, version)
);

CREATE TRIGGER ifc_material_settings_history_immutable
BEFORE UPDATE OR DELETE ON ifc_material_settings_history
FOR EACH ROW EXECUTE FUNCTION ifc_measurement_history_protect();

COMMIT;
