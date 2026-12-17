from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from supabase import Client

from app.database import parse_iso


@dataclass
class StorageObjectInfo:
    path: str
    created_at: Optional[datetime]


class SupabaseStorageService:
    """Private Supabase Storage bucket operations with retries and recursive listing."""

    def __init__(self, client: Client, bucket: str) -> None:
        self.client = client
        self.bucket = bucket

    def upload_bytes(self, storage_path: str, data: bytes, content_type: str) -> None:
        res = self.client.storage.from_(self.bucket).upload(
            path=storage_path,
            file=data,
            file_options={
                "content-type": content_type,
                "upsert": "false",
            },
        )
        if not res:
            raise RuntimeError("Supabase Storage upload returned an empty response.")

    def download_bytes(self, storage_path: str) -> bytes:
        return self.client.storage.from_(self.bucket).download(storage_path)

    def inspect_uploaded_object(self, storage_path: str) -> Tuple[int, bytes]:
        """Return (content_length, header_bytes) in a single Range GET without downloading huge files."""
        import httpx

        signed_url = self.create_signed_url(storage_path, expires_in=60)
        with httpx.Client(timeout=15.0) as client:
            range_res = client.get(signed_url, headers={"Range": "bytes=0-63"})
            if range_res.status_code == 206:
                content_range = range_res.headers.get("content-range", "")
                if "/" in content_range:
                    total_str = content_range.rsplit("/", 1)[-1].strip()
                    if total_str.isdigit():
                        return int(total_str), range_res.content[:64]
            if range_res.status_code == 200:
                data = range_res.content
                return len(data), data[:64]
            head_res = client.head(signed_url)
            head_res.raise_for_status()
            total_size = int(head_res.headers.get("content-length") or 0)
            return total_size, range_res.content[:64]

    def copy_object(self, source_path: str, dest_path: str) -> None:
        self.client.storage.from_(self.bucket).copy(source_path, dest_path)

    def create_signed_upload_url(self, storage_path: str) -> Optional[str]:
        res = self.client.storage.from_(self.bucket).create_signed_upload_url(storage_path)
        if isinstance(res, dict):
            return res.get("signed_url") or res.get("signedUrl")
        return None

    def create_signed_url(
        self,
        storage_path: str,
        expires_in: int,
        download_filename: Optional[str] = None,
    ) -> str:
        options = {"download": download_filename} if download_filename else None
        res = self.client.storage.from_(self.bucket).create_signed_url(
            storage_path,
            expires_in,
            options=options,
        )
        if isinstance(res, dict):
            signed = res.get("signedURL") or res.get("signedUrl")
            if signed:
                return signed
        raise RuntimeError("Failed to generate signed storage URL.")

    def create_signed_urls(self, paths: List[str], expires_in: int) -> Dict[str, str]:
        """Batch-sign storage paths in a single Storage API request."""
        unique_paths = list(dict.fromkeys(p for p in paths if p))
        if not unique_paths:
            return {}
        try:
            res = self.client.storage.from_(self.bucket).create_signed_urls(unique_paths, expires_in)
            out: Dict[str, str] = {}
            if isinstance(res, list):
                for entry in res:
                    if not isinstance(entry, dict):
                        continue
                    path = entry.get("path")
                    signed = entry.get("signedURL") or entry.get("signedUrl")
                    if path and signed:
                        out[path] = signed
            if len(out) == len(unique_paths):
                return out
        except Exception:
            out = {}
        for path in unique_paths:
            if path not in out:
                out[path] = self.create_signed_url(path, expires_in=expires_in)
        return out

    def delete_paths(
        self,
        paths: List[str],
        max_attempts: int = 2,
    ) -> Tuple[List[str], Dict[str, str]]:
        """
        Attempt to delete storage paths in batches via the Storage API.
        Returns (succeeded_paths, failed_path_to_error).
        """
        unique_paths = list(dict.fromkeys(p for p in paths if p))
        if not unique_paths:
            return [], {}

        succeeded: List[str] = []
        remaining = list(unique_paths)
        last_error = "Storage delete failed"

        for _ in range(max_attempts):
            if not remaining:
                break
            next_remaining: List[str] = []
            for i in range(0, len(remaining), 50):
                batch = remaining[i : i + 50]
                try:
                    self.client.storage.from_(self.bucket).remove(batch)
                    succeeded.extend(batch)
                except Exception as exc:
                    last_error = str(exc)
                    # Retry individually in case one invalid key poisoned the batch
                    for single in batch:
                        try:
                            self.client.storage.from_(self.bucket).remove([single])
                            succeeded.append(single)
                        except Exception as single_exc:
                            last_error = str(single_exc)
                            next_remaining.append(single)
            remaining = next_remaining

        failures = {path: last_error for path in remaining}
        return succeeded, failures

    def list_all_objects(self) -> List[StorageObjectInfo]:
        """Recursively enumerate objects in the private bucket for orphan cleanup."""
        results: List[StorageObjectInfo] = []

        def walk(prefix: str) -> None:
            offset = 0
            limit = 100
            while True:
                entries = self.client.storage.from_(self.bucket).list(
                    path=prefix,
                    options={"limit": limit, "offset": offset},
                )
                if not entries:
                    break
                for entry in entries:
                    name = entry.get("name")
                    if not name:
                        continue
                    full_path = f"{prefix}/{name}" if prefix else name
                    # In Supabase Storage list(), folder entries have id=None and metadata=None
                    if entry.get("id") is None and entry.get("metadata") is None:
                        walk(full_path)
                    else:
                        created_raw = entry.get("created_at")
                        created_dt = None
                        if created_raw:
                            try:
                                created_dt = parse_iso(created_raw)
                            except Exception:
                                created_dt = None
                        results.append(StorageObjectInfo(path=full_path, created_at=created_dt))
                if len(entries) < limit:
                    break
                offset += limit

        walk("")
        return results
