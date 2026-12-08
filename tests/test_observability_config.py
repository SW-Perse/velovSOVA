from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_prometheus_rules_cover_latency_sli_errors_and_burn_rate() -> None:
    config = yaml.safe_load((ROOT / "docker/prometheus/alerts.yml").read_text(encoding="utf-8"))
    rules = config["groups"][0]["rules"]
    names = {rule.get("record") or rule.get("alert") for rule in rules}

    assert {
        "velov:predict_latency_sli:ratio_rate5m",
        "velov:predict_latency_sli:ratio_rate1h",
        "velov:predict_latency_sli:burn_rate5m",
        "velov:predict_latency_sli:burn_rate1h",
        "ApiInjoignable",
        "LatenceHorsSLO",
        "Erreurs5xx",
        "LatencyBurnRate",
    } <= names
    ratio_rule = next(rule for rule in rules if rule.get("record") == "velov:predict_latency_sli:ratio_rate5m")
    assert 'handler="/v1/predict"' in ratio_rule["expr"]
    assert 'le="0.2"' in ratio_rule["expr"]


def test_grafana_dashboard_is_exported_with_four_required_panels() -> None:
    dashboard = json.loads((ROOT / "docker/grafana/dashboards/velov-s6.json").read_text(encoding="utf-8"))
    panels = dashboard["panels"]

    assert len(panels) == 4
    titles = {panel["title"] for panel in panels}
    assert any("p95" in title for title in titles)
    assert any("SLI" in title for title in titles)
    assert any("Débit" in title for title in titles)
    assert any("Erreurs 5xx" in title for title in titles)
    error_panel = next(panel for panel in panels if "Erreurs 5xx" in panel["title"])
    assert "[1h]" in error_panel["targets"][0]["expr"]
