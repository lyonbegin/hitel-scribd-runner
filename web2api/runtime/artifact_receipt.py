"""Validate explicitly selected, user-authorized artifact receipts and bytes.

This module has no network access. A receipt is not proof of download.
The caller must associate the receipt and downloaded bytes with the same
authorized request. Never log the receipt URL or persist its query string.
"""
import hashlib
import io
import posixpath
import re
import zipfile
from urllib.parse import urlsplit

MAX_BYTES = 100 * 1024 * 1024
FORMATS = {
    ".xlsx": ("file", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ".png": ("image", "image/png"),
    ".jpg": ("image", "image/jpeg"),
    ".jpeg": ("image", "image/jpeg"),
    ".webp": ("image", "image/webp"),
    ".pdf": ("file", "application/pdf"),
    ".docx": ("file", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ".pptx": ("file", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
}
class ArtifactError(ValueError):
    pass

def describe_receipt(receipt):
    """Accept only an explicitly associated receipt, not arbitrary nested objects."""
    if not isinstance(receipt, dict) or receipt.get("status") != "success":
        raise ArtifactError("ARTIFACT_NOT_READY")
    name = receipt.get("file_name")
    size = receipt.get("file_size_bytes")
    url = receipt.get("download_url")
    if not isinstance(name, str) or not isinstance(url, str):
        raise ArtifactError("ARTIFACT_RECEIPT_INCOMPLETE")
    name = posixpath.basename(name.replace(chr(92), "/"))
    if not name or name in (".", "..") or any(ord(c)<32 for c in name):
        raise ArtifactError("ARTIFACT_FILENAME_INVALID")
    ext = posixpath.splitext(name)[1].lower()
    if ext not in FORMATS:
        raise ArtifactError("ARTIFACT_FORMAT_UNKNOWN")
    u = urlsplit(url)
    if u.scheme != "https" or not u.hostname or u.username or u.password:
        raise ArtifactError("ARTIFACT_URL_INVALID")
    if type(size) is not int or not 0 < size <= MAX_BYTES:
        raise ArtifactError("ARTIFACT_SIZE_INVALID")
    kind, mime = FORMATS[ext]
    provided = receipt.get("mime_type")
    if provided not in (None, "", "application/octet-stream", mime):
        raise ArtifactError("ARTIFACT_MIME_MISMATCH")
    return {"name":name,"kind":kind,"mime_type":mime,"expected_bytes":size,
            "state":"receipt_observed","bytes_verified":False}

def verify_bytes(receipt, data):
    result = describe_receipt(receipt)
    if not isinstance(data, bytes) or len(data) != result["expected_bytes"]:
        raise ArtifactError("ARTIFACT_LENGTH_MISMATCH")
    ext = posixpath.splitext(result["name"])[1].lower()
    if ext in (".xlsx", ".docx", ".pptx"):
        entry = {".xlsx":"xl/workbook.xml",".docx":"word/document.xml",".pptx":"ppt/presentation.xml"}[ext]
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if sum(i.file_size for i in z.infolist()) > MAX_BYTES * 4:
                    raise ArtifactError("ARTIFACT_ARCHIVE_LIMIT")
                if not {"[Content_Types].xml",entry} <= set(z.namelist()) or z.testzip() is not None:
                    raise ArtifactError("ARTIFACT_BAD_OFFICE_FILE")
        except zipfile.BadZipFile:
            raise ArtifactError("ARTIFACT_BAD_OFFICE_FILE") from None
    elif ext == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise ArtifactError("ARTIFACT_BAD_PDF")
    elif ext == ".png":
        if not data.startswith(bytes.fromhex("89504e470d0a1a0a")) or data[-12:] != bytes.fromhex("0000000049454e44ae426082"):
            raise ArtifactError("ARTIFACT_BAD_PNG")
    elif ext in (".jpg",".jpeg"):
        if not data.startswith(bytes.fromhex("ffd8ff")) or not data.endswith(bytes.fromhex("ffd9")):
            raise ArtifactError("ARTIFACT_BAD_JPEG")
    elif ext == ".webp":
        if data[:4] != b"RIFF" or data[8:12] != b"WEBP" or int.from_bytes(data[4:8],"little")+8 != len(data):
            raise ArtifactError("ARTIFACT_BAD_WEBP")
    result.update(state="bytes_verified",bytes_verified=True,sha256=hashlib.sha256(data).hexdigest())
    return result
