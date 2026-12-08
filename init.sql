CREATE TABLE IF NOT EXISTS predictions (
    id SERIAL PRIMARY KEY,
    station_id INT NOT NULL,
    observed_at TIMESTAMPTZ NOT NULL,
    target_timestamp TIMESTAMPTZ NOT NULL,
    capacity INT NOT NULL,
    bikes_available INT NOT NULL,
    temperature FLOAT NOT NULL,
    is_raining BOOLEAN NOT NULL,
    predicted_bikes FLOAT NOT NULL,
    model_version VARCHAR(50) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_predictions_station_observed
    ON predictions (station_id, observed_at);