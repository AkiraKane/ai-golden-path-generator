"""LLM client with Ollama primary and OpenAI fallback for golden path generation."""

from __future__ import annotations

import json
import os
import urllib.request
import urllib.error
from typing import Any

from src.stack_generator import GeneratedStack, ServiceSpec


def _ollama_url() -> str:
    return os.environ.get("OLLAMA_URL", "http://localhost:11434")


def _openai_key() -> str | None:
    return os.environ.get("OPENAI_API_KEY")


class LLMClient:
    """LLM client with Ollama as primary and OpenAI as fallback."""

    def __init__(self, model: str = "llama3") -> None:
        self.model = model

    def _call_ollama(self, prompt: str) -> str:
        """Call Ollama API."""
        url = f"{_ollama_url()}/api/generate"
        payload = json.dumps({
            "model": self.model,
            "prompt": prompt,
            "stream": False,
        }).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("response", "")

    def _call_openai(self, prompt: str) -> str:
        """Call OpenAI API as fallback."""
        api_key = _openai_key()
        if not api_key:
            raise RuntimeError("No OpenAI API key configured")
        url = "https://api.openai.com/v1/chat/completions"
        payload = json.dumps({
            "model": "gpt-3.5-turbo",
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 1024,
        }).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data["choices"][0]["message"]["content"]

    def _query(self, prompt: str) -> str:
        """Query LLM with Ollama primary, OpenAI fallback."""
        try:
            return self._call_ollama(prompt)
        except Exception:
            try:
                return self._call_openai(prompt)
            except Exception:
                return "[LLM unavailable] Unable to get response from Ollama or OpenAI."

    def explain_stack(self, stack: GeneratedStack) -> str:
        """Ask AI to explain each component of the generated stack."""
        components = []
        if stack.helm_chart:
            components.append("Helm Chart")
        if stack.argocd_app:
            components.append("ArgoCD Application")
        if stack.slo_definition:
            components.append("SLO Definition")
        if stack.alerts:
            components.append(f"Prometheus Alerts ({len(stack.alerts)} rules)")
        if stack.network_policies:
            components.append(f"Network Policies ({len(stack.network_policies)} policies)")

        prompt = (
            "You are a platform engineering expert. Explain each component of this "
            "generated infrastructure stack and why it was included.\n\n"
            f"Components: {', '.join(components)}\n\n"
            "Provide a clear explanation of each component, its purpose, "
            "and how they work together as a golden path for the service."
        )
        return self._query(prompt)

    def refine_spec(self, spec: ServiceSpec, feedback: str) -> ServiceSpec:
        """Ask AI to refine the service spec based on user feedback."""
        prompt = (
            "You are a platform engineering expert. Refine this service specification "
            "based on user feedback.\n\n"
            f"Current spec:\n"
            f"  Name: {spec.name}\n"
            f"  Type: {spec.type}\n"
            f"  Language: {spec.language}\n"
            f"  Database: {spec.database}\n"
            f"  Cache: {spec.cache}\n"
            f"  Expose: {spec.expose}\n"
            f"  TLS: {spec.tls}\n"
            f"  SLO Target: {spec.slo_target}%\n\n"
            f"User feedback: {feedback}\n\n"
            "Return a JSON object with the refined spec fields."
        )
        response = self._query(prompt)

        try:
            # Try to parse JSON from the response
            json_match = response
            if "```json" in response:
                json_match = response.split("```json")[1].split("```")[0]
            elif "```" in response:
                json_match = response.split("```")[1].split("```")[0]

            refined = json.loads(json_match.strip())
            return ServiceSpec(
                name=refined.get("name", spec.name),
                type=refined.get("type", spec.type),
                language=refined.get("language", spec.language),
                database=refined.get("database", spec.database),
                cache=refined.get("cache", spec.cache),
                expose=refined.get("expose", spec.expose),
                tls=refined.get("tls", spec.tls),
                slo_target=float(refined.get("slo_target", spec.slo_target)),
            )
        except (json.JSONDecodeError, KeyError, ValueError):
            return spec
