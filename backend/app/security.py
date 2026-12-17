import base64
import hashlib
import hmac
import json
import re
import time
from typing import Any, Dict, Optional, Tuple
from urllib.parse import quote

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import HTTPException, status

PAD_SLUG_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
RESERVED_PAD_SLUGS = frozenset({
    "api",
    "auth",
    "drive",
    "s",
    "shares",
    "health",
    "internal",
    "docs",
    "redoc",
    "openapi.json",
    "assets",
    "static",
    "favicon.ico",
    "robots.txt",
})

DRIVE_EXTENSION_CATEGORIES = {
    # Images
    ".jpg": ("image/jpeg", "image"),
    ".jpeg": ("image/jpeg", "image"),
    ".png": ("image/png", "image"),
    ".gif": ("image/gif", "image"),
    ".webp": ("image/webp", "image"),
    ".bmp": ("image/bmp", "image"),
    ".avif": ("image/avif", "image"),
    ".heic": ("image/heic", "image"),
    # Documents
    ".pdf": ("application/pdf", "document"),
    ".doc": ("application/msword", "document"),
    ".docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", "document"),
    ".txt": ("text/plain", "document"),
    ".md": ("text/markdown", "document"),
    ".rtf": ("application/rtf", "document"),
    # Spreadsheets
    ".xls": ("application/vnd.ms-excel", "spreadsheet"),
    ".xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "spreadsheet"),
    ".csv": ("text/csv", "spreadsheet"),
    # Presentations
    ".ppt": ("application/vnd.ms-powerpoint", "presentation"),
    ".pptx": ("application/vnd.openxmlformats-officedocument.presentationml.presentation", "presentation"),
    # Videos
    ".mp4": ("video/mp4", "video"),
    ".webm": ("video/webm", "video"),
    ".mov": ("video/quicktime", "video"),
    ".avi": ("video/x-msvideo", "video"),
    ".mkv": ("video/x-matroska", "video"),
    # Audio
    ".mp3": ("audio/mpeg", "audio"),
    ".wav": ("audio/wav", "audio"),
    ".ogg": ("audio/ogg", "audio"),
    ".m4a": ("audio/mp4", "audio"),
    # Archives
    ".zip": ("application/zip", "archive"),
    ".7z": ("application/x-7z-compressed", "archive"),
    ".rar": ("application/vnd.rar", "archive"),
    ".tar": ("application/x-tar", "archive"),
    ".gz": ("application/gzip", "archive"),
    # Data
    ".json": ("application/json", "data"),
    ".xml": ("application/xml", "data"),
}

SAFE_IMAGE_PREVIEW_MIMES = frozenset({
    "image/jpeg",
    "image/png",
    "image/webp",
    "image/gif",
})

IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp", ".gif"})
ACTIVE_DANGEROUS_EXTENSIONS = frozenset({
    ".html", ".htm", ".xhtml", ".svg", ".svgz", ".xml", ".js", ".mjs", ".swf"
})
ACTIVE_DANGEROUS_MIMES = frozenset({
    "text/html",
    "application/xhtml+xml",
    "image/svg+xml",
    "text/xml",
    "application/xml",
    "application/javascript",
    "text/javascript",
})

_password_hasher = PasswordHasher(
    time_cost=2,
    memory_cost=65536,
    parallelism=1,
)


def validate_pad_slug(raw_slug: str) -> str:
    slug = raw_slug.strip()
    if not PAD_SLUG_RE.match(slug):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Pad name must be 1-64 characters using only letters, numbers, hyphens, or underscores.",
        )
    if slug.lower() in RESERVED_PAD_SLUGS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="That pad name is reserved.",
        )
    return slug


def sanitize_filename(raw_name: Optional[str]) -> str:
    if not raw_name:
        return "file"
    # Strip any directory traversal components across POSIX/Windows separators
    name = raw_name.replace("\\", "/").split("/")[-1]
    # Remove control chars and null bytes
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()
    # Prevent hidden dot-only or traversal names
    while ".." in name:
        name = name.replace("..", ".")
    name = name.strip(". ")
    # Replace unsafe filesystem/header characters
    name = re.sub(r'[<>:"/\\|?*]', "_", name)
    if not name:
        return "file"
    if len(name) > 180:
        if "." in name:
            stem, ext = name.rsplit(".", 1)
            ext = ext[:16]
            name = f"{stem[:180 - len(ext) - 1]}.{ext}"
        else:
            name = name[:180]
    return name


