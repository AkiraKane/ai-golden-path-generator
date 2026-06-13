"""Tests for golden path stack generator."""

from __future__ import annotations

import json
import sys
import os
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.stack_generator import (
    ServiceSpec,
    GeneratedStack,
    parse_description,
    parse_score_yaml,
    generate_stack,
    generate_helm_chart,
    generate_argocd_app,
    generate_slo,
    generate_prometheus_alerts,
    generate_network_policies,
)


class TestParseDescription:
    def test_api_service(self) -> None:
        spec = parse_description("Build a Python API service with postgres database")
        assert spec.language == "python"
        assert spec.database == "postgres"
        assert spec.type == "api"

    def test_worker_service(self) -> None:
        spec = parse_description("Create a Go worker with redis cache")
        assert spec.language == "go"
        assert spec.type == "worker"
        assert spec.cache == "redis"

    def test_frontend_service(self) -> None:
        spec = parse_description("Build a Node frontend with no tls")
        assert spec.language == "node"
        assert spec.type == "frontend"
        assert spec.tls is False

    def test_cronjob_service(self) -> None:
        spec = parse_description("Create a cronjob for data processing in Java")
        assert spec.language == "java"
        assert spec.type == "cronjob"

    def test_slo_parsing(self) -> None:
        spec = parse_description("API service with 99.95% SLO target")
        assert spec.slo_target == 99.95

    def test_internal_service(self) -> None:
        spec = parse_description("Internal worker service")
        assert spec.expose is False

    def test_name_parsing(self) -> None:
        spec = parse_description("Build a service name:order-api with mysql")
        assert spec.name == "order-api"

    def test_defaults(self) -> None:
        spec = parse_description("Just a basic service")
        assert spec.name == "my-service"
        assert spec.type == "api"
        assert spec.database == "none"
        assert spec.cache == "none"
        assert spec.expose is True
        assert spec.tls is True

    def test_mongo_database(self) -> None:
        spec = parse_description("API with mongo database")
        assert spec.database == "mongo"

    def test_memcached_cache(self) -> None:
        spec = parse_description("Worker with memcached cache")
        assert spec.cache == "memcached"


class TestParseScoreYaml:
    def test_basic_score_spec(self) -> None:
        score_yaml = """name: my-api
type: api
containers:
  main:
    image: python:3.12-slim
    resources:
      cpu: 100m
      memory: 128Mi
"""
        spec = parse_score_yaml(score_yaml)
        assert spec.name == "my-api"
        assert spec.type == "api"
        assert spec.language == "python"

    def test_node_image(self) -> None:
        score_yaml = """name: web
containers:
  main:
    image: node:18-alpine
"""
        spec = parse_score_yaml(score_yaml)
        assert spec.language == "node"

    def test_go_image(self) -> None:
        score_yaml = """name: api
containers:
  main:
    image: golang:1.21
"""
        spec = parse_score_yaml(score_yaml)
        assert spec.language == "go"

    def test_empty_yaml(self) -> None:
        spec = parse_score_yaml("")
        assert spec.name == "my-service"

    def test_comments_ignored(self) -> None:
        score_yaml = """# This is a comment
name: test-svc
# Another comment
containers:
  main:
    image: python:3.11
"""
        spec = parse_score_yaml(score_yaml)
        assert spec.name == "test-svc"


