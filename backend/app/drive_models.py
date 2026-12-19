from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class AuthCredentialsRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=6, max_length=128)


class AuthRefreshRequest(BaseModel):
    refresh_token: str = Field(..., min_length=10)


class AuthUserInfo(BaseModel):
    id: str
    email: str


class AuthSessionResponse(BaseModel):
    user: AuthUserInfo
    access_token: Optional[str] = None
    refresh_token: Optional[str] = None
    expires_at: Optional[int] = None
    confirmation_required: bool = False


class FolderCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    parent_id: Optional[str] = None


class FolderRenameRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)


class FolderItem(BaseModel):
    id: str
    user_id: str
    parent_id: Optional[str] = None
    name: str
    created_at: datetime
    updated_at: datetime
    expires_at: Optional[datetime] = None


class DriveFileItem(BaseModel):
    id: str
    user_id: str
    folder_id: Optional[str] = None
    file_name: str
    mime_type: str
    category: str
    file_size: int
    storage_path: str
    sha256: str
    created_at: datetime
    updated_at: datetime
    expires_at: Optional[datetime] = None
    preview_url: Optional[str] = None
    download_url: Optional[str] = None


class DriveFileListResponse(BaseModel):
    items: List[DriveFileItem]
    total: int
    limit: int
    offset: int
    has_more: bool


class FileMoveOrCopyRequest(BaseModel):
    target_folder_id: Optional[str] = None


class TextSnippetCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    content: str = Field(default="", max_length=500_000)
    folder_id: Optional[str] = None


class TextSnippetUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=160)
    content: Optional[str] = Field(default=None, max_length=500_000)
    folder_id: Optional[str] = None


class TextSnippetItem(BaseModel):
    id: str
    user_id: str
    folder_id: Optional[str] = None
    title: str
    content: str
    created_at: datetime
    updated_at: datetime
    expires_at: Optional[datetime] = None


class SharedLinkCreateRequest(BaseModel):
    resource_type: str = Field(..., pattern="^(file|folder|snippet)$")
    resource_id: str
    password: Optional[str] = Field(default=None, min_length=4, max_length=128)
    expires_in_hours: Optional[int] = Field(default=None, ge=1, le=8760)


class SharedLinkItem(BaseModel):
    id: str
    token: str
    resource_type: str
    file_id: Optional[str] = None
    folder_id: Optional[str] = None
    snippet_id: Optional[str] = None
    resource_name: Optional[str] = None
    protected: bool
    expires_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    access_count: int
    created_at: datetime


class ShareAccessRequest(BaseModel):
    password: Optional[str] = Field(default=None, max_length=128)


class ShareMetadataResponse(BaseModel):
    token: str
    resource_type: str
    protected: bool
    expires_at: Optional[datetime] = None
    created_at: datetime


class ShareContentResponse(BaseModel):
    token: str
    resource_type: str
    expires_at: Optional[datetime] = None
    file: Optional[DriveFileItem] = None
    folder: Optional[FolderItem] = None
    folder_files: List[DriveFileItem] = []
    folder_subfolders: List[FolderItem] = []
    snippet: Optional[TextSnippetItem] = None
    download_zip_url: Optional[str] = None


class ActivityItem(BaseModel):
    id: str
    action: str
    resource_type: str
    resource_id: Optional[str] = None
    resource_name: str
    details: Dict[str, Any] = {}
    created_at: datetime


class DriveOverviewResponse(BaseModel):
    total_files: int
    total_folders: int
    total_snippets: int
    storage_used_bytes: int
    max_file_bytes: int
    category_counts: Dict[str, int]
    recent_files: List[DriveFileItem]


class DriveUploadPrepareRequest(BaseModel):
    file_name: str = Field(..., min_length=1, max_length=255)
    file_size: int = Field(..., ge=0)
    mime_type: Optional[str] = Field(default="application/octet-stream", max_length=150)
    folder_id: Optional[str] = None
    relative_path: Optional[str] = Field(default=None, max_length=1000)
    on_duplicate: str = Field(default="reject", pattern="^(reject|rename)$")


class DriveUploadPrepareResponse(BaseModel):
    file_id: str
    bucket: str
    storage_path: str
    safe_name: str
    safe_mime: str
    category: str
    folder_id: Optional[str] = None
    signed_upload_url: Optional[str] = None
    confirm_token: str


class DriveUploadConfirmRequest(BaseModel):
    confirm_token: str = Field(..., min_length=10)
    sha256: Optional[str] = Field(default=None, max_length=64)