def get_extension(filename: str) -> str:
    if "." not in filename:
        return ""
    return "." + filename.rsplit(".", 1)[-1].lower()


def detect_safe_image_mime(data: bytes) -> Optional[str]:
    if len(data) >= 3 and data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if len(data) >= 8 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(data) >= 6 and data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def classify_and_validate_file(
    filename: str,
    claimed_mime: Optional[str],
    payload_bytes: bytes,
    is_compressed: bool,
) -> Tuple[str, bool]:
    """
    Determine safe stored MIME type and whether inline image preview is allowed.
    Never trusts uploaded HTML or SVG as previewable media.
    """
    ext = get_extension(filename)
    normalized_mime = (claimed_mime or "application/octet-stream").split(";")[0].strip().lower()

    if ext in ACTIVE_DANGEROUS_EXTENSIONS or normalized_mime in ACTIVE_DANGEROUS_MIMES:
        # Allowed as downloadable attachment only, forced to safe octet-stream
        return "application/octet-stream", False

    if is_compressed:
        # Gzipped files are non-image arbitrary files; preview is disabled
        if normalized_mime in SAFE_IMAGE_PREVIEW_MIMES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Raster images should not be gzip-wrapped.",
            )
        return normalized_mime or "application/octet-stream", False

    detected_image = detect_safe_image_mime(payload_bytes)
    if ext in IMAGE_EXTENSIONS or normalized_mime in SAFE_IMAGE_PREVIEW_MIMES:
        if detected_image is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded image failed format verification.",
            )
        return detected_image, True

    return normalized_mime or "application/octet-stream", False


def validate_folder_name(raw_name: str) -> str:
    cleaned = re.sub(r"[\x00-\x1f\x7f]", "", (raw_name or "")).strip()
    cleaned = cleaned.replace("/", "").replace("\\", "")
    while ".." in cleaned:
        cleaned = cleaned.replace("..", ".")
    cleaned = cleaned.strip(". ")
    if not cleaned or len(cleaned) > 120:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Folder name must be 1-120 valid characters.",
        )
    return cleaned


def validate_drive_upload(
    filename: str,
    claimed_mime: Optional[str],
    payload_bytes: bytes,
) -> Tuple[str, str]:
    """
    Validate Drive file extension, MIME type, and basic magic bytes.
    Returns (safe_mime_type, category).
    """
    ext = get_extension(filename)
    if ext not in DRIVE_EXTENSION_CATEGORIES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type '{ext or 'unknown'}'. Upload a supported image, document, spreadsheet, presentation, video, audio, archive, or JSON/XML file.",
        )

    expected_mime, category = DRIVE_EXTENSION_CATEGORIES[ext]
    if ext in {".jpg", ".jpeg", ".png", ".gif", ".webp"}:
        detected = detect_safe_image_mime(payload_bytes)
        if detected is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded image failed magic-byte validation.",
            )
        return detected, "image"

    if ext == ".pdf" and len(payload_bytes) >= 4 and payload_bytes[:4] != b"%PDF":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded PDF failed header validation.",
        )

    normalized_claimed = (claimed_mime or "").split(";")[0].strip().lower()
    safe_mime = normalized_claimed if normalized_claimed and normalized_claimed != "application/octet-stream" else expected_mime
    if ext in {".xml"}:
        # Force safe attachment handling if served via backend
        safe_mime = "application/xml"
    return safe_mime, category

    detected_image = detect_safe_image_mime(payload_bytes)
    if ext in IMAGE_EXTENSIONS or normalized_mime in SAFE_IMAGE_PREVIEW_MIMES:
        if detected_image is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded image failed format verification.",
            )
        return detected_image, True

    return normalized_mime or "application/octet-stream", False


def validate_folder_name(raw_name: str) -> str:
    cleaned = re.sub(r"[\x00-\x1f\x7f]", "", (raw_name or "")).strip()
    cleaned = cleaned.replace("/", "").replace("\\", "")
    while ".." in cleaned:
        cleaned = cleaned.replace("..", ".")
    cleaned = cleaned.strip(". ")
    if not cleaned or len(cleaned) > 120:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Folder name must be 1-120 valid characters.",
        )
    return cleaned


