-- IFC Digital V7.10.1: stored measurements and change history.
-- Apply only to the explicitly selected development/test database.

BEGIN;

CREATE TABLE ifc_measurements (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id TEXT NOT NULL
        CHECK (length(trim(project_id)) BETWEEN 1 AND 120),
    window_ref TEXT NOT NULL
        CHECK (length(trim(window_ref)) BETWEEN 1 AND 80),
    location_label TEXT NOT NULL DEFAULT ''
        CHECK (length(location_label) <= 240),
    width_mm INTEGER NOT NULL CHECK (width_mm BETWEEN 1 AND 100000),
    height_mm INTEGER NOT NULL CHECK (height_mm BETWEEN 1 AND 100000),
    quantity INTEGER NOT NULL CHECK (quantity BETWEEN 1 AND 10000),
    version BIGINT NOT NULL DEFAULT 1 CHECK (version > 0),
    created_by BIGINT NOT NULL REFERENCES ifc_users(id),
    updated_by BIGINT NOT NULL REFERENCES ifc_users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (project_id, window_ref)
);

CREATE TABLE ifc_measurement_history (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    measurement_id BIGINT NOT NULL REFERENCES ifc_measurements(id),
    version BIGINT NOT NULL CHECK (version > 0),
    action TEXT NOT NULL CHECK (action IN ('created', 'corrected')),
    before_state JSONB,
    after_state JSONB NOT NULL
        CHECK (jsonb_typeof(after_state) = 'object'),
    reason TEXT NOT NULL
        CHECK (length(trim(reason)) BETWEEN 3 AND 500),
    actor_user_id BIGINT NOT NULL REFERENCES ifc_users(id),
    changed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (measurement_id, version),
    CHECK (
        (action = 'created' AND version = 1 AND before_state IS NULL)
        OR
        (action = 'corrected' AND version > 1
            AND before_state IS NOT NULL
            AND jsonb_typeof(before_state) = 'object')
    )
);

CREATE INDEX idx_ifc_measurements_project
    ON ifc_measurements(project_id, id);

CREATE INDEX idx_ifc_measurement_history_lookup
    ON ifc_measurement_history(measurement_id, version);


CREATE FUNCTION ifc_measurement_history_protect()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION
        'Measurement history entries cannot be changed or deleted'
        USING ERRCODE = '55000';
END;
$$;

CREATE TRIGGER ifc_measurement_history_immutable
BEFORE UPDATE OR DELETE ON ifc_measurement_history
FOR EACH ROW EXECUTE FUNCTION ifc_measurement_history_protect();

ALTER TABLE ifc_measurement_history
ADD CONSTRAINT ifc_measurement_history_changed
CHECK (
    action = 'created'
    OR before_state IS DISTINCT FROM after_state
);

COMMIT;
