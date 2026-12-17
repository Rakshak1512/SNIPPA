from datetime import timedelta

from app.database import parse_iso


def test_visit_pad_creates_with_24h_expiry(client):
    res = client.get("/api/pads/Project-Notes_1")
    assert res.status_code == 200
    data = res.json()
    assert data["slug"] == "Project-Notes_1"
    assert data["protected"] is False
    assert data["unlocked"] is True
    assert data["content"] == ""
    assert data["version"] == 1

    # Lowercase variant is distinct and exact case is preserved
    res_upper = client.get("/api/pads/RAJ123")
    assert res_upper.status_code == 200
    assert res_upper.json()["slug"] == "RAJ123"

    created = parse_iso(data["created_at"])
    expires = parse_iso(data["expires_at"])
    delta = expires - created
    assert timedelta(hours=23, minutes=59) <= delta <= timedelta(hours=24, seconds=5)


def test_save_text_increments_version_and_preserves_expiry(client):
    initial = client.get("/api/pads/save-test").json()
    original_expires_at = initial["expires_at"]

    save1 = client.patch(
        "/api/pads/save-test",
        json={"content": "Hello Snippa!", "expected_version": 1},
    )
    assert save1.status_code == 200
    d1 = save1.json()
    assert d1["content"] == "Hello Snippa!"
    assert d1["version"] == 2
    assert d1["expires_at"] == original_expires_at

    # Re-reading returns saved text and identical expires_at
    reloaded = client.get("/api/pads/save-test").json()
    assert reloaded["content"] == "Hello Snippa!"
    assert reloaded["version"] == 2
    assert reloaded["expires_at"] == original_expires_at


def test_concurrent_edit_conflict_prevents_silent_overwrite(client):
    client.get("/api/pads/collab-pad")

    # Device A saves v1 -> v2
    res_a = client.patch(
        "/api/pads/collab-pad",
        json={"content": "Device A notes", "expected_version": 1},
    )
    assert res_a.status_code == 200
    assert res_a.json()["version"] == 2

    # Device B attempts to save with stale expected_version=1
    res_b = client.patch(
        "/api/pads/collab-pad",
        json={"content": "Device B notes", "expected_version": 1},
    )
    assert res_b.status_code == 409
    detail = res_b.json()["detail"]
    assert detail["latest_content"] == "Device A notes"
    assert detail["latest_version"] == 2

    # Device B can choose to force-save or merge using latest_version
    res_merge = client.patch(
        "/api/pads/collab-pad",
        json={"content": "Device A notes\nDevice B notes", "expected_version": 2},
    )
    assert res_merge.status_code == 200
    assert res_merge.json()["version"] == 3


def test_invalid_and_reserved_pad_names_rejected(client):
    assert client.get("/api/pads/bad..name").status_code == 400
    assert client.get("/api/pads/api").status_code == 400
    assert client.get("/api/pads/" + ("a" * 65)).status_code == 400


def test_websocket_realtime_broadcast(client):
    client.get("/api/pads/ws-live-pad")
    with client.websocket_connect("/api/pads/ws-live-pad/ws") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "connected"
        assert hello["slug"] == "ws-live-pad"

        save_res = client.patch(
            "/api/pads/ws-live-pad",
            headers={"X-Client-Id": "sender-device"},
            json={"content": "Live typed text", "expected_version": 1},
        )
        assert save_res.status_code == 200

        event = ws.receive_json()
        assert event["type"] == "pad_updated"
        assert event["content"] == "Live typed text"
        assert event["version"] == 2
        assert event["client_id"] == "sender-device"
