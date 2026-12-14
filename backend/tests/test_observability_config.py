import json
from pathlib import Path

import yaml

from app.simulation.model import SERVICE_NAMES

INFRA = Path(__file__).resolve().parents[2] / "infrastructure"


def test_prometheus_scrapes_exactly_the_simulated_services():
    cfg = yaml.safe_load((INFRA / "prometheus" / "prometheus.yml").read_text(encoding="utf-8"))
    job = next(j for j in cfg["scrape_configs"] if j["job_name"] == "sre-sim-services")
    targets = {t for sc in job["static_configs"] for t in sc["targets"]}
    assert targets == {f"{name}:8080" for name in SERVICE_NAMES}
    assert job["metrics_path"] == "/metrics"


def test_compose_keeps_observability_optional_and_local():
    cfg = yaml.safe_load((INFRA / "docker-compose.yml").read_text(encoding="utf-8"))
    for name in ("prometheus", "grafana"):
        svc = cfg["services"][name]
        assert svc["profiles"] == ["observability"]
        assert all(str(p).startswith("127.0.0.1:") for p in svc["ports"])
        assert "mem_limit" in svc
    assert cfg["services"]["grafana"]["environment"]["GF_AUTH_ANONYMOUS_ENABLED"] == "false"
    for core in ("postgres", *SERVICE_NAMES):
        assert "profiles" not in cfg["services"][core]  # core stack starts without the profile


def test_dashboard_is_valid_and_uses_metrics_the_services_expose():
    dash = json.loads((INFRA / "grafana" / "dashboards" / "sre-services.json").read_text(encoding="utf-8"))
    exprs = " ".join(t["expr"] for p in dash["panels"] for t in p["targets"])
    for metric in ("sre_sim_cpu_percent", "sre_sim_memory_percent", "sre_sim_error_rate",
                   "sre_sim_latency_p95_ms", "sre_sim_healthy", "sre_sim_requests_total"):
        assert metric in exprs
    assert all(p["datasource"]["uid"] == "prometheus" for p in dash["panels"])
    ids = [p["id"] for p in dash["panels"]]
    assert len(ids) == len(set(ids))


def test_datasource_uid_matches_the_dashboard():
    ds = yaml.safe_load((INFRA / "grafana" / "provisioning" / "datasources" / "prometheus.yml").read_text(encoding="utf-8"))
    assert ds["datasources"][0]["uid"] == "prometheus"