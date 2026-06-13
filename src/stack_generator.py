"""Golden path stack generator for Kubernetes services."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ServiceSpec:
    """Specification for a service to be generated."""

    name: str = "my-service"
    type: str = "api"  # api | worker | cronjob | frontend
    language: str = "python"
    database: str = "none"  # none | postgres | mysql | redis | mongo
    cache: str = "none"  # none | redis | memcached
    expose: bool = True
    tls: bool = True
    slo_target: float = 99.9


@dataclass
class GeneratedStack:
    """Full generated infrastructure stack."""

    helm_chart: dict[str, Any] = field(default_factory=dict)
    k8s_manifests: dict[str, Any] = field(default_factory=dict)
    argocd_app: dict[str, Any] = field(default_factory=dict)
    slo_definition: dict[str, Any] = field(default_factory=dict)
    alerts: list[dict[str, Any]] = field(default_factory=list)
    dashboards: dict[str, Any] = field(default_factory=dict)
    network_policies: list[dict[str, Any]] = field(default_factory=list)
    ci_pipeline: str = ""


VALID_TYPES = frozenset({"api", "worker", "cronjob", "frontend"})
VALID_DATABASES = frozenset({"none", "postgres", "mysql", "redis", "mongo"})
VALID_CACHES = frozenset({"none", "redis", "memcached"})


def parse_description(text: str) -> ServiceSpec:
    """Extract service requirements from natural language description."""
    spec = ServiceSpec()
    lower = text.lower()

    # Parse name
    name_match = re.search(r'(?:name|service|app)\s*[:=]\s*(\S+)', text, re.IGNORECASE)
    if name_match:
        spec.name = name_match.group(1).strip(",. ")

    # Parse type
    for t in VALID_TYPES:
        if t in lower:
            spec.type = t
            break

    # Parse language
    for lang in ["python", "go", "java", "node", "rust", "ruby"]:
        if lang in lower:
            spec.language = lang
            break

    # Parse database
    for db in VALID_DATABASES:
        if db != "none" and db in lower:
            spec.database = db
            break

    # Parse cache
    for c in VALID_CACHES:
        if c != "none" and c in lower:
            spec.cache = c
            break

    # Parse expose/tls
    if "internal" in lower or "no expose" in lower:
        spec.expose = False
    if "no tls" in lower or "without tls" in lower:
        spec.tls = False

    # Parse SLO
    slo_match = re.search(r'(\d+\.?\d*)\s*%?\s*(?:slo|availability|uptime)', lower)
    if slo_match:
        spec.slo_target = float(slo_match.group(1))

    return spec


def parse_score_yaml(yaml_text: str) -> ServiceSpec:
    """Parse a Score-like YAML spec into a ServiceSpec.

    Score is a workload specification. This parses key fields from a YAML string.
    """
    spec = ServiceSpec()

    # Simple YAML parsing without external dependencies
    lines = yaml_text.strip().split("\n")
    current_section = ""
    indent_stack: list[str] = []

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        # Top-level fields
        if not line.startswith(" ") and ":" in stripped:
            key, _, val = stripped.partition(":")
            key = key.strip()
            val = val.strip()
            if key == "name" and val:
                spec.name = val
            elif key == "type" and val:
                if val in VALID_TYPES:
                    spec.type = val
            current_section = key
            indent_stack = [key]
            continue

        # Indented fields
        if ":" in stripped:
            key, _, val = stripped.partition(":")
            key = key.strip().strip("'\"")
            val = val.strip().strip("'\"")

            if current_section == "containers" or (len(indent_stack) > 0 and indent_stack[0] == "containers"):
                if key == "image":
                    if "python" in val.lower():
                        spec.language = "python"
                    elif "node" in val.lower() or "npm" in val.lower():
                        spec.language = "node"
                    elif "golang" in val.lower() or ":go" in val.lower():
                        spec.language = "go"
                    elif "java" in val.lower():
                        spec.language = "java"

    return spec


def generate_helm_chart(spec: ServiceSpec) -> dict[str, Any]:
    """Generate a Helm chart structure."""
    chart_yaml = {
        "apiVersion": "v2",
        "name": spec.name,
        "description": f"Helm chart for {spec.name}",
        "type": "application",
        "version": "0.1.0",
        "appVersion": "1.0.0",
    }

    values: dict[str, Any] = {
        "replicaCount": 3 if spec.type == "api" else 1,
        "image": {
            "repository": f"ghcr.io/myorg/{spec.name}",
            "tag": "latest",
            "pullPolicy": "IfNotPresent",
        },
        "service": {
            "type": "ClusterIP",
            "port": 8080 if spec.type in ("api", "frontend") else None,
        },
        "resources": {
            "requests": {"cpu": "100m", "memory": "128Mi"},
            "limits": {"cpu": "500m", "memory": "512Mi"},
        },
        "autoscaling": {
            "enabled": spec.type == "api",
            "minReplicas": 2,
            "maxReplicas": 10,
            "targetCPUUtilizationPercentage": 80,
        },
        "ingress": {
            "enabled": spec.expose,
            "tls": spec.tls,
            "annotations": {},
            "hosts": [{"host": f"{spec.name}.example.com", "paths": ["/"]}],
        },
        "probes": {
            "liveness": {"path": "/healthz", "port": 8080} if spec.type in ("api", "frontend") else None,
            "readiness": {"path": "/readyz", "port": 8080} if spec.type in ("api", "frontend") else None,
        },
    }

    # Database dependency
    if spec.database != "none":
        values["database"] = {
            "type": spec.database,
            "enabled": True,
            "persistence": {"enabled": True, "size": "10Gi"},
        }

    # Cache dependency
    if spec.cache != "none":
        values["cache"] = {
            "type": spec.cache,
            "enabled": True,
        }

    templates: dict[str, str] = {
        "deployment.yaml": _generate_deployment_template(spec),
        "service.yaml": _generate_service_template(spec),
        "hpa.yaml": _generate_hpa_template(spec) if spec.type == "api" else "",
        "ingress.yaml": _generate_ingress_template(spec) if spec.expose else "",
        "pdb.yaml": _generate_pdb_template(spec),
    }

    return {
        "Chart.yaml": chart_yaml,
        "values.yaml": values,
        "templates": templates,
    }


def _generate_deployment_template(spec: ServiceSpec) -> str:
    return f"""apiVersion: apps/v1
