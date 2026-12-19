from datetime import timedelta

from app.database import utc_now
from app.services.cleanup import run_cleanup_cycle


def test_expired_pad_is_never_returned_even_before_cleanup(client, fake_repo, fake_storage):
    client.get("/api/pads/ephemeral")
    client.patch("/api/pads/ephemeral", json={"content": "Old secret text", "expected_version": 1})
    up = client.post(
        "/api/pads/ephemeral/files",
        files={"file": ("old.txt", b"old data", "text/plain")},
    ).json()
    old_dl_url = up["download_url"]

    # Force pad and file to be expired in DB (simulating > 24h elapsed before cron runs)
    raw = fake_repo.get_pad_raw_by_slug("ephemeral")
    expired_iso = (utc_now() - timedelta(minutes=1)).isoformat()
    fake_repo.pads[raw["id"]]["expires_at"] = expired_iso
    for f in fake_repo.files.values():
        f["expires_at"] = expired_iso

    # Attempting to save or download expired content fails with 410 Gone
    assert client.patch(
        "/api/pads/ephemeral",
        json={"content": "Late edit", "expected_version": 2},
    ).status_code == 410
    assert client.get(old_dl_url).status_code == 410

    # Visiting /ephemeral after expiry purges old data and returns a clean fresh pad
    fresh = client.get("/api/pads/ephemeral")
    assert fresh.status_code == 200
    fresh_data = fresh.json()
    assert fresh_data["content"] == ""
    assert fresh_data["version"] == 1
    assert len(fake_storage.objects) == 0


def test_scheduled_cleanup_deletes_expired_retries_failures_and_removes_orphans(
    client, fake_repo, fake_storage, test_settings
):
    # Create pad with 2 files
    client.get("/api/pads/cleanup-pad")
    f1 = client.post(
        "/api/pads/cleanup-pad/files",
        files={"file": ("a.txt", b"alpha", "text/plain")},
    ).json()
    f2 = client.post(
        "/api/pads/cleanup-pad/files",
        files={"file": ("b.txt", b"beta", "text/plain")},
    ).json()

    raw = fake_repo.get_pad_raw_by_slug("cleanup-pad")
    pad_id = raw["id"]
    path1 = fake_repo.files[f1["id"]]["storage_path"]
    path2 = fake_repo.files[f2["id"]]["storage_path"]

    # Simulate transient failure deleting path2, plus add an old orphaned storage object
    fake_storage.fail_deletes.add(path2)
    orphan_path = "orphan-pad-id/orphan-file.bin"
    fake_storage.objects[orphan_path] = b"orphan"
    fake_storage.created_at[orphan_path] = utc_now() - timedelta(minutes=30)

    # Mark pad expired
    expired_iso = (utc_now() - timedelta(minutes=5)).isoformat()
    fake_repo.pads[pad_id]["expires_at"] = expired_iso
    fake_repo.files[f1["id"]]["expires_at"] = expired_iso
    fake_repo.files[f2["id"]]["expires_at"] = expired_iso

    # Unauthorized cleanup call rejected
    unauth = client.post("/api/internal/cleanup", headers={"X-Cleanup-Secret": "wrong"})
    assert unauth.status_code == 401

    # Authorized cleanup call deletes path1 and orphan, preserves pad & path2 metadata for retry
    run1 = client.post(
        "/api/internal/cleanup",
        headers={"X-Cleanup-Secret": test_settings.cleanup_secret},
    )
    assert run1.status_code == 200
    r1 = run1.json()
    assert r1["expired_pads_found"] == 1
    assert r1["pads_deleted"] == 0
    assert r1["cleanup_failures"] >= 1
    assert r1["orphans_deleted"] == 1
    assert path1 not in fake_storage.objects
    assert orphan_path not in fake_storage.objects
    assert path2 in fake_storage.objects
    assert path2 in fake_repo.pending_deletions
    assert pad_id in fake_repo.pads

    # Recover storage and simulate next 5-minute cron tick -> queued retry + pad DB deletion succeed
    fake_storage.fail_deletes.clear()
    fake_repo.pending_deletions[path2]["next_retry_at"] = (
        utc_now() - timedelta(seconds=1)
    ).isoformat()
    run2 = run_cleanup_cycle(fake_repo, fake_storage)
    assert run2.pending_retries_succeeded == 1
    assert run2.pending_retries_failed == 0
    assert run2.pads_deleted == 1
    assert path2 not in fake_storage.objects
    assert path2 not in fake_repo.pending_deletions
    assert pad_id not in fake_repo.pads
    assert len(fake_repo.cleanup_logs) >= 2

    # Admin cleanup-stats endpoint blocks regular users and returns real stats to X-Cleanup-Secret
    stats_unauth = client.get("/api/internal/cleanup-stats")
    assert stats_unauth.status_code == 401
    stats_res = client.get(
        "/api/internal/cleanup-stats",
        headers={"X-Cleanup-Secret": test_settings.cleanup_secret},
    )
    assert stats_res.status_code == 200
    stats = stats_res.json()
    assert stats["successfully_deleted_items"] >= 1
    assert stats["storage_deletion_failures"] >= 1
