import uuid
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any, Dict, List, Optional, Set, Tuple

from app.config import Settings
from app.database import parse_iso, utc_now
from app.services.storage import StorageObjectInfo


class LocalDevPadRepository:
    """In-memory repository used only in local development when Supabase env vars are unset."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.pads: Dict[str, Dict[str, Any]] = {}
        self.files: Dict[str, Dict[str, Any]] = {}
        self.pending_deletions: Dict[str, Dict[str, Any]] = {}
        self.cleanup_logs: List[Dict[str, Any]] = []

    def get_pad_raw_by_slug(self, slug: str) -> Optional[Dict[str, Any]]:
        for pad in self.pads.values():
            if pad["slug"] == slug:
                return dict(pad)
        return None

    def get_active_pad_by_slug(self, slug: str) -> Optional[Dict[str, Any]]:
        now = utc_now()
        for pad in self.pads.values():
            if pad["slug"] == slug and parse_iso(pad["expires_at"]) > now:
                return dict(pad)
        return None

    def get_active_pad_by_id(self, pad_id: str) -> Optional[Dict[str, Any]]:
        now = utc_now()
        pad = self.pads.get(pad_id)
        if pad and parse_iso(pad["expires_at"]) > now:
            return dict(pad)
        return None

    def create_pad(self, slug: str) -> Dict[str, Any]:
        now = utc_now()
        pad_id = str(uuid.uuid4())
        row = {
            "id": pad_id,
            "slug": slug,
            "content": "",
            "version": 1,
            "password_hash": None,
            "pw_version": 0,
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
            "expires_at": (now + timedelta(hours=self.settings.pad_ttl_hours)).isoformat(),
        }
        self.pads[pad_id] = row
        return dict(row)

    def delete_pad_by_id(self, pad_id: str) -> None:
        self.pads.pop(pad_id, None)
        for fid in [k for k, v in self.files.items() if v["pad_id"] == pad_id]:
            del self.files[fid]

    def update_pad_content(
        self,
        pad_id: str,
        content: str,
        expected_version: int,
        force: bool = False,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        now = utc_now()
        pad = self.pads.get(pad_id)
        if not pad or parse_iso(pad["expires_at"]) <= now:
            return None, None
        if not force and int(pad["version"]) != expected_version:
            return None, dict(pad)
        pad["content"] = content
        pad["version"] = int(pad["version"]) + 1
        pad["updated_at"] = now.isoformat()
        return dict(pad), None

    def set_pad_password(
        self,
        pad_id: str,
        password_hash: Optional[str],
        new_pw_version: int,
    ) -> Optional[Dict[str, Any]]:
        now = utc_now()
        pad = self.pads.get(pad_id)
        if not pad or parse_iso(pad["expires_at"]) <= now:
            return None
        pad["password_hash"] = password_hash
        pad["pw_version"] = new_pw_version
        pad["updated_at"] = now.isoformat()
        return dict(pad)

    def get_pad_used_bytes(self, pad_id: str) -> int:
        used, _ = self.get_pad_usage_summary(pad_id)
        return used

    def get_pad_usage_summary(self, pad_id: str) -> Tuple[int, int]:
        now = utc_now()
        sizes = [
            int(f["stored_size"])
            for f in self.files.values()
            if f["pad_id"] == pad_id and parse_iso(f["expires_at"]) > now
        ]
        return sum(sizes), len(sizes)

    def get_pad_meta_by_slug(self, slug: str) -> Optional[Dict[str, Any]]:
        return self.get_pad_raw_by_slug(slug)

    def list_pad_files(
        self,
        pad_id: str,
        limit: int = 12,
        offset: int = 0,
    ) -> Tuple[List[Dict[str, Any]], int]:
        now = utc_now()
        matching = [
            dict(f)
            for f in self.files.values()
            if f["pad_id"] == pad_id and parse_iso(f["expires_at"]) > now
        ]
        matching.sort(key=lambda r: r["created_at"], reverse=True)
        return matching[offset : offset + limit], len(matching)

    def get_pad_files_all(self, pad_id: str) -> List[Dict[str, Any]]:
        return [dict(f) for f in self.files.values() if f["pad_id"] == pad_id]

    def get_active_file(self, file_id: str, pad_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        now = utc_now()
        f = self.files.get(file_id)
        if not f or parse_iso(f["expires_at"]) <= now:
            return None
        if pad_id is not None and f["pad_id"] != pad_id:
            return None
        return dict(f)

    def create_pad_file(self, record: Dict[str, Any]) -> Dict[str, Any]:
        self.files[record["id"]] = dict(record)
        return dict(record)

    def delete_pad_file(self, file_id: str, pad_id: str) -> None:
        f = self.files.get(file_id)
        if f and f["pad_id"] == pad_id:
            del self.files[file_id]

    def list_expired_pads(self, limit: int = 200) -> List[Dict[str, Any]]:
        now = utc_now()
        return [dict(p) for p in self.pads.values() if parse_iso(p["expires_at"]) <= now][:limit]

    def list_expired_files(self, limit: int = 500) -> List[Dict[str, Any]]:
        now = utc_now()
        return [dict(f) for f in self.files.values() if parse_iso(f["expires_at"]) <= now][:limit]

    def enqueue_pending_deletions(self, failures: Dict[str, str]) -> None:
        now = utc_now()
        for path, err in failures.items():
            if path in self.pending_deletions:
                continue
            self.pending_deletions[path] = {
                "id": str(uuid.uuid4()),
                "storage_path": path,
                "retry_count": 0,
                "last_error": err[:500],
                "created_at": now.isoformat(),
                "next_retry_at": (now + timedelta(minutes=2)).isoformat(),
            }

    def list_due_pending_deletions(self, limit: int = 200) -> List[Dict[str, Any]]:
        now = utc_now()
        return [
            dict(row)
            for row in self.pending_deletions.values()
            if parse_iso(row["next_retry_at"]) <= now
        ][:limit]

    def remove_pending_deletions(self, paths: List[str]) -> None:
        for path in paths:
            self.pending_deletions.pop(path, None)

    def bump_pending_deletion_retry(self, row_id: str, retry_count: int, error: str) -> None:
        for row in self.pending_deletions.values():
            if row["id"] == row_id:
                row["retry_count"] = retry_count + 1
                row["last_error"] = error[:500]
                row["next_retry_at"] = (utc_now() + timedelta(minutes=2)).isoformat()
                break

    def get_all_known_storage_paths(self) -> Set[str]:
        paths = {f["storage_path"] for f in self.files.values()}
        paths.update(self.pending_deletions.keys())
        return paths

    def record_cleanup_logs(self, entries: List[Dict[str, Any]]) -> None:
        for entry in entries:
            self.cleanup_logs.insert(
                0,
                {
                    "id": str(uuid.uuid4()),
                    "item_id": entry.get("item_id"),
                    "item_type": entry["item_type"],
                    "expires_at": entry.get("expires_at"),
                    "executed_at": entry.get("executed_at") or utc_now().isoformat(),
                    "storage_status": entry["storage_status"],
                    "db_status": entry["db_status"],
                    "failure_reason": entry.get("failure_reason"),
                    "retry_count": int(entry.get("retry_count", 0)),
                },
            )

    def get_cleanup_stats(self) -> Dict[str, Any]:
        now = utc_now()
        pending_db = len([p for p in self.pads.values() if parse_iso(p["expires_at"]) <= now])
        deleted = [r for r in self.cleanup_logs if r["db_status"] == "deleted"]
        failures = [r for r in self.cleanup_logs if r["storage_status"] == "failed" or r["db_status"] in ("failed", "preserved_for_retry")]
        breakdown: Dict[str, int] = {}
        for r in self.cleanup_logs:
            breakdown[r["item_type"]] = breakdown.get(r["item_type"], 0) + 1
        return {
            "total_expired_items": len(deleted) + pending_db + len(self.pending_deletions),
            "successfully_deleted_items": len(deleted),
            "pending_cleanup_items": pending_db + len(self.pending_deletions),
            "failed_cleanup_items": len(failures),
            "storage_deletion_failures": len([r for r in self.cleanup_logs if r["storage_status"] == "failed"]),
            "last_successful_cleanup": deleted[0]["executed_at"] if deleted else None,
            "recent_failures": failures[:15],
            "recent_logs": self.cleanup_logs[:30],
            "breakdown_by_type": breakdown,
        }


class LocalDevStorageService:
    """In-memory storage bucket used only in local development when Supabase env vars are unset."""

    def __init__(self, repo: LocalDevPadRepository) -> None:
        self.repo = repo
        self.objects: Dict[str, bytes] = {}
        self.created_at: Dict[str, datetime] = {}

    def upload_bytes(self, storage_path: str, data: bytes, content_type: str) -> None:
        self.objects[storage_path] = data
        self.created_at[storage_path] = utc_now()

    def download_bytes(self, storage_path: str) -> bytes:
        if storage_path not in self.objects:
            raise FileNotFoundError(storage_path)
        return self.objects[storage_path]

    def inspect_uploaded_object(self, storage_path: str) -> Tuple[int, bytes]:
        data = self.download_bytes(storage_path)
        return len(data), data[:64]

    def create_signed_upload_url(self, storage_path: str) -> Optional[str]:
        return None

    def create_signed_url(
        self,
        storage_path: str,
        expires_in: int,
        download_filename: Optional[str] = None,
    ) -> str:
        # Local dev fallback points to the signed backend download endpoint via file lookup
        for file_id, record in self.repo.files.items():
            if record["storage_path"] == storage_path:
                from app.security import create_download_token

                token, _ = create_download_token(
                    file_id=file_id,
                    pad_id=record["pad_id"],
                    disposition="inline",
                    ttl_seconds=expires_in,
                    expires_at_ts=parse_iso(record["expires_at"]).timestamp(),
                    secret=self.repo.settings.pad_token_secret,
                )
                return f"/api/files/{file_id}/download?token={token}"
        return ""

    def create_signed_urls(self, paths: List[str], expires_in: int) -> Dict[str, str]:
        return {p: self.create_signed_url(p, expires_in=expires_in) for p in dict.fromkeys(paths) if p}

    def delete_paths(
        self,
        paths: List[str],
        max_attempts: int = 2,
    ) -> Tuple[List[str], Dict[str, str]]:
        succeeded: List[str] = []
        for path in dict.fromkeys(paths):
            self.objects.pop(path, None)
            self.created_at.pop(path, None)
            succeeded.append(path)
        return succeeded, {}

    def list_all_objects(self) -> List[StorageObjectInfo]:
        return [
            StorageObjectInfo(path=path, created_at=self.created_at.get(path))
            for path in self.objects
        ]


@lru_cache
def get_local_dev_store(secret: str) -> Tuple[LocalDevPadRepository, LocalDevStorageService]:
    from app.config import get_settings

    settings = get_settings()
    repo = LocalDevPadRepository(settings)
    storage = LocalDevStorageService(repo)
    return repo, storage
