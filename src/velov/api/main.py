"""API de serving du modèle Vélo'v.

TP1, partie 3 : exposez le modèle. Mode : IA déclarée autorisée pour cette partie.

Endpoints attendus (niveaux du TP1 : Must, Should, Stretch) :
    POST /v1/predict        [Must]    une prédiction
    GET  /health            [Should]  liveness : le process répond (ne dépend pas du modèle)
    GET  /ready             [Should]  readiness : 200 si le modèle est chargé, 503 sinon
    GET  /v1/model, POST /v1/predict/batch   [Stretch]

Lancement :
    uvicorn velov.api.main:app --reload
"""

from __future__ import annotations

import json
import logging
import math
import os
import time
from collections.abc import Sequence
from contextlib import asynccontextmanager, closing
from pathlib import Path

import joblib
import pandas as pd
import psycopg2
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from prometheus_client import Gauge
from prometheus_fastapi_instrumentator import Instrumentator

from velov.api.schemas import (
    BatchPredictionRequest,
    BatchPredictionResponse,
    PredictionRequest,
    PredictionResponse,
)
from velov.api.security import require_key
from velov.artifacts import METADATA_FILENAME, sha256_of
from velov.features import FEATURES, add_features

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger("velov.api")

STATE: dict = {"model": None, "metadata": None}
# Une série par version de modèle servie ; la valeur est toujours 1, l'information est dans le label.
MODEL_INFO = Gauge("velov_model_info", "Modèle servi", ["model_version"])

INSERT_PREDICTION = """
    INSERT INTO predictions (
        station_id, observed_at, target_timestamp, capacity, bikes_available,
        temperature, is_raining, predicted_bikes, model_version
    )
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
"""


def save_predictions(
    requests: Sequence[PredictionRequest],
    predictions: Sequence[PredictionResponse],
) -> None:
    """Journalise les entrées reçues et les prédictions rendues dans PostgreSQL."""
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        logger.warning("DATABASE_URL not found, skipping DB insert.")
        return

    rows = [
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
        for request, prediction in zip(requests, predictions, strict=True)
    ]
    try:
        with closing(psycopg2.connect(db_url)) as conn, conn, conn.cursor() as cur:
            cur.executemany(INSERT_PREDICTION, rows)
    except psycopg2.Error:
        logger.exception("Failed to store prediction in database.")
        raise


def load_model(model_dir: Path) -> tuple[object, dict]:
    """Fourni : charge le modèle APRÈS avoir vérifié son empreinte SHA-256."""
    metadata_path = model_dir / METADATA_FILENAME
    if not metadata_path.exists():
        raise FileNotFoundError(f"{metadata_path} introuvable")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    model_path = model_dir / metadata["artifact"]["file"]
    if sha256_of(model_path) != metadata["artifact"]["sha256"]:
        raise RuntimeError(f"Empreinte invalide pour {model_path}")
    return joblib.load(model_path), metadata


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Fourni : exécuté une fois au démarrage (avant yield) et à l'arrêt (après yield)."""
    model_dir = Path(os.getenv("MODEL_DIR", "models"))
    try:
        STATE["model"], STATE["metadata"] = load_model(model_dir)
        logger.info("Modèle %s chargé", STATE["metadata"]["model_version"])
        MODEL_INFO.labels(model_version=STATE["metadata"]["model_version"]).set(1)
    except Exception:
        logger.exception("Échec du chargement du modèle depuis %s", model_dir)
    yield
    STATE.update(model=None, metadata=None)


app = FastAPI(title="Vélo'v availability API", version="1.0.0", lifespan=lifespan)


