from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd
import pytest

from velov.monitor import (
    calculate_forecast_metrics,
    fetch_replay_observations,
    parse_cli_datetime,
    parse_datetime,
    resolve_reference_data,
    write_commentary,
)


def test_calculate_forecast_metrics_compares_model_to_persistence() -> None:
    observations = pd.DataFrame(
        {
            "actual_bikes": [11.0, 9.0, None],
            "predicted_bikes": [10.0, 10.0, 8.0],
            "bikes_available": [8.0, 12.0, 6.0],
        }
    )

    metrics = calculate_forecast_metrics(observations)

    assert metrics == {
        "predictions": 3,
        "scored_predictions": 2,
        "mae_model": 1.0,
        "mae_persistence": 3.0,
        "improvement_vs_persistence_percent": pytest.approx(66.6667, rel=1e-4),
    }


def test_calculate_forecast_metrics_requires_next_hour_truth() -> None:
    observations = pd.DataFrame(
        {"actual_bikes": [None], "predicted_bikes": [10.0], "bikes_available": [9.0]}
    )

    with pytest.raises(ValueError, match="vérité à t\\+1 h"):
        calculate_forecast_metrics(observations)


def test_parse_datetime_requires_timezone() -> None:
    assert parse_datetime("2026-12-07T10:00:00+01:00") == datetime(2026, 12, 7, 9, tzinfo=UTC)
    with pytest.raises(ValueError, match="fuseau horaire"):
        parse_datetime("2026-12-07T10:00:00")
    with pytest.raises(ValueError, match="ISO-8601 invalide"):
        parse_datetime("not-a-date")


def test_parse_cli_datetime_converts_invalid_input_to_argparse_error() -> None:
    import argparse

    with pytest.raises(argparse.ArgumentTypeError, match="fuseau horaire"):
        parse_cli_datetime("2026-12-07T10:00:00")


def test_resolve_reference_data_checks_model_hash(tmp_path) -> None:
    from velov.artifacts import sha256_of

    dataset = tmp_path / "history.csv"
    dataset.write_text("timestamp,value\n", encoding="utf-8")
    metadata = {
        "data": {"path": "history.csv"},
        "data_sha256": sha256_of(dataset),
    }

    assert resolve_reference_data(metadata, project_root=tmp_path) == dataset.resolve()
    with pytest.raises(ValueError, match="ne correspond pas"):
        resolve_reference_data(
            {**metadata, "data_sha256": "0" * 64},
            project_root=tmp_path,
        )


def test_fetch_replay_observations_uses_model_window_and_next_hour_join(monkeypatch) -> None:
    from velov import monitor

    class Cursor:
        description = [type("Column", (), {"name": name})() for name in ("station_id", "actual_bikes")]

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def execute(self, query, parameters):
            self.query = query
            self.parameters = parameters

        def fetchall(self):
            return [(1, 8)]

    class Connection:
        def __init__(self):
            self.cursor_instance = Cursor()
            self.closed = False

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def cursor(self):
            return self.cursor_instance

        def close(self):
            self.closed = True

    connection = Connection()
    monkeypatch.setattr(monitor.psycopg2, "connect", lambda _: connection)
    since = datetime(2026, 12, 1, tzinfo=UTC)
    until = datetime(2026, 12, 2, tzinfo=UTC)

    frame = fetch_replay_observations("postgresql://test", "0.1.0", since, until)

    assert frame.to_dict(orient="records") == [{"station_id": 1, "actual_bikes": 8}]
    assert connection.cursor_instance.parameters == ("0.1.0", since, until)
    assert "truth.observed_at = prediction.target_timestamp" in connection.cursor_instance.query
    assert connection.closed


def test_write_commentary_interprets_mae_against_persistence(tmp_path) -> None:
    report_path = tmp_path / "monitor-summary.md"
    html_path = tmp_path / "drift-report.html"
    since = datetime(2026, 12, 1, tzinfo=UTC)
    until = datetime(2026, 12, 7, tzinfo=UTC)

    write_commentary(
        report_path,
        {"model_version": "test"},
        since,
        until,
        {
            "predictions": 10,
            "scored_predictions": 9,
            "mae_model": 1.0,
            "mae_persistence": 2.0,
            "improvement_vs_persistence_percent": 50.0,
        },
        html_path,
    )

    summary = report_path.read_text(encoding="utf-8")
    assert "réduit la MAE de 50.0 %" in summary
    assert "n'établit pas à elle seule une baisse de qualité" in summary
    assert "[drift-report.html](drift-report.html)" in summary