class TestGenerateHelmChart:
    def test_api_chart(self) -> None:
        spec = ServiceSpec(name="test-api", type="api")
        chart = generate_helm_chart(spec)
        assert chart["Chart.yaml"]["name"] == "test-api"
        assert chart["Chart.yaml"]["apiVersion"] == "v2"
        assert chart["values.yaml"]["replicaCount"] == 3
        assert chart["values.yaml"]["autoscaling"]["enabled"] is True

    def test_worker_chart(self) -> None:
        spec = ServiceSpec(name="worker", type="worker")
        chart = generate_helm_chart(spec)
        assert chart["values.yaml"]["replicaCount"] == 1
        assert chart["values.yaml"]["autoscaling"]["enabled"] is False

    def test_database_config(self) -> None:
        spec = ServiceSpec(name="api", database="postgres")
        chart = generate_helm_chart(spec)
        assert chart["values.yaml"]["database"]["type"] == "postgres"
        assert chart["values.yaml"]["database"]["persistence"]["enabled"] is True

    def test_no_database(self) -> None:
        spec = ServiceSpec(name="api", database="none")
        chart = generate_helm_chart(spec)
        assert "database" not in chart["values.yaml"]

    def test_cache_config(self) -> None:
        spec = ServiceSpec(name="api", cache="redis")
        chart = generate_helm_chart(spec)
        assert chart["values.yaml"]["cache"]["type"] == "redis"

    def test_ingress_enabled(self) -> None:
        spec = ServiceSpec(name="api", expose=True)
        chart = generate_helm_chart(spec)
        assert chart["values.yaml"]["ingress"]["enabled"] is True

    def test_ingress_disabled(self) -> None:
        spec = ServiceSpec(name="worker", expose=False)
        chart = generate_helm_chart(spec)
        assert chart["values.yaml"]["ingress"]["enabled"] is False
        assert chart["templates"]["ingress.yaml"] == ""

    def test_tls_config(self) -> None:
        spec = ServiceSpec(name="api", tls=True)
        chart = generate_helm_chart(spec)
        assert chart["values.yaml"]["ingress"]["tls"] is True

    def test_templates_present(self) -> None:
        spec = ServiceSpec(name="api", type="api", expose=True)
        chart = generate_helm_chart(spec)
        assert "deployment.yaml" in chart["templates"]
        assert "service.yaml" in chart["templates"]
        assert "hpa.yaml" in chart["templates"]
        assert "pdb.yaml" in chart["templates"]
        assert chart["templates"]["deployment.yaml"] != ""
        assert chart["templates"]["hpa.yaml"] != ""

    def test_no_hpa_for_worker(self) -> None:
        spec = ServiceSpec(name="worker", type="worker")
        chart = generate_helm_chart(spec)
        assert chart["templates"]["hpa.yaml"] == ""


class TestGenerateArgocdApp:
    def test_argocd_app_structure(self) -> None:
        spec = ServiceSpec(name="my-api")
        app = generate_argocd_app(spec)
        assert app["apiVersion"] == "argoproj.io/v1alpha1"
        assert app["kind"] == "Application"
        assert app["metadata"]["name"] == "my-api-app"
        assert app["metadata"]["namespace"] == "argocd"

    def test_sync_policy(self) -> None:
        spec = ServiceSpec(name="my-api")
        app = generate_argocd_app(spec)
        assert app["spec"]["syncPolicy"]["automated"]["prune"] is True
        assert app["spec"]["syncPolicy"]["automated"]["selfHeal"] is True

    def test_destination_namespace(self) -> None:
        spec = ServiceSpec(name="my-api")
        app = generate_argocd_app(spec)
        assert app["spec"]["destination"]["namespace"] == "my-api"

    def test_helm_values_files(self) -> None:
        spec = ServiceSpec(name="api", type="worker")
        app = generate_argocd_app(spec)
        helm = app["spec"]["source"]["helm"]
        assert "values.yaml" in helm["valueFiles"]
        assert "values-worker.yaml" in helm["valueFiles"]


class TestGenerateSlo:
    def test_slo_structure(self) -> None:
        spec = ServiceSpec(name="api", slo_target=99.9)
        slo = generate_slo(spec)
        assert slo["apiVersion"] == "openslo/v1"
        assert slo["kind"] == "SLO"
        assert slo["spec"]["service"] == "api"

    def test_slo_target(self) -> None:
        spec = ServiceSpec(name="api", slo_target=99.95)
        slo = generate_slo(spec)
        assert slo["spec"]["objectives"][0]["target"] == 0.9995

    def test_slo_query_contains_service_name(self) -> None:
        spec = ServiceSpec(name="order-api", slo_target=99.9)
        slo = generate_slo(spec)
        good_query = slo["spec"]["objectives"][0]["ratioMetrics"]["good"]["query"]
        assert "order-api" in good_query

    def test_time_window(self) -> None:
        spec = ServiceSpec(name="api")
        slo = generate_slo(spec)
        assert slo["spec"]["timeWindow"][0]["duration"] == "30d"
        assert slo["spec"]["timeWindow"][0]["isRolling"] is True


