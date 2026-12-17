import io
import uuid
import zipfile
from datetime import timedelta
from typing import Any, Dict, List, Optional, Tuple

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.database import parse_iso, utc_now
from app.dependencies import (
    AuthenticatedUser,
    get_current_user,
    get_drive_repo,
    get_storage_service,
)
from app.main import create_app
from app.rate_limit import rate_limiter
from tests.conftest import FakeStorageService


class FakeDriveRepository:
    def __init__(self) -> None:
        self.folders: Dict[str, Dict[str, Any]] = {}
        self.files: Dict[str, Dict[str, Any]] = {}
        self.snippets: Dict[str, Dict[str, Any]] = {}
        self.shares: Dict[str, Dict[str, Any]] = {}
        self.activity: List[Dict[str, Any]] = []

    def list_folders(self, user_id: str, parent_id: Optional[str] = None, all_folders: bool = False):
        rows = [
            dict(f)
            for f in self.folders.values()
            if f["user_id"] == user_id and (all_folders or f.get("parent_id") == parent_id)
        ]
        rows.sort(key=lambda r: r["name"].lower())
        return rows

    def get_folder(self, user_id: str, folder_id: str):
        f = self.folders.get(folder_id)
        return dict(f) if f and f["user_id"] == user_id else None

    def find_folder_by_name(self, user_id: str, parent_id: Optional[str], name: str):
        for f in self.folders.values():
            if (
                f["user_id"] == user_id
                and f.get("parent_id") == parent_id
                and f["name"].lower() == name.lower()
            ):
                return dict(f)
        return None

    def create_folder(self, user_id: str, name: str, parent_id: Optional[str] = None):
        now = utc_now().isoformat()
        fid = str(uuid.uuid4())
        row = {
            "id": fid,
            "user_id": user_id,
            "parent_id": parent_id,
            "name": name,
            "created_at": now,
            "updated_at": now,
        }
        self.folders[fid] = row
        return dict(row)

    def ensure_folder_path(self, user_id: str, segments: List[str], base_parent_id: Optional[str] = None):
        curr = base_parent_id
        for seg in segments:
            found = self.find_folder_by_name(user_id, curr, seg)
            if found:
                curr = found["id"]
            else:
                curr = self.create_folder(user_id, seg, parent_id=curr)["id"]
        return curr

    def rename_folder(self, user_id: str, folder_id: str, new_name: str):
        f = self.folders.get(folder_id)
        if not f or f["user_id"] != user_id:
            return None
        f["name"] = new_name
        f["updated_at"] = utc_now().isoformat()
        return dict(f)

    def get_descendant_folder_ids(self, user_id: str, root_folder_id: str) -> List[str]:
        children_map: Dict[str, List[str]] = {}
        for f in self.folders.values():
            if f["user_id"] == user_id and f.get("parent_id"):
                children_map.setdefault(f["parent_id"], []).append(f["id"])
        res = [root_folder_id]
        queue = [root_folder_id]
        while queue:
            curr = queue.pop(0)
            for cid in children_map.get(curr, []):
                res.append(cid)
                queue.append(cid)
        return res

    def delete_folder(self, user_id: str, folder_id: str):
        desc = set(self.get_descendant_folder_ids(user_id, folder_id))
        for fid in desc:
            self.folders.pop(fid, None)
        for file_id in [k for k, v in self.files.items() if v["user_id"] == user_id and v.get("folder_id") in desc]:
            del self.files[file_id]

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
        rows = [dict(r) for r in self.files.values() if r["user_id"] == user_id]
        if filter_folder:
            rows = [r for r in rows if r.get("folder_id") == folder_id]
        if category:
            if category == "documents":
                rows = [r for r in rows if r["category"] in ("document", "spreadsheet", "presentation")]
            elif category == "other":
                rows = [r for r in rows if r["category"] == "data"]
            else:
                rows = [r for r in rows if r["category"] == category]
        if search:
            q = search.strip().lower()
            rows = [r for r in rows if q in r["file_name"].lower()]
        col = sort_by if sort_by in ("created_at", "file_name", "file_size", "updated_at") else "created_at"
        rows.sort(key=lambda r: r[col], reverse=(sort_dir != "asc"))
        return rows[offset : offset + limit], len(rows)

    def list_files_in_folders(self, user_id: str, folder_ids: List[str]):
        fset = set(folder_ids)
        return [
            dict(r)
            for r in self.files.values()
            if r["user_id"] == user_id and r.get("folder_id") in fset
        ]

    def get_file(self, user_id: str, file_id: str):
        r = self.files.get(file_id)
        return dict(r) if r and r["user_id"] == user_id else None

    def find_file_in_folder(self, user_id: str, folder_id: Optional[str], file_name: str):
        for r in self.files.values():
            if (
                r["user_id"] == user_id
                and r.get("folder_id") == folder_id
                and r["file_name"].lower() == file_name.lower()
            ):
                return dict(r)
        return None

    def create_file(self, record: Dict[str, Any]):
        now = utc_now().isoformat()
        row = {**record, "created_at": now, "updated_at": now}
        self.files[row["id"]] = row
        return dict(row)

    def update_file_folder(self, user_id: str, file_id: str, target_folder_id: Optional[str]):
        r = self.files.get(file_id)
        if not r or r["user_id"] != user_id:
            return None
        r["folder_id"] = target_folder_id
        r["updated_at"] = utc_now().isoformat()
        return dict(r)

    def delete_file(self, user_id: str, file_id: str):
        r = self.files.get(file_id)
        if r and r["user_id"] == user_id:
            del self.files[file_id]

    def get_overview_stats(self, user_id: str):
        user_files = [dict(r) for r in self.files.values() if r["user_id"] == user_id]
        cats: Dict[str, int] = {}
        for r in user_files:
            cats[r["category"]] = cats.get(r["category"], 0) + 1
        user_files.sort(key=lambda r: r["created_at"], reverse=True)
        return {
            "total_files": len(user_files),
            "total_folders": len([f for f in self.folders.values() if f["user_id"] == user_id]),
            "total_snippets": len([s for s in self.snippets.values() if s["user_id"] == user_id]),
            "storage_used_bytes": sum(int(r["file_size"]) for r in user_files),
            "category_counts": cats,
            "recent_files": user_files[:8],
        }

    def list_snippets(self, user_id: str, folder_id=None, filter_folder=False, search=None):
        rows = [dict(s) for s in self.snippets.values() if s["user_id"] == user_id]
        if filter_folder:
            rows = [s for s in rows if s.get("folder_id") == folder_id]
        if search:
            rows = [s for s in rows if search.lower() in s["title"].lower()]
        rows.sort(key=lambda r: r["updated_at"], reverse=True)
        return rows

    def get_snippet(self, user_id: str, snippet_id: str):
        s = self.snippets.get(snippet_id)
        return dict(s) if s and s["user_id"] == user_id else None

    def create_snippet(self, user_id: str, title: str, content: str, folder_id=None):
        now = utc_now().isoformat()
        sid = str(uuid.uuid4())
        row = {
            "id": sid,
            "user_id": user_id,
            "folder_id": folder_id,
            "title": title,
            "content": content,
            "created_at": now,
            "updated_at": now,
        }
        self.snippets[sid] = row
        return dict(row)

    def update_snippet(self, user_id: str, snippet_id: str, updates: Dict[str, Any]):
        s = self.snippets.get(snippet_id)
        if not s or s["user_id"] != user_id:
            return None
        s.update(updates)
        s["updated_at"] = utc_now().isoformat()
        return dict(s)

    def delete_snippet(self, user_id: str, snippet_id: str):
        s = self.snippets.get(snippet_id)
        if s and s["user_id"] == user_id:
            del self.snippets[snippet_id]

    def create_shared_link(self, record: Dict[str, Any]):
        now = utc_now().isoformat()
        sid = str(uuid.uuid4())
        row = {**record, "id": sid, "revoked_at": None, "access_count": 0, "created_at": now}
        self.shares[sid] = row
        return dict(row)

    def get_files_by_ids(self, user_id: str, ids: List[str]):
        id_set = set(ids)
        return {k: v for k, v in self.files.items() if k in id_set and v["user_id"] == user_id}

    def get_folders_by_ids(self, user_id: str, ids: List[str]):
        id_set = set(ids)
        return {k: v for k, v in self.folders.items() if k in id_set and v["user_id"] == user_id}

    def get_snippets_by_ids(self, user_id: str, ids: List[str]):
        id_set = set(ids)
        return {k: v for k, v in self.snippets.items() if k in id_set and v["user_id"] == user_id}

    def list_shared_links(self, user_id: str):
        return [dict(s) for s in self.shares.values() if s["user_id"] == user_id]

    def get_shared_link_by_id(self, user_id: str, share_id: str):
        s = self.shares.get(share_id)
        return dict(s) if s and s["user_id"] == user_id else None

    def get_shared_link_by_token(self, token: str):
        for s in self.shares.values():
            if s["token"] == token:
                return dict(s)
        return None

    def revoke_shared_link(self, user_id: str, share_id: str):
        s = self.shares.get(share_id)
        if not s or s["user_id"] != user_id:
            return None
        s["revoked_at"] = utc_now().isoformat()
        return dict(s)

    def increment_share_access(self, share_id: str, current_count: int):
        if share_id in self.shares:
            self.shares[share_id]["access_count"] = current_count + 1

    def log_activity(self, user_id: str, action: str, resource_type: str, resource_name: str, resource_id=None, details=None):
        self.activity.insert(0, {
            "id": str(uuid.uuid4()),
            "user_id": user_id,
            "action": action,
            "resource_type": resource_type,
            "resource_id": resource_id,
            "resource_name": resource_name,
            "details": details or {},
            "created_at": utc_now().isoformat(),
        })

    def list_activity(self, user_id: str, limit: int = 30):
        return [dict(a) for a in self.activity if a["user_id"] == user_id][:limit]


