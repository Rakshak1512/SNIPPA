import gzip
import hashlib
import io

from app.config import Settings


def test_gzip_upload_and_exact_original_download(client):
    client.get("/api/pads/files-pad")

    original_text = ("SNIPPA lossless compression test line.\n" * 200).encode("utf-8")
    compressed_buf = io.BytesIO()
    with gzip.GzipFile(fileobj=compressed_buf, mode="wb") as gz:
        gz.write(original_text)
    compressed_bytes = compressed_buf.getvalue()
    assert len(compressed_bytes) < len(original_text)

    upload_res = client.post(
        "/api/pads/files-pad/files",
        files={"file": ("../../weird\\notes.txt", compressed_bytes, "application/gzip")},
        data={
            "is_compressed": "true",
            "original_filename": "../../weird\\notes.txt",
            "original_mime": "text/plain",
            "original_size": str(len(original_text)),
        },
    )
    assert upload_res.status_code == 201
    item = upload_res.json()
    assert item["original_filename"] == "notes.txt"
    assert item["is_compressed"] is True
    assert item["is_image"] is False
    assert item["preview_url"] is None
    assert item["original_size"] == len(original_text)
    assert item["stored_size"] == len(compressed_bytes)
    assert item["sha256"] == hashlib.sha256(original_text).hexdigest()

    # Download via short-lived signed URL returns exact original uncompressed bytes and filename
    dl_res = client.get(item["download_url"])
    assert dl_res.status_code == 200
    assert dl_res.content == original_text
    assert 'filename="notes.txt"' in dl_res.headers["content-disposition"]
    assert dl_res.headers["x-content-type-options"] == "nosniff"


def test_uploaded_html_and_svg_are_never_rendered_inline(client):
    client.get("/api/pads/xss-pad")

    svg_payload = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    res_svg = client.post(
        "/api/pads/xss-pad/files",
        files={"file": ("vector.svg", svg_payload, "image/svg+xml")},
        data={"original_filename": "vector.svg", "original_mime": "image/svg+xml"},
    )
    assert res_svg.status_code == 201
    svg_item = res_svg.json()
    assert svg_item["is_image"] is False
    assert svg_item["preview_url"] is None
    assert svg_item["mime_type"] == "application/octet-stream"

    dl_svg = client.get(svg_item["download_url"])
    assert dl_svg.status_code == 200
    assert dl_svg.headers["content-type"].startswith("application/octet-stream")
    assert dl_svg.headers["content-disposition"].startswith("attachment;")
    assert "sandbox" in dl_svg.headers["content-security-policy"]


def test_image_magic_byte_validation_and_preview_url(client):
    client.get("/api/pads/img-pad")

    # Fake PNG with HTML payload must be rejected
    fake_png = client.post(
        "/api/pads/img-pad/files",
        files={"file": ("evil.png", b"<script>alert(1)</script>", "image/png")},
        data={"original_filename": "evil.png", "original_mime": "image/png"},
    )
    assert fake_png.status_code == 400

    # Valid WebP header succeeds and provides preview URL
    webp_bytes = b"RIFF\x1a\x00\x00\x00WEBP" + b"\x00" * 18
    good_webp = client.post(
        "/api/pads/img-pad/files",
        files={"file": ("photo.webp", webp_bytes, "image/webp")},
        data={"original_filename": "photo.webp", "original_mime": "image/webp"},
    )
    assert good_webp.status_code == 201
    item = good_webp.json()
    assert item["is_image"] is True
    assert item["preview_url"] is not None


def test_file_and_pad_size_limits_and_pagination(client, test_settings: Settings, monkeypatch):
    # Temporarily lower pad limit for fast limit testing
    test_settings.max_file_size_bytes = 1024
    test_settings.max_pad_size_bytes = 2500

    client.get("/api/pads/limit-pad")

    # File > 1024 bytes fails
    too_big = client.post(
        "/api/pads/limit-pad/files",
        files={"file": ("big.bin", b"A" * 1025, "application/octet-stream")},
    )
    assert too_big.status_code == 413

    # Upload 2 x 1000 byte files (2000 bytes total <= 2500)
    for idx in range(2):
        ok = client.post(
            "/api/pads/limit-pad/files",
            files={"file": (f"part{idx}.bin", b"B" * 1000, "application/octet-stream")},
        )
        assert ok.status_code == 201

    # Third 1000 byte file exceeds 2500 pad limit
    pad_full = client.post(
        "/api/pads/limit-pad/files",
        files={"file": ("part3.bin", b"C" * 1000, "application/octet-stream")},
    )
    assert pad_full.status_code == 413

    # Pagination works
    page1 = client.get("/api/pads/limit-pad/files?limit=1&offset=0").json()
    assert page1["total"] == 2
    assert len(page1["items"]) == 1
    assert page1["has_more"] is True

    page2 = client.get("/api/pads/limit-pad/files?limit=1&offset=1").json()
    assert len(page2["items"]) == 1
    assert page2["has_more"] is False

    # Delete file frees quota
    file_id = page1["items"][0]["id"]
    del_res = client.delete(f"/api/pads/limit-pad/files/{file_id}")
    assert del_res.status_code == 204


