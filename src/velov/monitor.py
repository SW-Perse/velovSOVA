"""Compare la dérive des entrées et les erreurs des prédictions rejouées (S6)."""

from __future__ import annotations

import argparse
import os
from collections.abc import Mapping
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pandas as pd
import psycopg2
from sklearn.metrics import mean_absolute_error

from velov.artifacts import sha256_of
from velov.features import FEATURES, RAW_COLUMNS, add_features
from velov.train import load_table

PROJECT_ROOT = Path(__file__).resolve().parents[2]

MONITORING_QUERY = """
    WITH latest_predictions AS (
        SELECT DISTINCT ON (station_id, observed_at)
            id, station_id, observed_at, target_timestamp, capacity, bikes_available,
            temperature, is_raining, predicted_bikes, model_version
        FROM predictions
        WHERE model_version = %s
        ORDER BY station_id, observed_at, created_at DESC, id DESC
    ),
    latest_observations AS (
        SELECT DISTINCT ON (station_id, observed_at)
            station_id, observed_at, bikes_available
        FROM predictions
        ORDER BY station_id, observed_at, created_at DESC, id DESC
    )
    SELECT
        prediction.station_id,
        prediction.observed_at AS timestamp,
        prediction.capacity,
        prediction.bikes_available,
        prediction.temperature,
        prediction.is_raining,
        prediction.predicted_bikes,
        truth.bikes_available AS actual_bikes
    FROM latest_predictions AS prediction
    LEFT JOIN latest_observations AS truth
        ON truth.station_id = prediction.station_id
        AND truth.observed_at = prediction.target_timestamp
    WHERE prediction.observed_at >= %s
        AND prediction.observed_at <= %s
    ORDER BY prediction.observed_at, prediction.station_id
"""


def parse_datetime(value: str) -> datetime:
    """Parse un instant ISO-8601 obligatoirement muni d'un fuseau."""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"Instant ISO-8601 invalide : {value}") from exc
    if parsed.tzinfo is None:
        raise ValueError("L'instant doit inclure un fuseau horaire, par exemple +00:00.")
    return parsed.astimezone(UTC)


def parse_cli_datetime(value: str) -> datetime:
    """Adapte les erreurs de parse_datetime au contrat attendu par argparse."""
    try:
        return parse_datetime(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def fetch_model_metadata(base_url: str, verify: str | bool) -> dict[str, Any]:
    """Lit les métadonnées du modèle effectivement servi par l'API."""
    with httpx.Client(base_url=base_url, verify=verify, timeout=15) as client:
        response = client.get("/v1/model")
        response.raise_for_status()
    metadata = response.json()
    if not isinstance(metadata, dict):
        raise ValueError("GET /v1/model n'a pas retourné un objet JSON de métadonnées.")
    return metadata


def resolve_reference_data(
    metadata: Mapping[str, Any],
    project_root: Path = PROJECT_ROOT,
    override: Path | None = None,
) -> Path:
    """Résout le jeu d'entraînement et vérifie son empreinte si elle est publiée."""
    data_metadata = metadata.get("data")
    data_path = override or (data_metadata.get("path") if isinstance(data_metadata, dict) else None)
    if not data_path:
        raise ValueError(
            "Le modèle ne publie pas data.path; réentraîner depuis le dépôt ou fournir --reference-data."
        )

    path = Path(data_path)
    if not path.is_absolute():
        path = project_root / path
    path = path.resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Jeu d'entraînement introuvable : {path}")

    expected_hash = metadata.get("data_sha256")
    if expected_hash and sha256_of(path) != expected_hash:
        raise ValueError(
            f"L'empreinte du jeu d'entraînement {path} ne correspond pas à data_sha256 du modèle."
        )
    return path


def fetch_replay_observations(
    database_url: str,
    model_version: str,
    since: datetime,
    until: datetime,
) -> pd.DataFrame:
    """Lit les entrées rejouées et joint la vérité observée à l'heure suivante."""
    if since >= until:
        raise ValueError("--since doit être antérieur à --until.")

    with closing(psycopg2.connect(database_url)) as connection, connection, connection.cursor() as cursor:
        cursor.execute(MONITORING_QUERY, (model_version, since, until))
        rows = cursor.fetchall()
        columns = [column.name for column in cursor.description]
    if not rows:
        raise ValueError(
            "Aucune prédiction trouvée dans cette période pour le modèle servi; vérifier le rejeu et les dates."
        )
    return pd.DataFrame.from_records(rows, columns=columns)


def calculate_forecast_metrics(observations: pd.DataFrame) -> dict[str, float | int | None]:
    """Compare la MAE du modèle à la baseline de persistance sur les vérités jointes."""
    scored = observations.dropna(subset=["actual_bikes"])
    if scored.empty:
        raise ValueError(
            "Aucune vérité à t+1 h n'est disponible; rejouer aussi l'observation horaire suivante."
        )

    model_mae = float(mean_absolute_error(scored["actual_bikes"], scored["predicted_bikes"]))
    persistence_mae = float(mean_absolute_error(scored["actual_bikes"], scored["bikes_available"]))
    improvement = (
        (persistence_mae - model_mae) / persistence_mae * 100
        if persistence_mae > 0
        else None
    )
    return {
        "predictions": int(len(observations)),
        "scored_predictions": int(len(scored)),
        "mae_model": model_mae,
        "mae_persistence": persistence_mae,
        "improvement_vs_persistence_percent": improvement,
    }


def write_commentary(
    report_path: Path,
    metadata: Mapping[str, Any],
    since: datetime,
    until: datetime,
    metrics: Mapping[str, float | int | None],
    html_path: Path,
) -> None:
    """Écrit une lecture opérationnelle des métriques et du rapport Evidently."""
    model_mae = float(metrics["mae_model"])
    baseline_mae = float(metrics["mae_persistence"])
    improvement = metrics["improvement_vs_persistence_percent"]
    if improvement is None:
        comparison = "La baseline de persistance a une MAE nulle; le pourcentage d'amélioration n'est pas défini."
    elif improvement > 0:
        comparison = f"Le modèle réduit la MAE de {improvement:.1f} % par rapport à la persistance."
    elif improvement < 0:
        comparison = f"Le modèle augmente la MAE de {abs(improvement):.1f} % par rapport à la persistance."
    else:
        comparison = "Le modèle et la persistance ont la même MAE sur cette fenêtre."

    lines = [
        "# Rapport de surveillance du modèle Vélo'v",
        "",
        f"- Version du modèle : `{metadata.get('model_version', 'inconnue')}`",
        f"- Période des prédictions (UTC) : `{since.isoformat()}` à `{until.isoformat()}`",
        f"- Prédictions dans la fenêtre : {metrics['predictions']}",
        f"- Prédictions comparées à une vérité à t+1 h : {metrics['scored_predictions']}",
        f"- MAE du modèle : {model_mae:.3f} vélo(s)",
        f"- MAE de la persistance : {baseline_mae:.3f} vélo(s)",
        "",
        "## Commentaire",
        "",
        comparison,
        "",
        "La dérive décrit un changement de distribution des features par rapport au jeu d'entraînement; "
        "elle n'établit pas à elle seule une baisse de qualité. Examiner le rapport Evidently et comparer "
        "la MAE à la baseline avant toute décision de réentraînement.",
        "",
        f"Rapport détaillé de dérive : [{html_path.name}]({html_path.name}).",
        "",
    ]
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines), encoding="utf-8")


