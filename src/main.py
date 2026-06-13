"""CLI entry point for AI Golden Path Generator."""

from __future__ import annotations

import argparse
import json
import os
import sys

from src.stack_generator import (
    ServiceSpec,
    GeneratedStack,
    generate_stack,
    generate_helm_chart,
    generate_argocd_app,
    generate_slo,
    generate_prometheus_alerts,
    generate_network_policies,
    parse_description,
    parse_score_yaml,
)
from src.llm import LLMClient


def cmd_generate(args: argparse.Namespace) -> None:
    """Generate full stack from description or Score YAML."""
    if args.score_file:
        with open(args.score_file, "r", encoding="utf-8") as f:
            score_text = f.read()
        spec = parse_score_yaml(score_text)
        if args.description:
            spec.name = args.description
    elif args.description:
        spec = parse_description(args.description)
    else:
        print("Error: Provide --description or --score-file", file=sys.stderr)
        sys.exit(1)

    stack = generate_stack(spec)
    output_format = args.format if args.format else "helm"

    if args.json:
        output: dict[str, object] = {
            "spec": vars(spec),
            "helm_chart": stack.helm_chart,
            "argocd_app": stack.argocd_app,
            "slo_definition": stack.slo_definition,
            "alerts": stack.alerts,
            "network_policies": stack.network_policies,
        }
        print(json.dumps(output, indent=2))
    else:
        output_dir = args.output_dir or "."
        print(f"Generated stack for '{spec.name}' ({spec.type}):\n")
        print(f"  Language: {spec.language}")
        print(f"  Database: {spec.database}")
        print(f"  Cache: {spec.cache}")
        print(f"  Expose: {spec.expose}, TLS: {spec.tls}")
        print(f"  SLO Target: {spec.slo_target}%\n")

        print(f"  Helm Chart: {output_format}")
        print(f"    Chart.yaml: {'Yes' if stack.helm_chart.get('Chart.yaml') else 'No'}")
        print(f"    Templates: {len(stack.helm_chart.get('templates', {}))}")
        print(f"  ArgoCD App: {'Yes' if stack.argocd_app else 'No'}")
        print(f"  SLO Definition: {'Yes' if stack.slo_definition else 'No'}")
        print(f"  Alert Rules: {len(stack.alerts)}")
        print(f"  Network Policies: {len(stack.network_policies)}")


def cmd_explain(args: argparse.Namespace) -> None:
    """AI explains the generated stack."""
    if args.description:
        spec = parse_description(args.description)
    else:
        spec = ServiceSpec()

    stack = generate_stack(spec)
    client = LLMClient()
    explanation = client.explain_stack(stack)
    print(explanation)


def cmd_refine(args: argparse.Namespace) -> None:
    """AI refines spec based on feedback."""
    if args.description:
        spec = parse_description(args.description)
    else:
        spec = ServiceSpec()

    feedback = args.feedback or "Optimize for high availability"
    client = LLMClient()
    refined = client.refine_spec(spec, feedback)

    if args.json:
        print(json.dumps(vars(refined), indent=2))
    else:
        print(f"Refined spec for '{refined.name}':")
        print(f"  Type: {refined.type}")
        print(f"  Language: {refined.language}")
        print(f"  Database: {refined.database}")
        print(f"  Cache: {refined.cache}")
        print(f"  SLO Target: {refined.slo_target}%")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="AI Golden Path Generator - Generate golden path infrastructure for Kubernetes services"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # generate
    p_gen = subparsers.add_parser("generate", help="Generate full stack")
    p_gen.add_argument("--description", "-d", help="Natural language service description")
    p_gen.add_argument("--score-file", help="Path to Score YAML file")
    p_gen.add_argument("--output-dir", "-o", help="Output directory for generated files")
    p_gen.add_argument("--json", action="store_true", help="Output as JSON")
    p_gen.add_argument("--format", choices=["helm", "kustomize"], default="helm", help="Output format")
    p_gen.set_defaults(func=cmd_generate)

    # explain
    p_explain = subparsers.add_parser("explain", help="AI explains the generated stack")
    p_explain.add_argument("--description", "-d", help="Natural language service description")
    p_explain.set_defaults(func=cmd_explain)

    # refine
    p_refine = subparsers.add_parser("refine", help="AI refines spec based on feedback")
    p_refine.add_argument("--description", "-d", help="Natural language service description")
    p_refine.add_argument("--feedback", help="User feedback for refinement")
    p_refine.add_argument("--json", action="store_true", help="Output as JSON")
    p_refine.set_defaults(func=cmd_refine)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
