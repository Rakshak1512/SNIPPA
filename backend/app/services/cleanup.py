import threading
from datetime import timedelta
from typing import Any, Dict, List, Optional

from app.database import SupabasePadRepository, utc_now, utc_now_iso
from app.drive_repository import SupabaseDriveRepository
from app.models import CleanupReport
from app.services.storage import SupabaseStorageService

_cleanup_lock = threading.Lock()


def purge_pad_and_files(
    repo: SupabasePadRepository,
    storage: SupabaseStorageService,
    pad_id: str,
    preserve_on_storage_failure: bool = False,
) -> tuple[int, int, bool]:
    """
    Delete a pad's storage objects first (queuing any failures for retry),
    then delete the pad database row when storage cleanup succeeds (or when
    preserve_on_storage_failure is False for immediate slug reuse).
    Returns (storage_objects_deleted, storage_objects_queued_for_retry, db_deleted).
    """
    files = repo.get_pad_files_all(pad_id)
    paths = [f["storage_path"] for f in files]
    succeeded, failures = storage.delete_paths(paths)
    succeeded_set = set(succeeded)

    if failures:
        repo.enqueue_pending_deletions(failures)
        if preserve_on_storage_failure:
            # Remove only the file rows whose storage objects actually succeeded
            for f in files:
                if f["storage_path"] in succeeded_set:
                    repo.delete_pad_file(f["id"], pad_id)
            return len(succeeded), len(failures), False

    repo.delete_pad_by_id(pad_id)
    return len(succeeded), len(failures), True