def validate_drive_upload(
    filename: str,
    claimed_mime: Optional[str],
    payload_bytes: bytes,
) -> Tuple[str, str]:
    """
    Validate Drive file extension, MIME type, and basic magic bytes.
    Returns (safe_mime_type, category).
    """
    ext = get_extension(filename)
    if ext not in DRIVE_EXTENSION_CATEGORIES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type '{ext or 'unknown'}'. Upload a supported image, document, spreadsheet, presentation, video, audio, archive, or JSON/XML file.",
        )

    expected_mime, category = DRIVE_EXTENSION_CATEGORIES[ext]
    if ext in {".jpg", ".jpeg", ".png", ".gif", ".webp"}:
        detected = detect_safe_image_mime(payload_bytes)
        if detected is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded image failed magic-byte validation.",
            )
        return detected, "image"

    if ext == ".pdf" and len(payload_bytes) >= 4 and payload_bytes[:4] != b"%PDF":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded PDF failed header validation.",
        )

    normalized_claimed = (claimed_mime or "").split(";")[0].strip().lower()
    safe_mime = normalized_claimed if normalized_claimed and normalized_claimed != "application/octet-stream" else expected_mime
    if ext in {".xml"}:
        # Force safe attachment handling if served via backend
        safe_mime = "application/xml"
    return safe_mime, category


def build_content_disposition(disposition: str, filename: str) -> str:
    safe_ascii = re.sub(r"[^\x20-\x7e]", "_", filename).replace('"', "'")
    utf8_quoted = quote(filename, safe="")
    return f"{disposition}; filename=\"{safe_ascii}\"; filename*=UTF-8''{utf8_quoted}"


def hash_password(password: str) -> str:
    if len(password) < 4 or len(password) > 128:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be between 4 and 128 characters.",
        )
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode(encoded + padding)


def _sign_payload(payload: Dict[str, Any], secret: str) -> str:
    encoded = _b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    sig = hmac.new(secret.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).digest()
    return f"{encoded}.{_b64url_encode(sig)}"


def _verify_payload(token: str, secret: str) -> Optional[Dict[str, Any]]:
    try:
        encoded, sig_b64 = token.split(".", 1)
    except ValueError:
        return None
    expected_sig = hmac.new(secret.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).digest()
    try:
        provided_sig = _b64url_decode(sig_b64)
    except Exception:
        return None
    if not hmac.compare_digest(expected_sig, provided_sig):
        return None
    try:
        payload = json.loads(_b64url_decode(encoded).decode("utf-8"))
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or exp <= time.time():
        return None
    return payload


def create_pad_token(pad_id: str, pw_version: int, expires_at_ts: float, secret: str) -> str:
    exp = min(int(expires_at_ts), int(time.time()) + 24 * 3600)
    return _sign_payload(
        {"typ": "pad", "pad_id": pad_id, "pw_version": pw_version, "exp": exp},
        secret,
    )


def verify_pad_token(token: Optional[str], pad_id: str, pw_version: int, secret: str) -> bool:
    if not token:
        return False
    payload = _verify_payload(token, secret)
    if not payload or payload.get("typ") != "pad":
        return False
    return (
        payload.get("pad_id") == pad_id
        and payload.get("pw_version") == pw_version
    )


def create_download_token(
    file_id: str,
    pad_id: str,
    disposition: str,
    ttl_seconds: int,
    expires_at_ts: float,
    secret: str,
) -> Tuple[str, int]:
    now_ts = int(time.time())
    exp = min(int(expires_at_ts), now_ts + ttl_seconds)
    if exp <= now_ts:
        exp = now_ts + 1
    token = _sign_payload(
        {
            "typ": "dl",
            "file_id": file_id,
            "pad_id": pad_id,
            "disp": disposition,
            "exp": exp,
        },
        secret,
    )
    return token, exp


def verify_download_token(token: str, file_id: str, secret: str) -> Optional[Dict[str, Any]]:
    payload = _verify_payload(token, secret)
    if not payload or payload.get("typ") != "dl":
        return None
    if payload.get("file_id") != file_id:
        return None
    if payload.get("disp") not in ("attachment", "inline"):
        return None
    return payload


def verify_cleanup_secret(provided: Optional[str], expected: str) -> bool:
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))
