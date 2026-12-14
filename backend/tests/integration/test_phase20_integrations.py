import json

import httpx
import pytest
from httpx import AsyncClient

from app.core.config import Settings
from app.modules.ai_agent.provider import (
    AIProviderError,
    AIProviderTimeoutError,
    GeminiProvider,
    OpenAICompatibleProvider,
    get_configured_provider,
)
from app.modules.logs.loki_client import LokiClient
from app.modules.monitoring.prometheus_client import PrometheusClient


async def _reg(client: AsyncClient, email: str, name: str) -> dict:
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": name, "password": "StrongPassword123"},
    )
    assert res.status_code == 201, res.text
    return res.json()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_prometheus_client_queries_timeouts_and_injection_rejection() -> None:
    def ok_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/-/ready":
            assert request.headers.get("Authorization") == "Bearer prom-secret"
            return httpx.Response(200, text="Prometheus Server is Ready.")
        if request.url.path == "/api/v1/query_range":
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": {
                        "resultType": "matrix",
                        "result": [
                            {
                                "metric": {"namespace": "app-prod", "pod": "web-0"},
                                "values": [[1735689600, "0.42"]],
                            }
                        ],
                    },
                },
            )
        return httpx.Response(404)

    prom = PrometheusClient(
        base_url="http://prometheus.local:9090",
        bearer_token="prom-secret",
        transport=httpx.MockTransport(ok_handler),
    )
    healthy, err = await prom.check_health()
    assert healthy is True
    assert err is None

    res = await prom.query_range(template_name="pod_cpu", namespace="app-prod")
    assert res.available is True
    assert len(res.samples or []) == 1
    assert res.samples[0].value == 0.42

    # Invalid / injection namespace rejected
    bad_ns = await prom.query_range(template_name="pod_cpu", namespace='app-prod"} or 1==1')
    assert bad_ns.available is False
    assert "Invalid namespace" in (bad_ns.status_reason or "")

    # Unsupported template rejected
    bad_tpl = await prom.query_range(template_name="raw_eval")
    assert bad_tpl.available is False

    # Timeout handling
    def timeout_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    prom_to = PrometheusClient(
        base_url="http://prometheus.local:9090",
        transport=httpx.MockTransport(timeout_handler),
    )
    res_to = await prom_to.query_range(template_name="cpu_utilization")
    assert res_to.available is False
    assert "ReadTimeout" in (res_to.status_reason or "")

    # Unconfigured
    prom_unconf = PrometheusClient(base_url="")
    res_unconf = await prom_unconf.query_range(template_name="cpu_utilization")
    assert res_unconf.available is False


async def test_loki_client_queries_redaction_timeout_and_namespace_isolation(
    client: AsyncClient,
) -> None:
    def ok_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/ready":
            return httpx.Response(200, text="ready")
        if request.url.path == "/loki/api/v1/query_range":
            assert request.headers.get("Authorization") == "Bearer loki-secret"
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": {
                        "result": [
                            {
                                "stream": {"namespace": "app-prod", "pod": "api-0"},
                                "values": [
                                    [
                                        "1735689600000000000",
                                        "auth failed Bearer superSecretToken123 password=myPass",
                                    ]
                                ],
                            }
                        ]
                    },
                },
            )
        return httpx.Response(404)

    loki = LokiClient(
        base_url="http://loki.local:3100",
        bearer_token="loki-secret",
        transport=httpx.MockTransport(ok_handler),
    )
    ok, _ = await loki.check_health()
    assert ok is True

    q_res = await loki.query_logs(namespace="app-prod", pod="api-0")
    assert q_res.available is True
    assert len(q_res.entries) == 1
    assert "superSecretToken123" not in q_res.entries[0].message
    assert "myPass" not in q_res.entries[0].message

    # LogQL injection rejected
    bad_loki = await loki.query_logs(namespace='app-prod"} |= "secret')
    assert bad_loki.available is False
    assert "Invalid namespace" in (bad_loki.status_reason or "")

    # Timeout handling
    def timeout_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("loki timeout")

    loki_to = LokiClient(
        base_url="http://loki.local:3100",
        transport=httpx.MockTransport(timeout_handler),
    )
    res_to = await loki_to.query_logs(namespace="app-prod")
    assert res_to.available is False
    assert "ReadTimeout" in (res_to.status_reason or "")

    # Project namespace isolation via API
    owner = await _reg(client, "p20-owner@nexus.dev", "P20 Owner")
    h = _auth(owner["access_token"])
    ws = (await client.post("/api/v1/workspaces", headers=h, json={"name": "P20 WS"})).json()
    proj = (
        await client.post(
            f"/api/v1/workspaces/{ws['id']}/projects",
            headers=h,
            json={"name": "P20 App", "primary_namespace": "app-prod"},
        )
    ).json()
    await client.post(
        f"/api/v1/workspaces/{ws['id']}/projects/{proj['id']}/connectors",
        headers=h,
        json={
            "name": "p20-conn",
            "connector_type": "kubernetes",
            "allowed_namespaces": ["app-prod"],
        },
    )
    forbidden_ns = await client.get(
        f"/api/v1/workspaces/{ws['id']}/projects/{proj['id']}/logs/loki",
        headers=h,
        params={"namespace": "kube-system"},
    )
    assert forbidden_ns.status_code == 403