class DriveFakeStorage(FakeStorageService):
    def copy_object(self, source_path: str, dest_path: str) -> None:
        self.objects[dest_path] = self.objects[source_path]
        self.created_at[dest_path] = utc_now()


@pytest.fixture
def drive_env(test_settings: Settings):
    from app.config import get_settings

    rate_limiter.clear()
    repo = FakeDriveRepository()
    storage = DriveFakeStorage()
    active_user = {"user": AuthenticatedUser(id="user-a", email="alice@example.com")}

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_drive_repo] = lambda: repo
    app.dependency_overrides[get_storage_service] = lambda: storage
    app.dependency_overrides[get_current_user] = lambda: active_user["user"]

    with TestClient(app) as tc:
        yield tc, repo, storage, active_user, app


def test_drive_auth_isolation_between_users(drive_env):
    client, repo, storage, active_user, _ = drive_env

    # User A uploads a private file
    up = client.post(
        "/api/drive/files",
        files={"file": ("secret.txt", b"alice secret", "text/plain")},
    )
    assert up.status_code == 201
    file_id = up.json()["id"]
    assert up.json()["storage_path"].startswith("user-a/documents/")

    # Switch to User B -> cannot see, move, copy, or delete User A's file
    active_user["user"] = AuthenticatedUser(id="user-b", email="bob@example.com")
    assert client.get("/api/drive/files").json()["total"] == 0
    assert client.get(f"/api/drive/files/{file_id}/url").status_code == 404
    assert client.delete(f"/api/drive/files/{file_id}").status_code == 404

    # Unauthenticated request without override fails with 401
    unauth_app = create_app()
    with TestClient(unauth_app) as anon:
        assert anon.get("/api/drive/overview").status_code == 401


