from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class PadStateResponse(BaseModel):
    slug: str
    protected: bool
    unlocked: bool
    content: Optional[str] = None
    version: Optional[int] = None
    created_at: datetime
    updated_at: datetime
    expires_at: datetime
    used_bytes: int = 0
    file_count: int = 0
    max_pad_bytes: int
    max_file_bytes: int
    access_token: Optional[str] = None


class PadUpdateRequest(BaseModel):
    content: str = Field(..., max_length=500_000)
    expected_version: int = Field(..., ge=1)
    force: bool = False


class PadUpdateResponse(BaseModel):
    slug: str
    content: str
    version: int
    updated_at: datetime
    expires_at: datetime


class PadConflictDetail(BaseModel):
    message: str
    latest_content: str
    latest_version: int
    updated_at: datetime


class PadPasswordSetRequest(BaseModel):
    password: str = Field(..., min_length=4, max_length=128)
    current_password: Optional[str] = Field(default=None, max_length=128)


class PadPasswordRemoveRequest(BaseModel):
    current_password: Optional[str] = Field(default=None, max_length=128)


class PadUnlockRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=128)


class PadPasswordActionResponse(BaseModel):
    slug: str
    protected: bool
    unlocked: bool
    access_token: Optional[str] = None
    expires_at: datetime


class PadFileItem(BaseModel):
    id: str
    original_filename: str
    mime_type: str
    is_image: bool
    is_compressed: bool
    original_size: int
    stored_size: int
    sha256: str
    created_at: datetime
    expires_at: datetime
    preview_url: Optional[str] = None
    download_url: str


class PadFileListResponse(BaseModel):
    items: List[PadFileItem]
    total: int
    limit: int
    offset: int
    has_more: bool
    used_bytes: int
    max_pad_bytes: int


class CleanupReport(BaseModel):
    expired_pads_found: int
    pads_deleted: int
    storage_objects_deleted: int
    pending_retries_succeeded: int
    pending_retries_failed: int
    orphans_deleted: int
    drive_items_deleted: int = 0
    cleanup_failures: int = 0


class CleanupLogItem(BaseModel):
    id: Optional[str] = None
    item_id: Optional[str] = None
    item_type: str
    expires_at: Optional[datetime] = None
    executed_at: datetime
    storage_status: str
    db_status: str
    failure_reason: Optional[str] = None
    retry_count: int = 0


class CleanupStatsResponse(BaseModel):
    total_expired_items: int
    successfully_deleted_items: int
    pending_cleanup_items: int
    failed_cleanup_items: int
    storage_deletion_failures: int
    last_successful_cleanup: Optional[datetime] = None
    recent_failures: List[CleanupLogItem] = []
    recent_logs: List[CleanupLogItem] = []
    breakdown_by_type: dict = {}
