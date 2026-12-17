from datetime import timedelta
from typing import List

from app.database import SupabasePadRepository, utc_now
from app.models import CleanupReport
from app.services.storage import SupabaseStorageService


def purge_pad_and_files(
    repo: SupabasePadRepository,
    storage: SupabaseStorageService,
    pad_id: str,
) -> tuple[int, int]:
    """
    Delete a pad's storage objects first (queuing any failures for retry),
    then delete the pad database row.
    Returns (storage_objects_deleted, storage_objects_queued_for_retry).
    """
    files = repo.get_pad_files_all(pad_id)
    paths = [f["storage_path"] for f in files]
    succeeded, failures = storage.delete_paths(paths)
    if failures:
        repo.enqueue_pending_deletions(failures)
    repo.delete_pad_by_id(pad_id)
    return len(succeeded), len(failures)


def run_cleanup_cycle(
    repo: SupabasePadRepository,
    storage: SupabaseStorageService,
    orphan_grace_minutes: int = 15,
) -> CleanupReport:
    """
    Execute one full 24h expiry & orphan-reconciliation cleanup pass:
    1. Delete expired pads + their storage objects (queueing failures).
    2. Delete any standalone expired pad_files rows + their storage objects.
    3. Retry previously failed storage deletions.
    4. Remove orphaned objects in the bucket older than the grace period.
    """
    expired_pads = repo.list_expired_pads(limit=200)
    pads_deleted = 0
    storage_deleted = 0

    for pad in expired_pads:
        deleted_count, _ = purge_pad_and_files(repo, storage, pad["id"])
        pads_deleted += 1
        storage_deleted += deleted_count

    # Catch any expired files whose pad row was somehow still active or inconsistent
    expired_files = repo.list_expired_files(limit=500)
    if expired_files:
        file_paths = [f["storage_path"] for f in expired_files]
        succeeded, failures = storage.delete_paths(file_paths)
        storage_deleted += len(succeeded)
        if failures:
            repo.enqueue_pending_deletions(failures)
        for f in expired_files:
            repo.delete_pad_file(f["id"], f["pad_id"])

    # Retry queued storage deletions
    pending_rows = repo.list_due_pending_deletions(limit=200)
    pending_succeeded_count = 0
    pending_failed_count = 0
    if pending_rows:
        path_to_row = {row["storage_path"]: row for row in pending_rows}
        succeeded_paths, failed_paths = storage.delete_paths(list(path_to_row.keys()))
        if succeeded_paths:
            repo.remove_pending_deletions(succeeded_paths)
            pending_succeeded_count = len(succeeded_paths)
            storage_deleted += len(succeeded_paths)
        for path, err in failed_paths.items():
            row = path_to_row[path]
            repo.bump_pending_deletion_retry(row["id"], int(row["retry_count"]), err)
            pending_failed_count += 1

    # Detect and delete orphaned storage objects outside DB metadata
    orphans_deleted = 0
    known_paths = repo.get_all_known_storage_paths()
    grace_cutoff = utc_now() - timedelta(minutes=orphan_grace_minutes)
    orphan_candidates: List[str] = []

    for obj in storage.list_all_objects():
        if obj.path in known_paths:
            continue
        if obj.created_at is not None and obj.created_at > grace_cutoff:
            # Recently uploaded; skip in case DB insert is still committing
            continue
        orphan_candidates.append(obj.path)

    if orphan_candidates:
        succeeded_orphans, failed_orphans = storage.delete_paths(orphan_candidates)
        orphans_deleted = len(succeeded_orphans)
        storage_deleted += len(succeeded_orphans)
        if failed_orphans:
            repo.enqueue_pending_deletions(failed_orphans)

    return CleanupReport(
        expired_pads_found=len(expired_pads),
        pads_deleted=pads_deleted,
        storage_objects_deleted=storage_deleted,
        pending_retries_succeeded=pending_succeeded_count,
        pending_retries_failed=pending_failed_count,
        orphans_deleted=orphans_deleted,
    )