def test_folder_hierarchy_relative_upload_zip_move_copy_and_delete(drive_env):
    client, repo, storage, _, _ = drive_env

    # Create parent folder and subfolder
    root = client.post("/api/drive/folders", json={"name": "Projects"}).json()
    sub = client.post("/api/drive/folders", json={"name": "Docs", "parent_id": root["id"]}).json()
    assert sub["parent_id"] == root["id"]

    # Upload nested folder files using browser relative_path
    u1 = client.post(
        "/api/drive/files",
        files={"file": ("spec.md", b"# Spec\nhello", "text/markdown")},
        data={"folder_id": root["id"], "relative_path": "Designs/Icons/spec.md"},
    )
    assert u1.status_code == 201
    assert u1.json()["file_name"] == "spec.md"

    # Duplicate upload into same folder rejected with 409
    dup = client.post(
        "/api/drive/files",
        files={"file": ("spec.md", b"dup", "text/markdown")},
        data={"folder_id": u1.json()["folder_id"]},
    )
    assert dup.status_code == 409

    # Copy file to Docs subfolder creates independent storage object
    copied = client.post(
        f"/api/drive/files/{u1.json()['id']}/copy",
        json={"target_folder_id": sub["id"]},
    )
    assert copied.status_code == 201
    assert copied.json()["storage_path"] != u1.json()["storage_path"]
    assert copied.json()["folder_id"] == sub["id"]

    # Move copied file to root
    moved = client.post(
        f"/api/drive/files/{copied.json()['id']}/move",
        json={"target_folder_id": None},
    )
    assert moved.status_code == 200
    assert moved.json()["folder_id"] is None

    # Download Projects folder as ZIP preserves nested paths
    zip_res = client.get(f"/api/drive/folders/{root['id']}/download-zip")
    assert zip_res.status_code == 200
    assert zip_res.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(zip_res.content)) as zf:
        names = zf.namelist()
        assert "Projects/Designs/Icons/spec.md" in names

    # Rename and delete folder cleans up storage objects
    renamed = client.patch(f"/api/drive/folders/{root['id']}", json={"name": "Archive"})
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Archive"

    del_res = client.delete(f"/api/drive/folders/{root['id']}")
    assert del_res.status_code == 204
    assert u1.json()["storage_path"] not in storage.objects
    # Copied file in root remains untouched
    assert copied.json()["storage_path"] in storage.objects