async def test_ai_provider_adapters_placeholder_rejection_and_timeouts() -> None:
    # Placeholder key must be treated as unconfigured
    s_placeholder = Settings(
        ai_provider="openai",
        ai_model="gpt-4o-mini",
        ai_api_key="CHANGE_ME_OR_CONFIGURE_PER_WORKSPACE",
    )
    assert get_configured_provider(s_placeholder) is None

    # OpenAI-compatible success
    diagnosis_payload = {
        "incident_summary": "Pod api-0 CrashLoopBackOff",
        "affected_resources": [{"kind": "Pod", "name": "api-0", "namespace": "app-prod"}],
        "observations": ["Observed 6 restarts in app-prod"],
        "probable_root_causes": [
            {
                "title": "OOMKilled container",
                "description": "Memory limit exceeded during spike",
                "evidence_refs": ["pod:api-0"],
            }
        ],
        "hypotheses": [],
        "missing_evidence": ["Prometheus metrics unavailable"],
        "confidence_level": "high",
        "confidence_explanation": "Restart count and OOM event corroborate cause.",
        "recommended_next_steps": ["Review memory limits and approve rollout restart"],
        "proposed_remediations": [
            {
                "problem_summary": "Pod api-0 crashing",
                "affected_resource": {"kind": "Deployment", "namespace": "app-prod", "name": "api"},
                "proposed_action": "k8s.rollout_restart",
                "parameters": {"namespace": "app-prod", "deployment": "api"},
                "rationale": "Clear stuck state",
                "expected_result": "Deployment ready",
                "potential_risks": "Brief restart",
                "required_permission": "deployments.operate",
            }
        ],
    }

    def openai_ok(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps(diagnosis_payload)}}]},
        )

    oa = OpenAICompatibleProvider(
        provider_name="openai",
        model_name="gpt-4o-mini",
        api_key="sk-test-1234",
        transport=httpx.MockTransport(openai_ok),
    )
    out = await oa.analyze(system_prompt="sys", user_prompt="usr")
    assert out.incident_summary == "Pod api-0 CrashLoopBackOff"

    # Gemini success
    def gemini_ok(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": json.dumps(diagnosis_payload)}]}}
                ]
            },
        )

    gem = GeminiProvider(
        model_name="gemini-2.5-flash",
        api_key="AIza-test-1234",
        transport=httpx.MockTransport(gemini_ok),
    )
    gem_out = await gem.analyze(system_prompt="sys", user_prompt="usr")
    assert gem_out.confidence_level == "high"

    # Timeout and HTTP error handling
    def timeout_fn(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("ai timeout")

    gem_to = GeminiProvider(
        model_name="gemini-2.5-flash",
        api_key="AIza-test-1234",
        transport=httpx.MockTransport(timeout_fn),
    )
    with pytest.raises(AIProviderTimeoutError):
        await gem_to.analyze(system_prompt="sys", user_prompt="usr")

    def http_500(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="server error")

    oa_err = OpenAICompatibleProvider(
        provider_name="openai",
        model_name="gpt-4o-mini",
        api_key="sk-test-1234",
        transport=httpx.MockTransport(http_500),
    )
    with pytest.raises(AIProviderError):
        await oa_err.analyze(system_prompt="sys", user_prompt="usr")