def _json_safe_validation_details(value: object) -> object:
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {key: _json_safe_validation_details(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_safe_validation_details(item) for item in value]
    return value


@app.exception_handler(RequestValidationError)
async def request_validation_exception_handler(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:
    details = _json_safe_validation_details(jsonable_encoder(exc.errors()))
    return JSONResponse(status_code=422, content={"detail": details})


Instrumentator(excluded_handlers=["/metrics"]).instrument(
    app,
    latency_lowr_buckets=(0.01, 0.025, 0.05, 0.1, 0.2, 0.5, 1),
).expose(app, include_in_schema=False)


# TODO 5 [Should] : GET /health -> {"status": "ok"}
@app.get("/health")
def health() -> dict[str, str]:
    """Liveness probe : indique simplement que le processus web tourne."""
    return {"status": "ok"}

# TODO 6 [Should] : GET /ready -> 200 + version du modèle si chargé, sinon HTTPException 503
@app.get("/ready")
def ready() -> dict[str, str]:
    """Readiness probe : 200 si le modèle est prêt à servir, 503 sinon."""
    if STATE["model"] is None or STATE["metadata"] is None:
        raise HTTPException(
            status_code=503,
            detail="Modèle non chargé",
        )
    return {
        "status": "ready",
        "model_version": STATE["metadata"]["model_version"],
    }


@app.get("/v1/model", dependencies=[Depends(require_key)])
def model_info() -> dict[str, object]:
    """Retourne les métadonnées du modèle servi."""
    if STATE["metadata"] is None:
        raise HTTPException(status_code=503, detail="Modele non charge")
    return STATE["metadata"]


def _predict(
    requests: Sequence[PredictionRequest],
    model: object,
    model_version: str,
) -> tuple[list[PredictionResponse], dict[str, float]]:
    """Execute la preparation des features et l'inference sans reseau ni base."""
    started_at = time.perf_counter()

    features_started_at = time.perf_counter()
    df = pd.DataFrame([request.model_dump() for request in requests])
    df_features = add_features(df)
    X = df_features[FEATURES]
    features_ms = (time.perf_counter() - features_started_at) * 1000

    inference_started_at = time.perf_counter()
    predictions = model.predict(X)
    inference_ms = (time.perf_counter() - inference_started_at) * 1000

    postprocessing_started_at = time.perf_counter()
    responses = []
    for request, prediction in zip(requests, predictions, strict=True):
        prediction_bounded = max(0.0, min(float(prediction), float(request.capacity)))
        responses.append(
            PredictionResponse(
                station_id=request.station_id,
                target_timestamp=request.timestamp + pd.Timedelta(hours=1),
                predicted_bikes=prediction_bounded,
                model_version=model_version,
            )
        )
    postprocessing_ms = (time.perf_counter() - postprocessing_started_at) * 1000

    return responses, {
        "features_ms": features_ms,
        "inference_ms": inference_ms,
        "postprocessing_ms": postprocessing_ms,
        "total_ms": (time.perf_counter() - started_at) * 1000,
    }


# TODO 7 [Must] : POST /v1/predict
#   - entree : PredictionRequest ; sortie : PredictionResponse
#   - construire les features, predire et borner entre 0 et capacity
#   - target_timestamp = timestamp + 1 h
#   - 503 si le modele n'est pas charge
@app.post(
    "/v1/predict",
    response_model=PredictionResponse,
    dependencies=[Depends(require_key)],
)
def predict(request: PredictionRequest, response: Response) -> PredictionResponse:
    """Sert une prediction et expose le temps total de traitement de l'API."""
    if STATE["model"] is None or STATE["metadata"] is None:
        raise HTTPException(status_code=503, detail="Modele non charge")

    started_at = time.perf_counter()
    predictions, timings = _predict(
        [request],
        STATE["model"],
        STATE["metadata"]["model_version"],
    )

    database_started_at = time.perf_counter()
    prediction = predictions[0]
    save_predictions([request], [prediction])
    database_ms = (time.perf_counter() - database_started_at) * 1000
    total_ms = (time.perf_counter() - started_at) * 1000

    response.headers["X-Process-Time-Ms"] = f"{total_ms:.3f}"
    logger.debug(
        "Temps prediction: total=%.3f ms features=%.3f ms inference=%.3f ms "
        "postprocessing=%.3f ms base=%.3f ms",
        total_ms,
        timings["features_ms"],
        timings["inference_ms"],
        timings["postprocessing_ms"],
        database_ms,
    )
    return prediction


@app.post(
    "/v1/predict/batch",
    response_model=BatchPredictionResponse,
    dependencies=[Depends(require_key)],
)
def predict_batch(batch: BatchPredictionRequest) -> BatchPredictionResponse:
    """Prédit jusqu'à 1000 observations et les journalise dans une transaction."""
    if STATE["model"] is None or STATE["metadata"] is None:
        raise HTTPException(status_code=503, detail="Modele non charge")

    predictions, _ = _predict(
        batch.items,
        STATE["model"],
        STATE["metadata"]["model_version"],
    )
    save_predictions(batch.items, predictions)
    return BatchPredictionResponse(predictions=predictions)


# IA utilisée :
# Gemini pour la gestion des codes d'erreurs (import HTTPException) et pour la correction du format output
