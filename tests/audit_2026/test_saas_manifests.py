"""Deployment manifests parse and carry the required production settings."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deploy"


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_compose_has_required_services_and_secret():
    compose = _load(DEPLOY / "docker" / "docker-compose.yml")
    assert {"postgres", "redis", "api"} <= set(compose["services"])
    api = compose["services"]["api"]["environment"]
    assert "FLOWFORGE_SIGNING_SECRET" in api
    assert "FLOWFORGE_DATABASE_URL" in api
    assert set(compose["volumes"]) == {"ff-pg"}


def test_kubernetes_manifests_are_valid_and_linked():
    config = _load(DEPLOY / "k8s" / "configmap.yaml")
    deployment = _load(DEPLOY / "k8s" / "deployment.yaml")
    service = _load(DEPLOY / "k8s" / "service.yaml")
    hpa = _load(DEPLOY / "k8s" / "hpa.yaml")
    assert config["metadata"]["name"] == "flowforge-config"
    container = deployment["spec"]["template"]["spec"]["containers"][0]
    assert container["env"][0]["valueFrom"]["secretKeyRef"]["name"] == "flowforge-secrets"
    assert container["readinessProbe"]["httpGet"]["path"] == "/health"
    assert service["spec"]["ports"][0]["targetPort"] == 8000
    assert hpa["spec"]["maxReplicas"] == 10


def test_helm_chart_metadata_and_values():
    chart = _load(DEPLOY / "helm" / "flowforge" / "Chart.yaml")
    values = _load(DEPLOY / "helm" / "flowforge" / "values.yaml")
    assert chart["apiVersion"] == "v2" and chart["type"] == "application"
    assert values["autoscaling"]["enabled"] is True
    assert values["app"]["signingSecretName"] == "flowforge-secrets"
    assert (DEPLOY / "helm" / "flowforge" / "templates" / "deployment.yaml").is_file()
