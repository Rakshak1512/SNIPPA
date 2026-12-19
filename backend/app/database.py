import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx
from supabase import Client, ClientOptions, create_client

from app.config import Settings, get_settings


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_now_iso() -> str:
    return utc_now().isoformat()


def parse_iso(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        normalized = value.replace("Z", "+00:00")
        dt = datetime.fromisoformat(normalized)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    raise ValueError(f"Unsupported datetime value: {value!r}")


_client_lock = threading.Lock()
_cached_client: Optional[Client] = None
_cached_key: Optional[Tuple[str, str]] = None
_shared_http_client: Optional[httpx.Client] = None


def _client_cache_clear() -> None:
    global _cached_client, _cached_key, _shared_http_client
    with _client_lock:
        _cached_client = None
        _cached_key = None
        if _shared_http_client is not None:
            try:
                _shared_http_client.close()
            except Exception:
                pass
            _shared_http_client = None


def get_supabase_client() -> Client:
    """
    Return a shared Supabase client backed by a thread-safe keep-alive httpx.Client
    connection pool so worker threads reuse warm TLS/TCP sockets instead of repeating
    cold DNS/TLS handshakes per thread.
    """
    global _cached_client, _cached_key, _shared_http_client
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_service_role_key:
        raise RuntimeError(
            "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must be set in the environment."
        )
    key = (settings.supabase_url, settings.supabase_service_role_key)
    with _client_lock:
        if _cached_client is None or _cached_key != key:
            _shared_http_client = httpx.Client(
                limits=httpx.Limits(
                    max_connections=40,
                    max_keepalive_connections=20,
                    keepalive_expiry=60.0,
                ),
                timeout=httpx.Timeout(20.0, connect=8.0),
            )
            options = ClientOptions(
                auto_refresh_token=False,
                persist_session=False,
                postgrest_client_timeout=15,
                storage_client_timeout=30,
                httpx_client=_shared_http_client,
            )
            _cached_client = create_client(
                settings.supabase_url,
                settings.supabase_service_role_key,
                options=options,
            )
            _cached_key = key
        return _cached_client


get_supabase_client.cache_clear = _client_cache_clear  # type: ignore[attr-defined]


class SupabasePadRepository:
    """Data-access layer over Supabase Postgres tables using the service role client."""

    def __init__(self, client: Client, settings: Settings) -> None:
        self.client = client
        self.settings = settings

    def get_pad_raw_by_slug(self, slug: str) -> Optional[Dict[str, Any]]:
        res = (
            self.client.table("pads")
            .select("*")
            .eq("slug", slug)
            .limit(1)
            .execute()
        )
        return res.data[0] if res.data else None

    def get_pad_meta_by_slug(self, slug: str) -> Optional[Dict[str, Any]]:
        res = (
            self.client.table("pads")
            .select("id,slug,password_hash,pw_version,created_at,updated_at,expires_at")
            .eq("slug", slug)
            .limit(1)
            .execute()
        )
        return res.data[0] if res.data else None

    def get_active_pad_by_slug(self, slug: str) -> Optional[Dict[str, Any]]:
        now_iso = utc_now_iso()
        res = (
            self.client.table("pads")
            .select("*")
            .eq("slug", slug)
            .gt("expires_at", now_iso)
            .limit(1)
            .execute()
        )
        return res.data[0] if res.data else None

    def get_active_pad_by_id(self, pad_id: str) -> Optional[Dict[str, Any]]:
        now_iso = utc_now_iso()
        res = (
            self.client.table("pads")
            .select("*")
            .eq("id", pad_id)
            .gt("expires_at", now_iso)
            .limit(1)
            .execute()
        )
        return res.data[0] if res.data else None

    def create_pad(self, slug: str) -> Dict[str, Any]:
        now = utc_now()
        expires_at = now + timedelta(hours=self.settings.pad_ttl_hours)
        payload = {
            "slug": slug,
            "content": "",
            "version": 1,
            "password_hash": None,
            "pw_version": 0,
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
            "expires_at": expires_at.isoformat(),
        }
        res = self.client.table("pads").insert(payload).execute()
        if res.data:
            return res.data[0]
        # Handle concurrent create race condition
        existing = self.get_active_pad_by_slug(slug)
        if existing:
            return existing
        raise RuntimeError("Failed to create pad.")

    def delete_pad_by_id(self, pad_id: str) -> None:
        self.client.table("pads").delete().eq("id", pad_id).execute()

    def update_pad_content(
        self,
        pad_id: str,
        content: str,
        expected_version: int,
        force: bool = False,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        """
        Update pad content with optimistic concurrency control.
        Returns (updated_pad, conflict_pad). If both are None, pad is missing or expired.
        """
        now_iso = utc_now_iso()
        if not force:
            res = (
                self.client.table("pads")
                .update({
                    "content": content,
                    "version": expected_version + 1,
                    "updated_at": now_iso,
                })
                .eq("id", pad_id)
                .eq("version", expected_version)
                .gt("expires_at", now_iso)
                .execute()
            )
            if res.data:
                return res.data[0], None
            current = self.get_active_pad_by_id(pad_id)
            if not current:
                return None, None
            return None, current

        current = self.get_active_pad_by_id(pad_id)
        if not current:
            return None, None
        res = (
            self.client.table("pads")
            .update({
                "content": content,
                "version": int(current["version"]) + 1,
                "updated_at": now_iso,
            })
            .eq("id", pad_id)
            .eq("version", current["version"])
            .gt("expires_at", now_iso)
            .execute()
        )
        if res.data:
            return res.data[0], None
        latest = self.get_active_pad_by_id(pad_id)
        if not latest:
            return None, None
        return None, latest

    def set_pad_password(
        self,
        pad_id: str,
        password_hash: Optional[str],
        new_pw_version: int,
    ) -> Optional[Dict[str, Any]]:
        now_iso = utc_now_iso()
        res = (
            self.client.table("pads")
            .update({
                "password_hash": password_hash,
                "pw_version": new_pw_version,
                "updated_at": now_iso,
            })
            .eq("id", pad_id)
            .gt("expires_at", now_iso)
            .execute()
        )
        return res.data[0] if res.data else None

    def get_pad_usage_summary(self, pad_id: str) -> Tuple[int, int]:
        now_iso = utc_now_iso()
        res = (
            self.client.table("pad_files")
            .select("stored_size")
            .eq("pad_id", pad_id)
            .gt("expires_at", now_iso)
            .execute()
        )
        rows = res.data or []
        return sum(int(row["stored_size"]) for row in rows), len(rows)

    def get_pad_used_bytes(self, pad_id: str) -> int:
        used, _ = self.get_pad_usage_summary(pad_id)
        return used

    def list_pad_files(
        self,
        pad_id: str,
        limit: int = 12,
        offset: int = 0,
    ) -> Tuple[List[Dict[str, Any]], int]:
        now_iso = utc_now_iso()
        res = (
            self.client.table("pad_files")
            .select("*", count="exact")
            .eq("pad_id", pad_id)
            .gt("expires_at", now_iso)
            .order("created_at", desc=True)
            .range(offset, offset + limit - 1)
            .execute()
        )
        total = res.count if res.count is not None else len(res.data or [])
        return list(res.data or []), int(total)

    def get_pad_files_all(self, pad_id: str) -> List[Dict[str, Any]]:
        res = (
            self.client.table("pad_files")
            .select("*")
            .eq("pad_id", pad_id)
            .execute()
        )
        return list(res.data or [])

    def get_active_file(self, file_id: str, pad_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        now_iso = utc_now_iso()
        query = (
            self.client.table("pad_files")
            .select("*")
            .eq("id", file_id)
            .gt("expires_at", now_iso)
        )
        if pad_id is not None:
            query = query.eq("pad_id", pad_id)
        res = query.limit(1).execute()
        return res.data[0] if res.data else None

    def create_pad_file(self, record: Dict[str, Any]) -> Dict[str, Any]:
        res = self.client.table("pad_files").insert(record).execute()
        if not res.data:
            raise RuntimeError("Failed to insert file metadata.")
        return res.data[0]

    def delete_pad_file(self, file_id: str, pad_id: str) -> None:
        self.client.table("pad_files").delete().eq("id", file_id).eq("pad_id", pad_id).execute()

    def list_expired_pads(self, limit: int = 200) -> List[Dict[str, Any]]:
        now_iso = utc_now_iso()
        res = (
            self.client.table("pads")
            .select("*")
            .lte("expires_at", now_iso)
            .limit(limit)
            .execute()
        )
        return list(res.data or [])

    def list_expired_files(self, limit: int = 500) -> List[Dict[str, Any]]:
        now_iso = utc_now_iso()
        res = (
            self.client.table("pad_files")
            .select("*")
            .lte("expires_at", now_iso)
            .limit(limit)
            .execute()
        )
        return list(res.data or [])

    def enqueue_pending_deletions(self, failures: Dict[str, str]) -> None:
        if not failures:
            return
        now = utc_now()
        rows = [
            {
                "storage_path": path,
                "retry_count": 0,
                "last_error": err[:500],
                "created_at": now.isoformat(),
                "next_retry_at": (now + timedelta(minutes=2)).isoformat(),
            }
            for path, err in failures.items()
        ]
        self.client.table("pending_storage_deletions").upsert(
            rows, on_conflict="storage_path"
        ).execute()

    def list_due_pending_deletions(self, limit: int = 200) -> List[Dict[str, Any]]:
        now_iso = utc_now_iso()
        res = (
            self.client.table("pending_storage_deletions")
            .select("*")
            .lte("next_retry_at", now_iso)
            .limit(limit)
            .execute()
        )
        return list(res.data or [])

    def remove_pending_deletions(self, paths: List[str]) -> None:
        if not paths:
            return
        self.client.table("pending_storage_deletions").delete().in_("storage_path", paths).execute()

    def bump_pending_deletion_retry(self, row_id: str, retry_count: int, error: str) -> None:
        next_count = retry_count + 1
        delay_minutes = min(60, 2 ** min(next_count, 6))
        next_retry = utc_now() + timedelta(minutes=delay_minutes)
        (
            self.client.table("pending_storage_deletions")
            .update({
                "retry_count": next_count,
                "last_error": error[:500],
                "next_retry_at": next_retry.isoformat(),
            })
            .eq("id", row_id)
            .execute()
        )

    def get_all_known_storage_paths(self) -> set[str]:
        known: set[str] = set()
        page_size = 1000
        offset = 0
        while True:
            res = (
                self.client.table("pad_files")
                .select("storage_path")
                .range(offset, offset + page_size - 1)
                .execute()
            )
            batch = res.data or []
            for row in batch:
                known.add(row["storage_path"])
            if len(batch) < page_size:
                break
            offset += page_size

        offset = 0
        while True:
            res = (
                self.client.table("pending_storage_deletions")
                .select("storage_path")
                .range(offset, offset + page_size - 1)
                .execute()
            )
            batch = res.data or []
            for row in batch:
                known.add(row["storage_path"])
            if len(batch) < page_size:
                break
            offset += page_size

        # Include authenticated user Drive files so pad cleanup never flags them as orphans
        try:
            offset = 0
            while True:
                res = (
                    self.client.table("files")
                    .select("storage_path")
                    .range(offset, offset + page_size - 1)
                    .execute()
                )
                batch = res.data or []
                for row in batch:
                    known.add(row["storage_path"])
                if len(batch) < page_size:
                    break
                offset += page_size
        except Exception:
            pass

        return known

    def record_cleanup_logs(self, entries: List[Dict[str, Any]]) -> None:
        if not entries:
            return
        safe_rows = [
            {
                "item_id": entry.get("item_id"),
                "item_type": entry["item_type"],
                "expires_at": entry.get("expires_at"),
                "executed_at": entry.get("executed_at") or utc_now_iso(),
                "storage_status": entry["storage_status"],
                "db_status": entry["db_status"],
                "failure_reason": (str(entry["failure_reason"])[:500] if entry.get("failure_reason") else None),
                "retry_count": int(entry.get("retry_count", 0)),
            }
            for entry in entries
        ]
        try:
            self.client.table("cleanup_logs").insert(safe_rows).execute()
        except Exception:
            # Never break cleanup if cleanup_logs migration hasn't been applied yet
            pass

    def get_cleanup_stats(self) -> Dict[str, Any]:
        now_iso = utc_now_iso()
        pending_res = (
            self.client.table("pending_storage_deletions")
            .select("id", count="exact")
            .execute()
        )
        pending_storage_count = int(pending_res.count or 0)

        expired_pads_res = (
            self.client.table("pads")
            .select("id", count="exact")
            .lte("expires_at", now_iso)
            .execute()
        )
        expired_pad_files_res = (
            self.client.table("pad_files")
            .select("id", count="exact")
            .lte("expires_at", now_iso)
            .execute()
        )
        pending_db_expired = int(expired_pads_res.count or 0) + int(expired_pad_files_res.count or 0)

        logs: List[Dict[str, Any]] = []
        total_deleted = 0
        total_failed = 0
        storage_failures = 0
        last_success = None
        breakdown: Dict[str, int] = {}

        try:
            logs_res = (
                self.client.table("cleanup_logs")
                .select("*")
                .order("executed_at", desc=True)
                .limit(200)
                .execute()
            )
            logs = list(logs_res.data or [])
            for row in logs:
                itype = row.get("item_type", "unknown")
                breakdown[itype] = breakdown.get(itype, 0) + 1
                if row.get("db_status") == "deleted":
                    total_deleted += 1
                    if last_success is None:
                        last_success = row.get("executed_at")
                if row.get("storage_status") == "failed":
                    storage_failures += 1
                if row.get("storage_status") == "failed" or row.get("db_status") in ("failed", "preserved_for_retry"):
                    total_failed += 1
        except Exception:
            logs = []

        recent_failures = [
            row
            for row in logs
            if row.get("storage_status") == "failed" or row.get("db_status") in ("failed", "preserved_for_retry")
        ][:15]

        return {
            "total_expired_items": total_deleted + pending_db_expired + pending_storage_count,
            "successfully_deleted_items": total_deleted,
            "pending_cleanup_items": pending_db_expired + pending_storage_count,
            "failed_cleanup_items": total_failed,
            "storage_deletion_failures": storage_failures,
            "last_successful_cleanup": last_success,
            "recent_failures": recent_failures,
            "recent_logs": logs[:30],
            "breakdown_by_type": breakdown,
        }