def test_drive_validation_limits_and_cleanup_on_failure(drive_env, test_settings: Settings):
    client, repo, storage, _, _ = drive_env
    test_settings.max_drive_file_size_bytes = 1024

    # Unsupported active extension blocked
    bad_ext = client.post(
        "/api/drive/files",
        files={"file": ("evil.html", b"<script>1</script>", "text/html")},
    )
    assert bad_ext.status_code == 400

    # Oversized file blocked
    too_big = client.post(
        "/api/drive/files",
        files={"file": ("big.pdf", b"%PDF" + b"0" * 1025, "application/pdf")},
    )
    assert too_big.status_code == 413
    assert len(storage.objects) == 0


def test_snippets_sharing_password_expiry_and_revocation(drive_env):
    client, repo, storage, _, _ = drive_env

    # Create text snippet and share with password
    sn = client.post(
        "/api/drive/snippets",
        json={"title": "API Notes", "content": "Secret snippet text"},
    ).json()
    share = client.post(
        "/api/drive/shares",
        json={
            "resource_type": "snippet",
            "resource_id": sn["id"],
            "password": "share-pass-123",
            "expires_in_hours": 24,
        },
    ).json()
    token = share["token"]

    meta = client.get(f"/api/shares/{token}")
    assert meta.status_code == 200
    assert meta.json()["protected"] is True

    # Wrong password rejected
    assert client.post(f"/api/shares/{token}/access", json={"password": "wrong"}).status_code == 401

    # Correct password succeeds
    ok = client.post(f"/api/shares/{token}/access", json={"password": "share-pass-123"})
    assert ok.status_code == 200
    assert ok.json()["snippet"]["content"] == "Secret snippet text"

    # Expired link returns 410
    repo.shares[share["id"]]["expires_at"] = (utc_now() - timedelta(minutes=1)).isoformat()
    assert client.get(f"/api/shares/{token}").status_code == 410

    # Reset expiry and test manual revocation
    repo.shares[share["id"]]["expires_at"] = (utc_now() + timedelta(hours=1)).isoformat()
    rev = client.post(f"/api/drive/shares/{share['id']}/revoke")
    assert rev.status_code == 200
    assert client.get(f"/api/shares/{token}").status_code == 410

    # Activity feed recorded actions
    acts = client.get("/api/drive/activity").json()
    actions = {a["action"] for a in acts}
    assert {"create_snippet", "share", "revoke_share"}.issubset(actions)


def test_drive_prepare_and_confirm_jpg_and_pdf(drive_env):
    client, repo, storage, user_a, _ = drive_env

    jpg_bytes = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
    prep_jpg = client.post(
        "/api/drive/files/prepare",
        json={
            "file_name": "photo.jpg",
            "file_size": len(jpg_bytes),
            "mime_type": "image/jpeg",
            "on_duplicate": "reject",
        },
    )
    assert prep_jpg.status_code == 200
    jpg_info = prep_jpg.json()
    assert jpg_info["bucket"] == "snippa-files"
    assert jpg_info["storage_path"].startswith(f"{user_a['user'].id}/images/")
    storage.upload_bytes(jpg_info["storage_path"], jpg_bytes, "image/jpeg")

    confirm_jpg = client.post(
        "/api/drive/files/confirm",
        json={"confirm_token": jpg_info["confirm_token"]},
    )
    assert confirm_jpg.status_code == 201
    assert confirm_jpg.json()["storage_path"] == jpg_info["storage_path"]
    assert confirm_jpg.json()["category"] == "image"

    pdf_bytes = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
    prep_pdf = client.post(
        "/api/drive/files/prepare",
        json={
            "file_name": "report.pdf",
            "file_size": len(pdf_bytes),
            "mime_type": "application/pdf",
            "on_duplicate": "reject",
        },
    )
    assert prep_pdf.status_code == 200
    pdf_info = prep_pdf.json()
    assert pdf_info["storage_path"].startswith(f"{user_a['user'].id}/documents/")
    storage.upload_bytes(pdf_info["storage_path"], pdf_bytes, "application/pdf")

    confirm_pdf = client.post(
        "/api/drive/files/confirm",
        json={"confirm_token": pdf_info["confirm_token"]},
    )
    assert confirm_pdf.status_code == 201
    assert confirm_pdf.json()["storage_path"] == pdf_info["storage_path"]
    assert confirm_pdf.json()["category"] == "document"