kind: Deployment
metadata:
  name: {spec.name}
  labels:
    app: {spec.name}
spec:
  replicas: {{{{ .Values.replicaCount }}}}
  selector:
    matchLabels:
      app: {spec.name}
  template:
    metadata:
      labels:
        app: {spec.name}
    spec:
      containers:
        - name: {spec.name}
          image: "{{{{ .Values.image.repository }}}}:{{{{ .Values.image.tag }}}}"
          ports:
            - containerPort: 8080
          resources:
            {{{{- toYaml .Values.resources | nindent 12 }}}}
"""


def _generate_service_template(spec: ServiceSpec) -> str:
    return f"""apiVersion: v1
kind: Service
metadata:
  name: {spec.name}
spec:
  type: {{{{ .Values.service.type }}}}
  ports:
    - port: {{{{ .Values.service.port }}}}
      targetPort: 8080
  selector:
    app: {spec.name}
"""


def _generate_hpa_template(spec: ServiceSpec) -> str:
    return f"""apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: {spec.name}
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: {spec.name}
  minReplicas: {{{{ .Values.autoscaling.minReplicas }}}}
  maxReplicas: {{{{ .Values.autoscaling.maxReplicas }}}}
  metrics:
    - type: Resource
      resource:
        name: cpu
        target:
          type: Utilization
          averageUtilization: {{{{ .Values.autoscaling.targetCPUUtilizationPercentage }}}}
"""


def _generate_ingress_template(spec: ServiceSpec) -> str:
    return f"""apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: {spec.name}
  annotations:
    {{{{- range $key, $value := .Values.ingress.annotations }}}}
    {{{{ $key }}}}: {{{{ $value | quote }}}}
    {{{{- end }}}}
spec:
  {{{{- if .Values.ingress.tls }}}}
  tls:
    - hosts:
        - {{{{ .Values.ingress.hosts[0].host }}}}
  {{{{- end }}}}
  rules:
    - host: {{{{ .Values.ingress.hosts[0].host }}}}
      http:
        paths:
          - path: /
            pathType: Prefix
            backend:
              service:
                name: {spec.name}
                port:
                  number: 8080
"""


def _generate_pdb_template(spec: ServiceSpec) -> str:
    return f"""apiVersion: policy/v1
kind: PodDisruptionBudget
metadata:
  name: {spec.name}
spec:
  minAvailable: 1
  selector:
    matchLabels:
      app: {spec.name}
