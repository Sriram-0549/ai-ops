from httpx import AsyncClient


async def test_health_endpoints(client: AsyncClient) -> None:
    live = await client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "ok"

    ready = await client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["database"]["connected"] is True


async def test_register_login_profile_and_password_update(client: AsyncClient) -> None:
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "Operator@Nexus.dev",
            "full_name": "Sriram Operator",
            "password": "SecurePassword123",
        },
    )
    assert reg.status_code == 201
    reg_data = reg.json()
    assert reg_data["user"]["email"] == "operator@nexus.dev"
    assert "password_hash" not in reg_data["user"]

    # Duplicate email fails with 409
    dup = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "operator@nexus.dev",
            "full_name": "Dup",
            "password": "SecurePassword123",
        },
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "EMAIL_ALREADY_REGISTERED"

    # Unauthenticated /users/me fails
    unauth = await client.get("/api/v1/users/me")
    assert unauth.status_code == 401

    # Authenticated /users/me succeeds
    access_token = reg_data["access_token"]
    me = await client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert me.status_code == 200
    assert me.json()["full_name"] == "Sriram Operator"

    # Update name & password
    patch_res = await client.patch(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {access_token}"},
        json={
            "full_name": "Sriram Lead",
            "current_password": "SecurePassword123",
            "new_password": "UpdatedPassword456",
        },
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["full_name"] == "Sriram Lead"

    # Old password fails, new password succeeds
    bad_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "operator@nexus.dev", "password": "SecurePassword123"},
    )
    assert bad_login.status_code == 401

    good_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "operator@nexus.dev", "password": "UpdatedPassword456"},
    )
    assert good_login.status_code == 200


async def test_refresh_rotation_reuse_detection_and_logout(client: AsyncClient) -> None:
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "rotate@nexus.dev",
            "full_name": "Rotate User",
            "password": "RotatePassword123",
        },
    )
    assert reg.status_code == 201
    rt1 = reg.json()["refresh_token"]

    # Normal refresh issues rt2 and invalidates rt1
    ref1 = await client.post("/api/v1/auth/refresh", json={"refresh_token": rt1})
    assert ref1.status_code == 200
    rt2 = ref1.json()["refresh_token"]
    assert rt2 != rt1

    # Reusing rt1 triggers family revocation
    reused = await client.post("/api/v1/auth/refresh", json={"refresh_token": rt1})
    assert reused.status_code == 401
    assert reused.json()["error"]["code"] == "REFRESH_TOKEN_REUSED"

    # rt2 in the same family is now also revoked
    after_reuse = await client.post("/api/v1/auth/refresh", json={"refresh_token": rt2})
    assert after_reuse.status_code == 401

    # Fresh login + logout
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "rotate@nexus.dev", "password": "RotatePassword123"},
    )
    assert login.status_code == 200
    rt3 = login.json()["refresh_token"]

    logout = await client.post("/api/v1/auth/logout", json={"refresh_token": rt3})
    assert logout.status_code == 204

    after_logout = await client.post("/api/v1/auth/refresh", json={"refresh_token": rt3})
    assert after_logout.status_code == 401
