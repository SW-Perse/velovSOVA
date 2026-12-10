"""Tests de l'API. Les fixtures (client, valid_payload, model_dir) sont dans conftest.py.

TODO 8 [Must] : faire passer les deux tests ci-dessous (une prédiction valide, une entrée invalide). ✓
TODO 9 [Should] : en ajouter d'autres, par exemple :
  - /health renvoie 200 et /ready 503 quand MODEL_DIR pointe vers un dossier vide 
  - un champ inconnu renvoie 422 ✓
  - un timestamp sans fuseau ("2026-10-06T08:00:00") renvoie 422 ✓
  - la prédiction est comprise entre 0 et capacity ✓
  - (Stretch) une station jamais vue à l'entraînement ne fait pas planter l'API
"""

import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from velov.api.main import app, save_predictions
from velov.api.schemas import PredictionRequest, PredictionResponse


def test_predict_valid(client, valid_payload):
    r = client.post("/v1/predict", json=valid_payload)
    assert r.status_code == 200
    assert float(r.headers["X-Process-Time-Ms"]) >= 0
    # 8 h à Lyon (+02:00) + 1 h = 7 h UTC, quel que soit le fuseau dans lequel l'API répond
    target = datetime.fromisoformat(r.json()["target_timestamp"])
    assert target == datetime(2026, 10, 6, 7, tzinfo=UTC)


def test_prediction_requires_api_key(client, valid_payload):
    response = client.post("/v1/predict", json=valid_payload)
    assert response.status_code == 200

    client.headers.pop("X-API-Key")
    response = client.post("/v1/predict", json=valid_payload)
    assert response.status_code == 401
    assert client.get("/v1/model").status_code == 401

    client.headers["X-API-Key"] = "test-api-key"
    response = client.post(
        "/v1/predict",
        json=valid_payload,
        headers={"X-API-Key": "wrong-api-key"},
    )
    assert response.status_code == 401


def test_prediction_health_endpoints_remain_public(client, valid_payload):
    client.headers.pop("X-API-Key")
    health = client.get("/health")
    ready = client.get("/ready")
    assert health.status_code == 200
    assert ready.status_code == 200


def test_batch_prediction_requires_api_key(client, valid_payload):
    client.headers.pop("X-API-Key")
    response = client.post(
        "/v1/predict/batch",
        json={"items": [valid_payload]},
    )
    assert response.status_code == 401


def test_predict_rejects_bikes_above_capacity(client, valid_payload):
    r = client.post("/v1/predict", json={**valid_payload, "bikes_available": 25})
    assert r.status_code == 422