"""


def generate_argocd_app(spec: ServiceSpec) -> dict[str, Any]:
    """Generate an ArgoCD Application manifest."""
    return {
        "apiVersion": "argoproj.io/v1alpha1",
        "kind": "Application",
        "metadata": {
            "name": f"{spec.name}-app",
            "namespace": "argocd",
        },
        "spec": {
            "project": "default",
            "source": {
                "repoURL": f"https://github.com/myorg/{spec.name}-charts.git",
                "targetRevision": "HEAD",
                "path": "chart",
                "helm": {
                    "valueFiles": ["values.yaml", f"values-{spec.type}.yaml"],
                },
            },
            "destination": {
                "server": "https://kubernetes.default.svc",
                "namespace": spec.name,
            },
            "syncPolicy": {
                "automated": {"prune": True, "selfHeal": True},
                "syncOptions": ["CreateNamespace=true"],
            },
        },
    }


def generate_slo(spec: ServiceSpec) -> dict[str, Any]:
    """Generate an OpenSLO definition."""
    return {
        "apiVersion": "openslo/v1",
        "kind": "SLO",
        "metadata": {
            "name": f"{spec.name}-availability",
        },
        "spec": {
            "service": spec.name,
            "description": f"Availability SLO for {spec.name}",
            "budgetingMethod": "Occurrences",
            "objectives": [
                {
                    "displayName": "Availability",
                    "target": spec.slo_target / 100.0,
                    "ratioMetrics": {
                        "good": {
                            "source": "prometheus",
                            "queryType": "promql",
                            "query": f'sum(rate(http_requests_total{{service="{spec.name}",code!~"5.."}}[5m]))',
                        },
                        "total": {
                            "source": "prometheus",
                            "queryType": "promql",
                            "query": f'sum(rate(http_requests_total{{service="{spec.name}"}}[5m]))',
                        },
                    },
                },
            ],
            "timeWindow": [
                {"duration": "30d", "isRolling": True},
            ],
            "alertPolicies": [],
        },
    }


def generate_prometheus_alerts(spec: ServiceSpec) -> list[dict[str, Any]]:
    """Generate Prometheus alerting rules."""
    error_threshold = max(0.01, (100 - spec.slo_target) / 100.0)
    latency_p99 = "0.5" if spec.type == "api" else "1.0"

    return [
        {
            "apiVersion": "monitoring.coreos.com/v1",
            "kind": "PrometheusRule",
            "metadata": {"name": f"{spec.name}-alerts"},
            "spec": {
                "groups": [
                    {
                        "name": f"{spec.name}.rules",
                        "rules": [
                            {
                                "alert": f"{spec.name}HighErrorRate",
                                "expr": (
                                    f'sum(rate(http_requests_total{{service="{spec.name}",code=~"5.."}}[5m]))'
                                    f' / sum(rate(http_requests_total{{service="{spec.name}"}}[5m]))'
                                    f' > {error_threshold}'
                                ),
                                "for": "5m",
                                "labels": {"severity": "critical"},
                                "annotations": {
                                    "summary": f"High error rate on {spec.name}",
                                    "description": f"Error rate exceeds {spec.slo_target}% SLO target",
                                },
                            },
                            {
                                "alert": f"{spec.name}HighLatency",
                                "expr": (
                                    f'histogram_quantile(0.99, '
                                    f'sum(rate(http_request_duration_seconds_bucket{{service="{spec.name}"}}[5m])))'
                                    f' > {latency_p99}'
                                ),
                                "for": "5m",
                                "labels": {"severity": "warning"},
                                "annotations": {
                                    "summary": f"High latency on {spec.name}",
                                    "description": f"P99 latency exceeds {latency_p99}s",
                                },
                            },
                        ],
                    },
                ],
            },
        },
    ]


def generate_network_policies(spec: ServiceSpec) -> list[dict[str, Any]]:
    """Generate network policies: default-deny + allow rules."""
    policies: list[dict[str, Any]] = []

    # Default deny all ingress
    policies.append({
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": {"name": f"default-deny-{spec.name}"},
        "spec": {
            "podSelector": {"matchLabels": {"app": spec.name}},
            "policyTypes": ["Ingress"],
            "ingress": [],
        },
    })

    # Allow ingress if exposed
    if spec.expose:
        policies.append({
            "apiVersion": "networking.k8s.io/v1",
            "kind": "NetworkPolicy",
            "metadata": {"name": f"allow-ingress-{spec.name}"},
            "spec": {
                "podSelector": {"matchLabels": {"app": spec.name}},
                "policyTypes": ["Ingress"],
                "ingress": [
                    {
                        "from": [
                            {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "ingress-nginx"}}},
                        ],
                        "ports": [{"protocol": "TCP", "port": 8080}],
                    },
                ],
            },
        })

    # Allow egress to database
    if spec.database != "none":
        db_ports = {"postgres": 5432, "mysql": 3306, "redis": 6379, "mongo": 27017}
        port = db_ports.get(spec.database, 5432)
        policies.append({
            "apiVersion": "networking.k8s.io/v1",
            "kind": "NetworkPolicy",
            "metadata": {"name": f"allow-db-{spec.name}"},
            "spec": {
                "podSelector": {"matchLabels": {"app": spec.name}},
                "policyTypes": ["Egress"],
                "egress": [
                    {
                        "to": [
                            {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "databases"}}},
                        ],
                        "ports": [{"protocol": "TCP", "port": port}],
                    },
                ],
            },
        })

    # Allow DNS
    policies.append({
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": {"name": f"allow-dns-{spec.name}"},
        "spec": {
            "podSelector": {"matchLabels": {"app": spec.name}},
            "policyTypes": ["Egress"],
            "egress": [
                {
                    "to": [
                        {"namespaceSelector": {}},
                    ],
                    "ports": [
                        {"protocol": "UDP", "port": 53},
                        {"protocol": "TCP", "port": 53},
                    ],
                },
            ],
        },
    })

    return policies


def generate_stack(spec: ServiceSpec) -> GeneratedStack:
    """Generate the full infrastructure stack for a service."""
    return GeneratedStack(
        helm_chart=generate_helm_chart(spec),
        k8s_manifests={},
        argocd_app=generate_argocd_app(spec),
        slo_definition=generate_slo(spec),
        alerts=generate_prometheus_alerts(spec),
        dashboards={},
        network_policies=generate_network_policies(spec),
        ci_pipeline="",
    )
