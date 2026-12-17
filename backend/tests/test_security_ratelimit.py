from fastapi.testclient import TestClient

from app.dependencies import AuthenticatedUser, get_current_user
from app.main import create_app
from app.rate_limit import rate_limiter
from app.security import sanitize_search_query


def test_global_burst_rate_limit_blocks_flood_and_keeps_cors_headers(client):
    # Global burst limit is 80 requests / 10 seconds per IP
    for _ in range(80):
        res = client.get("/health", headers={"Origin": "http://localhost:5173"})
        assert res.status_code == 200

    blocked = client.get("/health", headers={"Origin": "http://localhost:5173"})
    assert blocked.status_code == 429
    assert "retry-after" in blocked.headers
    assert blocked.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_spoofed_leftmost_x_forwarded_for_cannot_bypass_rate_limit(client):
    # Attacker tries random leftmost IPs while edge proxy appends real IP rightmost
    for idx in range(80):
        res = client.get(
            "/health",
            headers={"X-Forwarded-For": f"10.0.0.{idx}, 203.0.113.55"},
        )
        assert res.status_code == 200

    blocked = client.get(
        "/health",
        headers={"X-Forwarded-For": "10.0.0.250, 203.0.113.55"},
    )
    assert blocked.status_code == 429


def test_bruteforce_unlock_triggers_temporary_ban(client):
    client.get("/api/pads/ProtectedTest")
    client.post("/api/pads/ProtectedTest/password", json={"password": "strong-password"})

    # 8 wrong password attempts trigger strike ban (429)
    for i in range(8):
        r = client.post(
            "/api/pads/ProtectedTest/unlock",
            json={"password": f"guess-{i}"},
        )
        assert r.status_code == 401

    banned = client.post(
        "/api/pads/ProtectedTest/unlock",
        json={"password": "strong-password"},
    )
    assert banned.status_code == 429
    assert int(banned.headers["retry-after"]) >= 60


def test_oversized_json_body_rejected_immediately():
    rate_limiter.clear()
    app = create_app()
    with TestClient(app) as tc:
        res = tc.post(
            "/api/auth/login",
            headers={"Content-Length": str(3 * 1024 * 1024), "Content-Type": "application/json"},
            content=b"{}",
        )
        assert res.status_code == 413


def test_invalid_uuid_rejected_with_400():
    rate_limiter.clear()
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id="user-a", email="a@test.com")
    with TestClient(app) as tc:
        assert tc.delete("/api/drive/folders/not-a-uuid").status_code == 400
        assert tc.delete("/api/drive/files/../../etc/passwd").status_code in (400, 404)
        assert tc.post("/api/drive/shares/bad-id/revoke").status_code == 400


def test_search_query_wildcard_escaping():
    assert sanitize_search_query("100%_test\\path") == "100\\%\\_test\\\\path"
    assert sanitize_search_query("   ") is None
