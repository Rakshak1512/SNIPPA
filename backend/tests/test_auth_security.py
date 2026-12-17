def test_argon2_password_protection_and_unlock_flow(client, fake_repo):
    client.get("/api/pads/secret-pad")
    client.patch("/api/pads/secret-pad", json={"content": "Top secret note", "expected_version": 1})

    # Set password
    set_res = client.post(
        "/api/pads/secret-pad/password",
        json={"password": "correct-horse-battery"},
    )
    assert set_res.status_code == 200
    token = set_res.json()["access_token"]
    assert token

    # Stored hash uses Argon2id
    raw_pad = fake_repo.get_pad_raw_by_slug("secret-pad")
    assert raw_pad["password_hash"].startswith("$argon2")

    # Any new visit without explicit X-Pad-Token (even same client) must ask for password
    anon_get = client.get("/api/pads/secret-pad")
    assert anon_get.status_code == 200
    assert anon_get.json()["protected"] is True
    assert anon_get.json()["unlocked"] is False
    assert anon_get.json()["content"] is None
    assert anon_get.json()["version"] is None

    assert client.patch(
        "/api/pads/secret-pad",
        json={"content": "Hacked", "expected_version": 2},
    ).status_code == 401
    assert client.get("/api/pads/secret-pad/files").status_code == 401

    # Wrong password fails
    bad_unlock = client.post(
        "/api/pads/secret-pad/unlock",
        json={"password": "wrong-password"},
    )
    assert bad_unlock.status_code == 401

    # Correct password unlocks
    good_unlock = client.post(
        "/api/pads/secret-pad/unlock",
        json={"password": "correct-horse-battery"},
    )
    assert good_unlock.status_code == 200
    new_token = good_unlock.json()["access_token"]

    unlocked_get = client.get(
        "/api/pads/secret-pad",
        headers={"X-Pad-Token": new_token},
    )
    assert unlocked_get.status_code == 200
    assert unlocked_get.json()["unlocked"] is True
    assert unlocked_get.json()["content"] == "Top secret note"


def test_changing_password_invalidates_old_tokens(client):
    client.get("/api/pads/rotate-pw")
    first = client.post("/api/pads/rotate-pw/password", json={"password": "first-password"}).json()
    old_token = first["access_token"]

    # Change password
    second = client.post(
        "/api/pads/rotate-pw/password",
        headers={"X-Pad-Token": old_token},
        json={"password": "second-password", "current_password": "first-password"},
    )
    assert second.status_code == 200
    new_token = second.json()["access_token"]

    # Old token no longer works
    res_old = client.get("/api/pads/rotate-pw", headers={"X-Pad-Token": old_token})
    assert res_old.json()["unlocked"] is False

    # New token works
    res_new = client.get("/api/pads/rotate-pw", headers={"X-Pad-Token": new_token})
    assert res_new.json()["unlocked"] is True


def test_security_headers_present(client):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["x-frame-options"] == "DENY"
    assert "default-src 'none'" in res.headers["content-security-policy"]
