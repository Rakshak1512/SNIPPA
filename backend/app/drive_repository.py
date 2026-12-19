from datetime import timedelta
from typing import Any, Dict, List, Optional, Tuple

from supabase import Client

from app.database import parse_iso, utc_now, utc_now_iso
from app.security import sanitize_search_query


def _default_expires_iso() -> str:
    return (utc_now() + timedelta(hours=24)).isoformat()


def _is_active_row(row: Dict[str, Any]) -> bool:
    exp = row.get("expires_at")
    if not exp:
        return True
    try:
        return parse_iso(exp) > utc_now()
    except Exception:
        return True


class SupabaseDriveRepository:
    """User-scoped PostgreSQL repository for SNIPPA Drive tables."""

    def __init__(self, client: Client) -> None:
        self.client = client

    # --- Profiles ---
    def ensure_profile(self, user_id: str, email: str) -> Optional[Dict[str, Any]]:
        try:
            res = (
                self.client.table("profiles")
                .upsert({"id": user_id, "email": email}, on_conflict="id")
                .execute()
            )
            return res.data[0] if res.data else None
        except Exception:
            return None

    def get_profile(self, user_id: str) -> Optional[Dict[str, Any]]:
        res = (
            self.client.table("profiles")
            .select("*")
            .eq("id", user_id)
            .limit(1)
            .execute()
        )
        return res.data[0] if res.data else None

    # --- Folders ---
    def list_folders(
        self,
        user_id: str,
        parent_id: Optional[str] = None,
        all_folders: bool = False,
    ) -> List[Dict[str, Any]]:
        query = self.client.table("folders").select("*").eq("user_id", user_id)
        if not all_folders:
            if parent_id is None:
                query = query.is_("parent_id", "null")
            else:
                query = query.eq("parent_id", parent_id)
        res = query.order("name", desc=False).execute()
        return [r for r in (res.data or []) if _is_active_row(r)]

    def get_folder(self, user_id: str, folder_id: str) -> Optional[Dict[str, Any]]:
        res = (
            self.client.table("folders")
            .select("*")
            .eq("id", folder_id)
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
        row = res.data[0] if res.data else None
        return row if row and _is_active_row(row) else None

    def find_folder_by_name(
        self,
        user_id: str,
        parent_id: Optional[str],
        name: str,
    ) -> Optional[Dict[str, Any]]:
        query = (
            self.client.table("folders")
            .select("*")
            .eq("user_id", user_id)
            .ilike("name", name)
        )
        if parent_id is None:
            query = query.is_("parent_id", "null")
        else:
            query = query.eq("parent_id", parent_id)
        res = query.limit(1).execute()
        row = res.data[0] if res.data else None
        return row if row and _is_active_row(row) else None

    def create_folder(
        self,
        user_id: str,
        name: str,
        parent_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        payload = {
            "user_id": user_id,
            "parent_id": parent_id,
            "name": name,
            "expires_at": _default_expires_iso(),
        }
        try:
            res = self.client.table("folders").insert(payload).execute()
        except Exception:
            payload.pop("expires_at", None)
            res = self.client.table("folders").insert(payload).execute()
        if not res.data:
            raise RuntimeError("Failed to create folder.")
        return res.data[0]

    def ensure_folder_path(
        self,
        user_id: str,
        segments: List[str],
        base_parent_id: Optional[str] = None,
    ) -> Optional[str]:
        current_parent = base_parent_id
        for segment in segments:
            existing = self.find_folder_by_name(user_id, current_parent, segment)
            if existing:
                current_parent = existing["id"]
            else:
                try:
                    created = self.create_folder(user_id, segment, parent_id=current_parent)
                    current_parent = created["id"]
                except Exception:
                    # Handle parallel folder-upload creation race
                    existing_after = self.find_folder_by_name(user_id, current_parent, segment)
                    if not existing_after:
                        raise
                    current_parent = existing_after["id"]
        return current_parent

    def rename_folder(self, user_id: str, folder_id: str, new_name: str) -> Optional[Dict[str, Any]]:
        res = (
            self.client.table("folders")
            .update({"name": new_name, "updated_at": utc_now_iso()})
            .eq("id", folder_id)
            .eq("user_id", user_id)
            .execute()
        )
        return res.data[0] if res.data else None

    def get_descendant_folder_ids(self, user_id: str, root_folder_id: str) -> List[str]:
        all_folders = self.list_folders(user_id, all_folders=True)
        children_map: Dict[str, List[str]] = {}
        for f in all_folders:
            pid = f.get("parent_id")
            if pid:
                children_map.setdefault(pid, []).append(f["id"])

        collected: List[str] = [root_folder_id]
        queue: List[str] = [root_folder_id]
        while queue:
            curr = queue.pop(0)
            for child_id in children_map.get(curr, []):
                collected.append(child_id)
                queue.append(child_id)
        return collected

    def delete_folder(self, user_id: str, folder_id: str) -> None:
        self.client.table("folders").delete().eq("id", folder_id).eq("user_id", user_id).execute()

    # --- Files ---
    def list_files(
        self,
        user_id: str,
        folder_id: Optional[str] = None,
        filter_folder: bool = True,
        category: Optional[str] = None,
        search: Optional[str] = None,
        sort_by: str = "created_at",
        sort_dir: str = "desc",
        limit: int = 24,
        offset: int = 0,
    ) -> Tuple[List[Dict[str, Any]], int]:
        query = self.client.table("files").select("*", count="exact").eq("user_id", user_id)
        if filter_folder:
            if folder_id is None:
                query = query.is_("folder_id", "null")
            else:
                query = query.eq("folder_id", folder_id)
        if category:
            if category == "documents":
                query = query.in_("category", ["document", "spreadsheet", "presentation"])
            elif category == "other":
                query = query.eq("category", "data")
            else:
                query = query.eq("category", category)
        safe_search = sanitize_search_query(search)
        if safe_search:
            query = query.ilike("file_name", f"%{safe_search}%")

        allowed_sorts = {"created_at", "file_name", "file_size", "updated_at"}
        order_col = sort_by if sort_by in allowed_sorts else "created_at"
        order_desc = sort_dir.lower() != "asc"
        res = (
            query.order(order_col, desc=order_desc)
            .range(offset, offset + limit - 1)
            .execute()
        )
        total = res.count if res.count is not None else len(res.data or [])
        active_rows = [r for r in (res.data or []) if _is_active_row(r)]
        return active_rows, int(total)

    def list_files_in_folders(self, user_id: str, folder_ids: List[str]) -> List[Dict[str, Any]]:
        if not folder_ids:
            return []
        res = (
            self.client.table("files")
            .select("*")
            .eq("user_id", user_id)
            .in_("folder_id", folder_ids)
            .execute()
        )
        return [r for r in (res.data or []) if _is_active_row(r)]

    def get_file(self, user_id: str, file_id: str) -> Optional[Dict[str, Any]]:
        res = (
            self.client.table("files")
            .select("*")
            .eq("id", file_id)
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
        row = res.data[0] if res.data else None
        return row if row and _is_active_row(row) else None

    def find_file_in_folder(
        self,
        user_id: str,
        folder_id: Optional[str],
        file_name: str,
    ) -> Optional[Dict[str, Any]]:
        query = (
            self.client.table("files")
            .select("*")
            .eq("user_id", user_id)
            .ilike("file_name", file_name)
        )
        if folder_id is None:
            query = query.is_("folder_id", "null")
        else:
            query = query.eq("folder_id", folder_id)
        res = query.limit(1).execute()
        row = res.data[0] if res.data else None
        return row if row and _is_active_row(row) else None

    def create_file(self, record: Dict[str, Any]) -> Dict[str, Any]:
        payload = {**record, "expires_at": record.get("expires_at") or _default_expires_iso()}
        try:
            res = self.client.table("files").insert(payload).execute()
        except Exception:
            payload.pop("expires_at", None)
            res = self.client.table("files").insert(payload).execute()
        if not res.data:
            raise RuntimeError("Failed to create file record.")
        return res.data[0]

    def update_file_folder(
        self,
        user_id: str,
        file_id: str,
        target_folder_id: Optional[str],
    ) -> Optional[Dict[str, Any]]:
        res = (
            self.client.table("files")
            .update({"folder_id": target_folder_id, "updated_at": utc_now_iso()})
            .eq("id", file_id)
            .eq("user_id", user_id)
            .execute()
        )
        return res.data[0] if res.data else None

    def delete_file(self, user_id: str, file_id: str) -> None:
        self.client.table("files").delete().eq("id", file_id).eq("user_id", user_id).execute()

    def get_overview_stats(self, user_id: str) -> Dict[str, Any]:
        files_res = (
            self.client.table("files")
            .select("file_size,category")
            .eq("user_id", user_id)
            .execute()
        )
        files_rows = list(files_res.data or [])
        storage_used = sum(int(r["file_size"]) for r in files_rows)
        cat_counts: Dict[str, int] = {}
        for r in files_rows:
            cat = r["category"]
            cat_counts[cat] = cat_counts.get(cat, 0) + 1

        folders_res = (
            self.client.table("folders")
            .select("id", count="exact")
            .eq("user_id", user_id)
            .execute()
        )
        snippets_res = (
            self.client.table("text_snippets")
            .select("id", count="exact")
            .eq("user_id", user_id)
            .execute()
        )
        recent_res = (
            self.client.table("files")
            .select("*")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .limit(8)
            .execute()
        )

        return {
            "total_files": len(files_rows),
            "total_folders": int(folders_res.count or 0),
            "total_snippets": int(snippets_res.count or 0),
            "storage_used_bytes": storage_used,
            "category_counts": cat_counts,
            "recent_files": list(recent_res.data or []),
        }

    # --- Text Snippets ---
    def list_snippets(
        self,
        user_id: str,
        folder_id: Optional[str] = None,
        filter_folder: bool = False,
        search: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        query = self.client.table("text_snippets").select("*").eq("user_id", user_id)
        if filter_folder:
            if folder_id is None:
                query = query.is_("folder_id", "null")
            else:
                query = query.eq("folder_id", folder_id)
        safe_search = sanitize_search_query(search)
        if safe_search:
            query = query.ilike("title", f"%{safe_search}%")
        res = query.order("updated_at", desc=True).execute()
        return [r for r in (res.data or []) if _is_active_row(r)]

    def get_snippet(self, user_id: str, snippet_id: str) -> Optional[Dict[str, Any]]:
        res = (
            self.client.table("text_snippets")
            .select("*")
            .eq("id", snippet_id)
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
        row = res.data[0] if res.data else None
        return row if row and _is_active_row(row) else None

    def create_snippet(
        self,
        user_id: str,
        title: str,
        content: str,
        folder_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        payload = {
            "user_id": user_id,
            "title": title,
            "content": content,
            "folder_id": folder_id,
            "expires_at": _default_expires_iso(),
        }
        try:
            res = self.client.table("text_snippets").insert(payload).execute()
        except Exception:
            payload.pop("expires_at", None)
            res = self.client.table("text_snippets").insert(payload).execute()
        if not res.data:
            raise RuntimeError("Failed to create text snippet.")
        return res.data[0]

    def update_snippet(
        self,
        user_id: str,
        snippet_id: str,
        updates: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        updates["updated_at"] = utc_now_iso()
        res = (
            self.client.table("text_snippets")
            .update(updates)
            .eq("id", snippet_id)
            .eq("user_id", user_id)
            .execute()
        )
        return res.data[0] if res.data else None

    def delete_snippet(self, user_id: str, snippet_id: str) -> None:
        self.client.table("text_snippets").delete().eq("id", snippet_id).eq("user_id", user_id).execute()

    # --- Shared Links ---
    def create_shared_link(self, record: Dict[str, Any]) -> Dict[str, Any]:
        res = self.client.table("shared_links").insert(record).execute()
        if not res.data:
            raise RuntimeError("Failed to create share link.")
        return res.data[0]

    def get_files_by_ids(self, user_id: str, ids: List[str]) -> Dict[str, Dict[str, Any]]:
        if not ids:
            return {}
        res = (
            self.client.table("files")
            .select("id,file_name")
            .eq("user_id", user_id)
            .in_("id", list(set(ids)))
            .execute()
        )
        return {r["id"]: r for r in (res.data or [])}

    def get_folders_by_ids(self, user_id: str, ids: List[str]) -> Dict[str, Dict[str, Any]]:
        if not ids:
            return {}
        res = (
            self.client.table("folders")
            .select("id,name")
            .eq("user_id", user_id)
            .in_("id", list(set(ids)))
            .execute()
        )
        return {r["id"]: r for r in (res.data or [])}

    def get_snippets_by_ids(self, user_id: str, ids: List[str]) -> Dict[str, Dict[str, Any]]:
        if not ids:
            return {}
        res = (
            self.client.table("text_snippets")
            .select("id,title")
            .eq("user_id", user_id)
            .in_("id", list(set(ids)))
            .execute()
        )
        return {r["id"]: r for r in (res.data or [])}

    def list_shared_links(self, user_id: str) -> List[Dict[str, Any]]:
        res = (
            self.client.table("shared_links")
            .select("*")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .execute()
        )
        return list(res.data or [])

    def get_shared_link_by_id(self, user_id: str, share_id: str) -> Optional[Dict[str, Any]]:
        res = (
            self.client.table("shared_links")
            .select("*")
            .eq("id", share_id)
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
        return res.data[0] if res.data else None

    def get_shared_link_by_token(self, token: str) -> Optional[Dict[str, Any]]:
        res = (
            self.client.table("shared_links")
            .select("*")
            .eq("token", token)
            .limit(1)
            .execute()
        )
        return res.data[0] if res.data else None

    def revoke_shared_link(self, user_id: str, share_id: str) -> Optional[Dict[str, Any]]:
        res = (
            self.client.table("shared_links")
            .update({"revoked_at": utc_now_iso()})
            .eq("id", share_id)
            .eq("user_id", user_id)
            .execute()
        )
        return res.data[0] if res.data else None

    def increment_share_access(self, share_id: str, current_count: int) -> None:
        (
            self.client.table("shared_links")
            .update({"access_count": current_count + 1})
            .eq("id", share_id)
            .execute()
        )

    # --- Activity Log ---
    def log_activity(
        self,
        user_id: str,
        action: str,
        resource_type: str,
        resource_name: str,
        resource_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        try:
            self.client.table("file_activity").insert({
                "user_id": user_id,
                "action": action,
                "resource_type": resource_type,
                "resource_id": resource_id,
                "resource_name": resource_name[:255],
                "details": details or {},
            }).execute()
        except Exception:
            # Activity logging should never fail the primary user action
            pass

    def list_activity(self, user_id: str, limit: int = 30) -> List[Dict[str, Any]]:
        res = (
            self.client.table("file_activity")
            .select("*")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
        return list(res.data or [])

    # --- 24h Expiration Cleanup Helpers ---
    def list_expired_drive_files(self, limit: int = 200) -> List[Dict[str, Any]]:
        try:
            res = (
                self.client.table("files")
                .select("*")
                .lte("expires_at", utc_now_iso())
                .limit(limit)
                .execute()
            )
            return list(res.data or [])
        except Exception:
            return []

    def list_expired_folders(self, limit: int = 200) -> List[Dict[str, Any]]:
        try:
            res = (
                self.client.table("folders")
                .select("*")
                .lte("expires_at", utc_now_iso())
                .limit(limit)
                .execute()
            )
            return list(res.data or [])
        except Exception:
            return []

    def list_expired_snippets(self, limit: int = 200) -> List[Dict[str, Any]]:
        try:
            res = (
                self.client.table("text_snippets")
                .select("*")
                .lte("expires_at", utc_now_iso())
                .limit(limit)
                .execute()
            )
            return list(res.data or [])
        except Exception:
            return []

    def list_expired_shares(self, limit: int = 200) -> List[Dict[str, Any]]:
        try:
            res = (
                self.client.table("shared_links")
                .select("*")
                .lte("expires_at", utc_now_iso())
                .limit(limit)
                .execute()
            )
            return list(res.data or [])
        except Exception:
            return []

    def delete_drive_file_unscoped(self, file_id: str) -> None:
        self.client.table("files").delete().eq("id", file_id).execute()

    def delete_folder_unscoped(self, folder_id: str) -> None:
        self.client.table("folders").delete().eq("id", folder_id).execute()

    def delete_snippet_unscoped(self, snippet_id: str) -> None:
        self.client.table("text_snippets").delete().eq("id", snippet_id).execute()

    def delete_share_unscoped(self, share_id: str) -> None:
        self.client.table("shared_links").delete().eq("id", share_id).execute()
