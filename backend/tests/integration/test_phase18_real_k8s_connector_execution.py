from httpx import AsyncClient


async def _reg(client: AsyncClient, email: str, name: str) -> dict:
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": name, "password": "StrongPassword123"},
    )
    assert res.status_code == 201, res.text
    return res.json()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_kubernetes_connector_queued_execution_and_verification(
    client: AsyncClient,
    test_app: tuple,
) -> None:
    _app, test_settings = test_app
    prev_mode = test_settings.execution_adapter_mode
    test_settings.execution_adapter_mode = "kubernetes"
    try:
        owner = await _reg(client, "k8s-owner@nexus.dev", "K8s Owner")
        op = await _reg(client, "k8s-op@nexus.dev", "K8s Op")
        owner_h = _auth(owner["access_token"])
        op_h = _auth(op["access_token"])

        ws = (
            await client.post("/api/v1/workspaces", headers=owner_h, json={"name": "K8s WS"})
        ).json()
        ws_id = ws["id"]
        proj = (
            await client.post(
                f"/api/v1/workspaces/{ws_id}/projects",
                headers=owner_h,
                json={"name": "K8s App", "primary_namespace": "app-prod"},
            )
        ).json()
        proj_id = proj["id"]
        await client.post(
            f"/api/v1/workspaces/{ws_id}/members",
            headers=owner_h,
            json={"email": "k8s-op@nexus.dev", "role_slug": "operator"},
        )

        # Register, enroll, and connect a Kubernetes connector
        conn = (
            await client.post(
                f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/connectors",
                headers=owner_h,
                json={
                    "name": "k8s-exec-agent",
                    "connector_type": "kubernetes",
                    "allowed_namespaces": ["app-prod"],
                    "capabilities": ["pods.read", "deployments.operate"],
                },
            )
        ).json()
        conn_id = conn["connector"]["id"]
        enroll = (
            await client.post(
                "/api/v1/connectors/enroll",
                json={"bootstrap_token": conn["bootstrap_token"], "agent_version": "0.1.0"},
            )
        ).json()
        conn_h = {
            "Authorization": f"Bearer {enroll['access_token']}",
            "X-Connector-Id": conn_id,
        }
        assert (
            await client.post(
                "/api/v1/connectors/heartbeat",
                headers=conn_h,
                json={
                    "project_id": proj_id,
                    "agent_version": "0.1.0",
                    "status": "connected",
                    "nonce": "k8s-hb-1",
                },
            )
        ).status_code == 200

        # Propose deploy -> approve -> trigger execution -> stays QUEUED until connector confirms
        dep_sub = (
            await client.post(
                f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/deployments/deploy",
                headers=op_h,
                json={
                    "namespace": "app-prod",
                    "deployment": "web-api",
                    "image": "ghcr.io/nexus/web-api",
                    "tag": "v2.0.0",
                    "rationale": "Deploy v2.0.0 via real connector",
                },
            )
        ).json()
        app_id = dep_sub["approval_request"]["id"]
        assert (
            await client.post(
                f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{app_id}/approve",
                headers=owner_h,
                json={"comment": "Approved v2.0.0"},
            )
        ).status_code == 200

        trig = await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/executions",
            headers=op_h,
            json={"approval_request_id": app_id},
        )
        assert trig.status_code == 201, trig.text
        job = trig.json()
        assert job["adapter_mode"] == "kubernetes"
        assert job["status"] == "queued"
        assert job["verification_status"] == "pending"

        # Connector polls pending jobs and claims it atomically
        poll1 = await client.get("/api/v1/connectors/executions/pending", headers=conn_h)
        assert poll1.status_code == 200
        jobs = poll1.json()["jobs"]
        assert len(jobs) == 1
        assert jobs[0]["job_id"] == job["id"]

        # Second poll returns empty (already claimed -> running)
        poll2 = await client.get("/api/v1/connectors/executions/pending", headers=conn_h)
        assert poll2.status_code == 200
        assert poll2.json()["jobs"] == []

        # Connector reports verified Kubernetes rollout -> succeeded
        res_post = await client.post(
            f"/api/v1/connectors/executions/{job['id']}/result",
            headers=conn_h,
            json={
                "completed": True,
                "verified": True,
                "output_summary": "[k8s-connector] Patched app-prod/web-api to v2.0.0",
                "verification_summary": "Kubernetes confirmed ready=2/2",
                "verification_details": {"ready_replicas": 2, "desired_replicas": 2},
            },
        )
        assert res_post.status_code == 200
        assert res_post.json()["status"] == "succeeded"
        assert res_post.json()["verification_status"] == "verified"

        # Revoked connector cannot poll executions
        assert (
            await client.post(
                f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/connectors/{conn_id}/revoke",
                headers=owner_h,
            )
        ).status_code == 200
        assert (
            await client.get("/api/v1/connectors/executions/pending", headers=conn_h)
        ).status_code == 401
    finally:
        test_settings.execution_adapter_mode = prev_mode