class TestGeneratePrometheusAlerts:
    def test_alerts_structure(self) -> None:
        spec = ServiceSpec(name="api", slo_target=99.9)
        alerts = generate_prometheus_alerts(spec)
        assert len(alerts) >= 1
        assert alerts[0]["kind"] == "PrometheusRule"

    def test_high_error_rate_alert(self) -> None:
        spec = ServiceSpec(name="api", slo_target=99.9)
        alerts = generate_prometheus_alerts(spec)
        rules = alerts[0]["spec"]["groups"][0]["rules"]
        error_alert = next(r for r in rules if "HighErrorRate" in r["alert"])
        assert error_alert["labels"]["severity"] == "critical"

    def test_high_latency_alert(self) -> None:
        spec = ServiceSpec(name="api", slo_target=99.9)
        alerts = generate_prometheus_alerts(spec)
        rules = alerts[0]["spec"]["groups"][0]["rules"]
        latency_alert = next(r for r in rules if "HighLatency" in r["alert"])
        assert latency_alert["labels"]["severity"] == "warning"

    def test_alert_name_includes_service(self) -> None:
        spec = ServiceSpec(name="order-svc")
        alerts = generate_prometheus_alerts(spec)
        rules = alerts[0]["spec"]["groups"][0]["rules"]
        for rule in rules:
            assert "order-svc" in rule["alert"]

    def test_error_threshold_calculated(self) -> None:
        spec = ServiceSpec(name="api", slo_target=99.0)
        alerts = generate_prometheus_alerts(spec)
        rules = alerts[0]["spec"]["groups"][0]["rules"]
        error_alert = next(r for r in rules if "HighErrorRate" in r["alert"])
        # 99.0% SLO -> 1% error threshold = 0.01
        assert "0.01" in error_alert["expr"]


class TestGenerateNetworkPolicies:
    def test_default_deny_policy(self) -> None:
        spec = ServiceSpec(name="api", expose=False)
        policies = generate_network_policies(spec)
        deny = next(p for p in policies if "default-deny" in p["metadata"]["name"])
        assert deny["spec"]["ingress"] == []

    def test_allow_ingress_when_exposed(self) -> None:
        spec = ServiceSpec(name="api", expose=True)
        policies = generate_network_policies(spec)
        allow = next(p for p in policies if "allow-ingress" in p["metadata"]["name"])
        assert allow is not None

    def test_no_allow_ingress_when_not_exposed(self) -> None:
        spec = ServiceSpec(name="worker", expose=False)
        policies = generate_network_policies(spec)
        allow = [p for p in policies if "allow-ingress" in p["metadata"]["name"]]
        assert len(allow) == 0

    def test_db_egress_policy(self) -> None:
        spec = ServiceSpec(name="api", database="postgres")
        policies = generate_network_policies(spec)
        db = next(p for p in policies if "allow-db" in p["metadata"]["name"])
        assert db["spec"]["egress"][0]["ports"][0]["port"] == 5432

    def test_mysql_port(self) -> None:
        spec = ServiceSpec(name="api", database="mysql")
        policies = generate_network_policies(spec)
        db = next(p for p in policies if "allow-db" in p["metadata"]["name"])
        assert db["spec"]["egress"][0]["ports"][0]["port"] == 3306

    def test_redis_port(self) -> None:
        spec = ServiceSpec(name="api", database="redis")
        policies = generate_network_policies(spec)
        db = next(p for p in policies if "allow-db" in p["metadata"]["name"])
        assert db["spec"]["egress"][0]["ports"][0]["port"] == 6379

    def test_mongo_port(self) -> None:
        spec = ServiceSpec(name="api", database="mongo")
        policies = generate_network_policies(spec)
        db = next(p for p in policies if "allow-db" in p["metadata"]["name"])
        assert db["spec"]["egress"][0]["ports"][0]["port"] == 27017

    def test_dns_egress_policy(self) -> None:
        spec = ServiceSpec(name="api")
        policies = generate_network_policies(spec)
        dns = next(p for p in policies if "allow-dns" in p["metadata"]["name"])
        ports = dns["spec"]["egress"][0]["ports"]
        port_nums = [p["port"] for p in ports]
        assert 53 in port_nums

    def test_no_db_policy_when_no_database(self) -> None:
        spec = ServiceSpec(name="api", database="none")
        policies = generate_network_policies(spec)
        db = [p for p in policies if "allow-db" in p["metadata"]["name"]]
        assert len(db) == 0


class TestGenerateStack:
    def test_full_stack_generation(self) -> None:
        spec = ServiceSpec(name="order-api", type="api", database="postgres", cache="redis")
        stack = generate_stack(spec)
        assert isinstance(stack, GeneratedStack)
        assert stack.helm_chart != {}
        assert stack.argocd_app != {}
        assert stack.slo_definition != {}
        assert len(stack.alerts) > 0
        assert len(stack.network_policies) > 0

    def test_minimal_stack(self) -> None:
        spec = ServiceSpec(name="simple-svc", expose=False, database="none")
        stack = generate_stack(spec)
        assert isinstance(stack, GeneratedStack)
        assert stack.helm_chart != {}