def run_cleanup_cycle(
    repo: SupabasePadRepository,
    storage: SupabaseStorageService,
    drive_repo: Optional[SupabaseDriveRepository] = None,
    orphan_grace_minutes: int = 15,
) -> CleanupReport:
    """
    Execute one full 24h expiry & orphan-reconciliation cleanup pass:
    1. Retry previously failed storage deletions first.
    2. Delete expired pads & pad_files (Storage first; preserve DB metadata on Storage failure).
    3. Delete expired Drive files, folders, snippets, and shared links (Storage first).
    4. Remove orphaned objects in the bucket older than the grace period.
    5. Record safe audit entries in cleanup_logs.
    """
    with _cleanup_lock:
        now_iso = utc_now_iso()
        logs_to_record: List[Dict[str, Any]] = []
        storage_deleted = 0
        cleanup_failures = 0

        # 1. Retry queued storage deletions first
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
                for path in succeeded_paths:
                    row = path_to_row[path]
                    logs_to_record.append({
                        "item_id": None,
                        "item_type": "pad_file",
                        "expires_at": None,
                        "executed_at": now_iso,
                        "storage_status": "deleted",
                        "db_status": "deleted",
                        "failure_reason": None,
                        "retry_count": int(row.get("retry_count", 0)) + 1,
                    })
            for path, err in failed_paths.items():
                row = path_to_row[path]
                next_retry = int(row.get("retry_count", 0)) + 1
                repo.bump_pending_deletion_retry(row["id"], int(row.get("retry_count", 0)), err)
                pending_failed_count += 1
                cleanup_failures += 1
                logs_to_record.append({
                    "item_id": None,
                    "item_type": "pad_file",
                    "expires_at": None,
                    "executed_at": now_iso,
                    "storage_status": "failed",
                    "db_status": "preserved_for_retry",
                    "failure_reason": err,
                    "retry_count": next_retry,
                })

        # 2. Delete expired pads (preserving metadata if any Storage delete failed)
        expired_pads = repo.list_expired_pads(limit=200)
        pads_deleted = 0
        for pad in expired_pads:
            deleted_count, failed_count, db_deleted = purge_pad_and_files(
                repo, storage, pad["id"], preserve_on_storage_failure=True
            )
            storage_deleted += deleted_count
            if db_deleted:
                pads_deleted += 1
                logs_to_record.append({
                    "item_id": pad["id"],
                    "item_type": "pad",
                    "expires_at": pad.get("expires_at"),
                    "executed_at": now_iso,
                    "storage_status": "deleted" if deleted_count > 0 else "none",
                    "db_status": "deleted",
                    "failure_reason": None,
                    "retry_count": 0,
                })
            else:
                cleanup_failures += failed_count
                logs_to_record.append({
                    "item_id": pad["id"],
                    "item_type": "pad",
                    "expires_at": pad.get("expires_at"),
                    "executed_at": now_iso,
                    "storage_status": "failed",
                    "db_status": "preserved_for_retry",
                    "failure_reason": "One or more Storage object deletions failed; metadata preserved for retry.",
                    "retry_count": 1,
                })

        # 3. Catch any standalone expired pad_files rows
        expired_files = repo.list_expired_files(limit=500)
        if expired_files:
            file_paths = [f["storage_path"] for f in expired_files]
            succeeded, failures = storage.delete_paths(file_paths)
            succeeded_set = set(succeeded)
            storage_deleted += len(succeeded)
            if failures:
                repo.enqueue_pending_deletions(failures)
            for f in expired_files:
                spath = f["storage_path"]
                if spath in succeeded_set:
                    repo.delete_pad_file(f["id"], f["pad_id"])
                    logs_to_record.append({
                        "item_id": f["id"],
                        "item_type": "pad_file",
                        "expires_at": f.get("expires_at"),
                        "executed_at": now_iso,
                        "storage_status": "deleted",
                        "db_status": "deleted",
                        "failure_reason": None,
                        "retry_count": 0,
                    })
                else:
                    cleanup_failures += 1
                    logs_to_record.append({
                        "item_id": f["id"],
                        "item_type": "pad_file",
                        "expires_at": f.get("expires_at"),
                        "executed_at": now_iso,
                        "storage_status": "failed",
                        "db_status": "preserved_for_retry",
                        "failure_reason": failures.get(spath, "Storage deletion failed"),
                        "retry_count": 1,
                    })

        # 4. Clean expired Drive items (shared links, snippets, files, folders)
        drive_items_deleted = 0
        if drive_repo is not None:
            for sh in drive_repo.list_expired_shares(limit=200):
                drive_repo.delete_share_unscoped(sh["id"])
                drive_items_deleted += 1
                logs_to_record.append({
                    "item_id": sh["id"],
                    "item_type": "shared_link",
                    "expires_at": sh.get("expires_at"),
                    "executed_at": now_iso,
                    "storage_status": "none",
                    "db_status": "deleted",
                    "failure_reason": None,
                    "retry_count": 0,
                })

            for sn in drive_repo.list_expired_snippets(limit=200):
                drive_repo.delete_snippet_unscoped(sn["id"])
                drive_items_deleted += 1
                logs_to_record.append({
                    "item_id": sn["id"],
                    "item_type": "text_snippet",
                    "expires_at": sn.get("expires_at"),
                    "executed_at": now_iso,
                    "storage_status": "none",
                    "db_status": "deleted",
                    "failure_reason": None,
                    "retry_count": 0,
                })

            expired_drive_files = drive_repo.list_expired_drive_files(limit=200)
            if expired_drive_files:
                d_paths = [df["storage_path"] for df in expired_drive_files]
                d_succ, d_fail = storage.delete_paths(d_paths)
                d_succ_set = set(d_succ)
                storage_deleted += len(d_succ)
                if d_fail:
                    repo.enqueue_pending_deletions(d_fail)
                for df in expired_drive_files:
                    if df["storage_path"] in d_succ_set:
                        drive_repo.delete_drive_file_unscoped(df["id"])
                        drive_items_deleted += 1
                        logs_to_record.append({
                            "item_id": df["id"],
                            "item_type": "file",
                            "expires_at": df.get("expires_at"),
                            "executed_at": now_iso,
                            "storage_status": "deleted",
                            "db_status": "deleted",
                            "failure_reason": None,
                            "retry_count": 0,
                        })
                    else:
                        cleanup_failures += 1
                        logs_to_record.append({
                            "item_id": df["id"],
                            "item_type": "file",
                            "expires_at": df.get("expires_at"),
                            "executed_at": now_iso,
                            "storage_status": "failed",
                            "db_status": "preserved_for_retry",
                            "failure_reason": d_fail.get(df["storage_path"], "Storage deletion failed"),
                            "retry_count": 1,
                        })

            for fld in drive_repo.list_expired_folders(limit=200):
                drive_repo.delete_folder_unscoped(fld["id"])
                drive_items_deleted += 1
                logs_to_record.append({
                    "item_id": fld["id"],
                    "item_type": "folder",
                    "expires_at": fld.get("expires_at"),
                    "executed_at": now_iso,
                    "storage_status": "none",
                    "db_status": "deleted",
                    "failure_reason": None,
                    "retry_count": 0,
                })

        # 5. Detect and delete orphaned storage objects outside DB metadata
        orphans_deleted = 0
        known_paths = repo.get_all_known_storage_paths()
        grace_cutoff = utc_now() - timedelta(minutes=orphan_grace_minutes)
        orphan_candidates: List[str] = []

        for obj in storage.list_all_objects():
            if obj.path in known_paths:
                continue
            if obj.created_at is not None and obj.created_at > grace_cutoff:
                continue
            orphan_candidates.append(obj.path)

        if orphan_candidates:
            succeeded_orphans, failed_orphans = storage.delete_paths(orphan_candidates)
            orphans_deleted = len(succeeded_orphans)
            storage_deleted += len(succeeded_orphans)
            for _ in succeeded_orphans:
                logs_to_record.append({
                    "item_id": None,
                    "item_type": "orphan_storage",
                    "expires_at": None,
                    "executed_at": now_iso,
                    "storage_status": "deleted",
                    "db_status": "none",
                    "failure_reason": None,
                    "retry_count": 0,
                })
            if failed_orphans:
                repo.enqueue_pending_deletions(failed_orphans)
                cleanup_failures += len(failed_orphans)

        repo.record_cleanup_logs(logs_to_record)

        return CleanupReport(
            expired_pads_found=len(expired_pads),
            pads_deleted=pads_deleted,
            storage_objects_deleted=storage_deleted,
            pending_retries_succeeded=pending_succeeded_count,
            pending_retries_failed=pending_failed_count,
            orphans_deleted=orphans_deleted,
            drive_items_deleted=drive_items_deleted,
            cleanup_failures=cleanup_failures,
        )
