import gzip
import hashlib
import io
from typing import Optional

from fastapi import HTTPException, status


def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_gunzip(compressed_data: bytes, max_output_bytes: int) -> bytes:
    """
    Decompress gzip bytes with a strict upper bound to guard against gzip bombs.
    """
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(compressed_data), mode="rb") as gz:
            chunks = []
            total = 0
            while True:
                chunk = gz.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_output_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        detail="Decompressed file exceeds the 10 MB per-file limit.",
                    )
                chunks.append(chunk)
            return b"".join(chunks)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid gzip payload.",
        ) from exc


def validate_uploaded_payload(
    raw_bytes: bytes,
    is_compressed: bool,
    claimed_original_size: Optional[int],
    max_file_size_bytes: int,
) -> tuple[bytes, int, str]:
    """
    Validate stored payload size, bounded decompression if gzipped, and SHA-256 of original bytes.
    Returns (stored_bytes, original_size, original_sha256).
    """
    stored_size = len(raw_bytes)
    if stored_size > max_file_size_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="File exceeds the 10 MB per-file limit.",
        )

    if is_compressed:
        original_bytes = safe_gunzip(raw_bytes, max_output_bytes=max_file_size_bytes)
        original_size = len(original_bytes)
        if claimed_original_size is not None and claimed_original_size != original_size:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Original size metadata does not match decompressed payload.",
            )
        return raw_bytes, original_size, compute_sha256(original_bytes)

    if claimed_original_size is not None and claimed_original_size != stored_size:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Original size metadata does not match uploaded payload.",
        )
    return raw_bytes, stored_size, compute_sha256(raw_bytes)