def generate_drift_report(reference: pd.DataFrame, current: pd.DataFrame, output_path: Path) -> None:
    """Génère le rapport HTML Evidently sur les features partagées avec le modèle."""
    if reference.empty or current.empty:
        raise ValueError("Les jeux de référence et de rejeu doivent contenir des observations.")

    from evidently import Report
    from evidently.presets import DataDriftPreset

    reference_features = add_features(reference[RAW_COLUMNS])[FEATURES]
    current_features = add_features(current[RAW_COLUMNS])[FEATURES]
    report = Report([DataDriftPreset()])
    result = report.run(reference_data=reference_features, current_data=current_features)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    result.save_html(str(output_path))


def monitor(
    base_url: str,
    verify: str | bool,
    database_url: str,
    since: datetime,
    until: datetime,
    output_dir: Path,
    project_root: Path = PROJECT_ROOT,
    reference_data: Path | None = None,
) -> tuple[Path, Path]:
    """Produit le rapport de dérive et le bilan de performance d'une fenêtre rejouée."""
    metadata = fetch_model_metadata(base_url, verify)
    model_version = metadata.get("model_version")
    if not isinstance(model_version, str) or not model_version:
        raise ValueError("Les métadonnées du modèle ne contiennent pas model_version.")

    reference_path = resolve_reference_data(metadata, project_root, reference_data)
    reference = load_table(reference_path)
    observations = fetch_replay_observations(database_url, model_version, since, until)
    metrics = calculate_forecast_metrics(observations)

    drift_path = output_dir / "drift-report.html"
    summary_path = output_dir / "monitor-summary.md"
    generate_drift_report(reference, observations, drift_path)
    write_commentary(summary_path, metadata, since, until, metrics, drift_path)
    print(
        f"Modèle {model_version}: MAE {metrics['mae_model']:.3f} vs persistance "
        f"{metrics['mae_persistence']:.3f} ({metrics['scored_predictions']} comparaisons)."
    )
    print(f"Rapports : {drift_path} et {summary_path}")
    return drift_path, summary_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Surveille la dérive et l'erreur du modèle Vélo'v.")
    parser.add_argument("--url", required=True, help="URL de l'API, par exemple https://10.97.0.138")
    parser.add_argument(
        "--since",
        required=True,
        type=parse_cli_datetime,
        help="Début inclusif en ISO-8601 avec fuseau",
    )
    parser.add_argument(
        "--until",
        required=True,
        type=parse_cli_datetime,
        help="Fin inclusive en ISO-8601 avec fuseau",
    )
    parser.add_argument("--cacert", type=Path, help="Certificat auto-signé à faire confiance")
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL"))
    parser.add_argument("--reference-data", type=Path, help="Remplace data.path; le SHA-256 doit correspondre")
    parser.add_argument("--output-dir", type=Path, default=Path("evidence/s6-monitoring"))
    args = parser.parse_args()

    if not args.database_url:
        parser.error("--database-url ou DATABASE_URL est requis.")
    verify: str | bool = str(args.cacert) if args.cacert else True
    monitor(
        args.url,
        verify,
        args.database_url,
        args.since,
        args.until,
        args.output_dir,
        reference_data=args.reference_data,
    )


if __name__ == "__main__":
    main()
