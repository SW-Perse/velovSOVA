from __future__ import annotations

import json

from velov.data import simulate
from velov.train import train


def test_training_records_actual_evaluation_period(tmp_path) -> None:
    data_path = tmp_path / "history.csv"
    output_dir = tmp_path / "models"
    simulate(days=20, n_stations=3, seed=0).to_csv(data_path, index=False)

    metadata = train(data_path, output_dir, test_days=3)
    persisted = json.loads((output_dir / "metadata.json").read_text(encoding="utf-8"))

    assert metadata["evaluation_period"]["days"] == 3
    assert metadata["evaluation_period"]["start"] == "2026-06-17T21:00:00+00:00"
    assert metadata["evaluation_period"]["end"] == "2026-06-20T20:00:00+00:00"
    assert persisted["evaluation_period"] == metadata["evaluation_period"]
    assert persisted["data"]["path"] is None


def test_training_records_repository_relative_data_path(tmp_path, monkeypatch) -> None:
    from velov import train as train_module

    project_root = tmp_path / "project"
    data_dir = project_root / "data"
    data_dir.mkdir(parents=True)
    data_path = data_dir / "history.csv"
    output_dir = project_root / "models"
    simulate(days=20, n_stations=3, seed=0).to_csv(data_path, index=False)
    monkeypatch.setattr(train_module, "PROJECT_ROOT", project_root)

    metadata = train(data_path, output_dir, test_days=3)

    assert metadata["data"]["path"] == "data/history.csv"


def test_training_loads_duckdb_source_directly(tmp_path, monkeypatch) -> None:
    from velov import train as train_module

    project_root = tmp_path / "project"
    data_dir = project_root / "data"
    data_dir.mkdir(parents=True)
    data_path = data_dir / "velov.duckdb"
    data_path.touch()
    output_dir = project_root / "models"
    gold_data = simulate(days=20, n_stations=3, seed=0)
    monkeypatch.setattr(train_module, "PROJECT_ROOT", project_root)
    monkeypatch.setattr(train_module, "load_gold_training_data", lambda _: gold_data)

    metadata = train(data_path, output_dir, test_days=3)

    assert metadata["data"]["path"] == "data/velov.duckdb"