@pytest.mark.parametrize("temperature", [float("nan"), float("inf"), float("-inf")])
def test_predict_rejects_non_finite_temperature(client, valid_payload, temperature):
    payload = {**valid_payload, "temperature": temperature}
    response = client.post(
        "/v1/predict",
        content=json.dumps(payload, allow_nan=True),
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 422
    error = response.json()["detail"][0]
    assert error["loc"] == ["body", "temperature"]
    assert error["input"] == str(temperature)


def test_health_ok(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}

def test_ready_ok(client):
    r = client.get("/ready")
    assert r.status_code == 200
    assert r.json()["status"] == "ready"
    assert "model_version" in r.json()

def test_ready_returns_503(tmp_path, monkeypatch):
    monkeypatch.setenv("MODEL_DIR", str(tmp_path))
    with TestClient(app) as c:
        r = c.get("/ready")
        assert r.status_code == 503


def test_model_info_returns_metadata(client):
    r = client.get("/v1/model")
    assert r.status_code == 200
    assert r.json()["model_version"] == "0.0.0-test"
    assert r.json()["data"]["path"] is None


def test_model_info_returns_503(tmp_path, monkeypatch):
    monkeypatch.setenv("MODEL_DIR", str(tmp_path))
    monkeypatch.setenv("API_KEY", "test-api-key")
    with TestClient(app, headers={"X-API-Key": "test-api-key"}) as c:
        r = c.get("/v1/model")
        assert r.status_code == 503


def test_metrics_exposes_model_and_slo_bucket(client):
    client.get("/health")
    metrics = client.get("/metrics").text
    assert 'velov_model_info{model_version="0.0.0-test"} 1.0' in metrics
    assert 'le="0.2"' in metrics
    assert 'handler="/metrics"' not in metrics


def test_predict_batch(client, valid_payload):
    payload = {"items": [valid_payload, {**valid_payload, "station_id": 3}]}
    r = client.post("/v1/predict/batch", json=payload)
    assert r.status_code == 200
    assert len(r.json()["predictions"]) == 2
    assert {prediction["station_id"] for prediction in r.json()["predictions"]} == {2, 3}


def test_save_predictions_persists_inputs_and_closes_connection(monkeypatch, valid_payload):
    from velov.api import main

    class FakeCursor:
        def __init__(self):
            self.query = None
            self.rows = None

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def executemany(self, query, rows):
            self.query = query
            self.rows = list(rows)

    class FakeConnection:
        def __init__(self):
            self.cursor_instance = FakeCursor()
            self.closed = False
            self.committed = False

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            self.committed = exc_type is None
            return False

        def cursor(self):
            return self.cursor_instance

        def close(self):
            self.closed = True

    request = PredictionRequest.model_validate(valid_payload)
    prediction = PredictionResponse(
        station_id=request.station_id,
        target_timestamp=request.timestamp + timedelta(hours=1),
        predicted_bikes=10.0,
        model_version="test",
    )
    connection = FakeConnection()
    monkeypatch.setenv("DATABASE_URL", "postgresql://test")
    monkeypatch.setattr(main.psycopg2, "connect", lambda _: connection)

    save_predictions([request], [prediction])

    assert "observed_at" in connection.cursor_instance.query
    assert connection.cursor_instance.rows == [
        (
            request.station_id,
            request.timestamp,
            prediction.target_timestamp,
            request.capacity,
            request.bikes_available,
            request.temperature,
            request.is_raining,
            prediction.predicted_bikes,
            prediction.model_version,
        )
    ]
    assert connection.committed
    assert connection.closed


# Un champ inconnu renvoie 422 (grâce à extra="forbid")
def test_predict_rejects_unknown_field(client, valid_payload):
    payload_with_extra = {**valid_payload, "extra_field": "valeur_inattendue"}
    r = client.post("/v1/predict", json=payload_with_extra)
    assert r.status_code == 422


# Un timestamp sans fuseau horaire renvoie 422 (AwareDatetime)
def test_predict_rejects_naive_timestamp(client, valid_payload):
    payload_naive_time = {**valid_payload, "timestamp": "2026-10-06T08:00:00"}
    r = client.post("/v1/predict", json=payload_naive_time)
    assert r.status_code == 422


# La prédiction est strictement bornée entre 0 et capacity
def test_predict_bounds_between_zero_and_capacity(client, valid_payload):
    r = client.post("/v1/predict", json=valid_payload)
    assert r.status_code == 200
    pred = r.json()["predicted_bikes"]
    assert 0.0 <= pred <= float(valid_payload["capacity"])


# (Stretch) une station jamais vue à l'entraînement ne fait pas planter l'API
def test_predict_unseen_station_does_not_crash(client, valid_payload):
    # On prend un ID arbitrairement très grand qui n'existe pas dans le jeu d'entraînement
    payload_unseen_station = {**valid_payload, "station_id": 999_999}
    
    r = client.post("/v1/predict", json=payload_unseen_station)
    
    # L'API doit répondre 200 avec une prédiction valide
    assert r.status_code == 200
    data = r.json()
    assert "predicted_bikes" in data
    assert 0.0 <= data["predicted_bikes"] <= float(payload_unseen_station["capacity"])