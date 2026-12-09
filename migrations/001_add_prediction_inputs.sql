ALTER TABLE predictions
    ADD COLUMN IF NOT EXISTS observed_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS capacity INT,
    ADD COLUMN IF NOT EXISTS bikes_available INT,
    ADD COLUMN IF NOT EXISTS temperature FLOAT,
    ADD COLUMN IF NOT EXISTS is_raining BOOLEAN;

CREATE INDEX IF NOT EXISTS idx_predictions_station_observed
    ON predictions (station_id, observed_at);