def test_supports_empty_and_arbitrary_files_with_source_size(client):
    client.get("/api/pads/any-files")

    empty_res = client.post(
        "/api/pads/any-files/files",
        files={"file": (".gitkeep", b"", "application/octet-stream")},
    )
    assert empty_res.status_code == 201
    assert empty_res.json()["original_size"] == 0

    webp_bytes = b"RIFF\x1a\x00\x00\x00WEBP" + b"\x00" * 18
    img_res = client.post(
        "/api/pads/any-files/files",
        files={"file": ("photo.webp", webp_bytes, "image/webp")},
        data={
            "is_compressed": "false",
            "original_filename": "photo.webp",
            "original_mime": "image/webp",
            "original_size": str(len(webp_bytes)),
            "source_size": "5000",
        },
    )
    assert img_res.status_code == 201
    assert img_res.json()["original_size"] == 5000
    assert img_res.json()["stored_size"] == len(webp_bytes)


def test_direct_signed_upload_and_confirm_flow(client, fake_storage):
    client.get("/api/pads/direct-up")

    raw_text = (b"Direct signed upload compression test line. " * 25)
    gz_bytes = gzip.compress(raw_text)

    init_res = client.post(
        "/api/pads/direct-up/files/upload-url",
        json={
            "filename": "notes.txt",
            "mime_type": "text/plain",
            "is_compressed": True,
            "stored_size": len(gz_bytes),
            "original_size": len(raw_text),
            "source_size": len(raw_text),
        },
    )
    assert init_res.status_code == 200
    init_data = init_res.json()
    assert init_data["upload_url"].startswith("https://storage.example.test/upload/")
    assert init_data["confirm_token"]

    storage_path = init_data["upload_url"].split("/upload/", 1)[1]
    fake_storage.upload_bytes(storage_path, gz_bytes, content_type=init_data["content_type"])

    confirm_res = client.post(
        "/api/pads/direct-up/files/confirm",
        json={"confirm_token": init_data["confirm_token"]},
    )
    assert confirm_res.status_code == 201
    confirmed = confirm_res.json()
    assert confirmed["original_filename"] == "notes.txt"
    assert confirmed["original_size"] == len(raw_text)
    assert confirmed["stored_size"] == len(gz_bytes)

    dl_res = client.get(confirmed["download_url"])
    assert dl_res.status_code == 200
    assert dl_res.content == raw_text


def test_large_zip_direct_signed_upload_fast_confirm(client, fake_storage):
    import zipfile

    client.get("/api/pads/zip-large")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("payload.bin", b"Z" * 1_200_000)
    zip_bytes = buf.getvalue()
    zip_sha = hashlib.sha256(zip_bytes).hexdigest()

    init_res = client.post(
        "/api/pads/zip-large/files/upload-url",
        json={
            "filename": "archive.zip",
            "mime_type": "application/x-zip-compressed",
            "is_compressed": False,
            "stored_size": len(zip_bytes),
            "original_size": len(zip_bytes),
            "source_size": len(zip_bytes),
        },
    )
    assert init_res.status_code == 200
    init_data = init_res.json()
    assert init_data["content_type"] == "application/octet-stream"

    storage_path = init_data["upload_url"].split("/upload/", 1)[1]
    fake_storage.upload_bytes(storage_path, zip_bytes, content_type=init_data["content_type"])

    confirm_res = client.post(
        "/api/pads/zip-large/files/confirm",
        json={"confirm_token": init_data["confirm_token"], "sha256": zip_sha},
    )
    assert confirm_res.status_code == 201
    confirmed = confirm_res.json()
    assert confirmed["original_filename"] == "archive.zip"
    assert confirmed["stored_size"] == len(zip_bytes)
    assert confirmed["sha256"] == zip_sha
