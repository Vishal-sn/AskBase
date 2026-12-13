import base64
import hashlib
import os
from pathlib import Path
from urllib.parse import urljoin, urlparse
import httpx
from cryptography.fernet import Fernet, InvalidToken

from src.config import load_env
from src.document_loader import IMAGE_EXTENSIONS, SUPPORTED_EXTENSIONS
from src.ingest import ingest_file_bytes
from src.supabase_client import (
    delete_document_by_external_id,
    get_synced_spacie_ids,
    update_spacie_last_synced,
)

REQUEST_TIMEOUT = 30.0
MIME_TO_EXTENSION = {
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "text/plain": ".txt",
    "text/markdown": ".md",
    "text/csv": ".csv",
    "application/json": ".json",
    "text/html": ".html",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
}
ALL_KNOWN_EXTENSIONS = set(SUPPORTED_EXTENSIONS) | set(IMAGE_EXTENSIONS)


def _normalize_mime(raw_mime):
    return (raw_mime or "").split(";")[0].strip().lower()


def _resolve_spacie_filename(item, content_type=None):
    item_id = item.get("id") or "file"
    raw_title = Path(str(item.get("title") or item_id)).name
    mime = _normalize_mime(item.get("mime_type") or content_type)
    ext = Path(raw_title).suffix.lower()
    if ext not in ALL_KNOWN_EXTENSIONS:
        inferred = MIME_TO_EXTENSION.get(mime, ".pdf")
        raw_title = f"{raw_title}{inferred}"
    return raw_title, mime


def _is_image_item(filename, mime):
    if mime.startswith("image/"):
        return True
    return Path(filename).suffix.lower() in IMAGE_EXTENSIONS


def _get_fernet():
    """Derive a symmetric Fernet cipher key from server configuration."""
    load_env()
    secret = (
        os.getenv("SPACIE_TOKEN_SECRET")
        or os.getenv("SPACIE_ENCRYPTION_KEY")
        or os.getenv("SUPABASE_KEY")
    )
    if not secret:
        raise ValueError("Missing SPACIE_TOKEN_SECRET for token encryption.")
    digest = hashlib.sha256(secret.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_token(raw_token):
    """Encrypt a Spacie Personal Access Token for database storage."""
    token = (raw_token or "").strip()
    if not token:
        raise ValueError("Spacie Personal Access Token is required.")
    return _get_fernet().encrypt(token.encode("utf-8")).decode("utf-8")


def decrypt_token(token_encrypted):
    """Decrypt a stored Spacie Personal Access Token."""
    if not token_encrypted:
        raise ValueError("Missing encrypted Spacie token.")
    try:
        return _get_fernet().decrypt(token_encrypted.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Failed to decrypt stored Spacie token. Reconnect Spacie.") from exc


def resolve_spacie_base_url(raw_url=None):
    """Validate and normalize the Spacie Connector origin URL (stripping path/hash)."""
    load_env()
    candidate = (raw_url or os.getenv("SPACIE_BASE_URL") or "").strip()
    if not candidate:
        raise ValueError("Spacie URL is required (or set SPACIE_BASE_URL on the server).")
    parsed = urlparse(candidate)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Spacie URL must start with http:// or https://.")
    return f"{parsed.scheme}://{parsed.netloc}"


def fetch_spacie_pdfs(base_url, pat_token, http_client=None, include_images=True):
    """Validate a Spacie PAT token and fetch the user's Spacie file metadata list."""
    clean_url = resolve_spacie_base_url(base_url)
    token = (pat_token or "").strip()
    if not token.startswith("spacie_pat_"):
        raise ValueError("Token must be a Spacie Personal Access Token starting with 'spacie_pat_'.")

    headers = {"Authorization": f"Bearer {token}"}
    suffix = "?include_images=1" if include_images else ""
    list_url = f"{clean_url}/api/spacie/pdfs{suffix}"

    def _do_get(client):
        return client.get(list_url, headers=headers, timeout=REQUEST_TIMEOUT)

    if http_client is not None:
        resp = _do_get(http_client)
    else:
        with httpx.Client() as client:
            resp = _do_get(client)

    if resp.status_code in {401, 403}:
        raise ValueError("Invalid or revoked Spacie Personal Access Token.")
    if resp.status_code != 200:
        detail = ""
        try:
            err_json = resp.json()
            if isinstance(err_json, dict) and err_json.get("error"):
                detail = f" ({err_json['error']})"
        except Exception:
            text_preview = (resp.text or "").strip().splitlines()[0][:120] if resp.text else ""
            if text_preview:
                detail = f" ({text_preview})"
        raise RuntimeError(f"Spacie API returned HTTP {resp.status_code}{detail}.")

    try:
        payload = resp.json()
    except Exception as exc:
        raise ValueError(
            "Spacie endpoint returned non-JSON (check your Spacie URL and ensure /api/spacie/pdfs is deployed)."
        ) from exc
    return {
        "user": payload.get("user") or {},
        "pdfs": payload.get("pdfs") or [],
    }


def download_spacie_file(base_url, pat_token, file_id, http_client=None):
    """Fetch a single decrypted file's bytes and MIME type from Spacie."""
    clean_id = (file_id or "").strip()
    if not clean_id or "/" in clean_id or "\\" in clean_id or ".." in clean_id:
        raise ValueError("Invalid Spacie file ID.")
    clean_url = resolve_spacie_base_url(base_url)
    token = (pat_token or "").strip()
    headers = {"Authorization": f"Bearer {token}"}
    file_url = f"{clean_url}/api/spacie/pdfs/{clean_id}/file"

    def _do_get(client):
        return client.get(file_url, headers=headers, timeout=REQUEST_TIMEOUT)

    if http_client is not None:
        resp = _do_get(http_client)
    else:
        with httpx.Client() as client:
            resp = _do_get(client)

    if resp.status_code in {401, 403}:
        raise ValueError("Invalid or revoked Spacie Personal Access Token.")
    if resp.status_code != 200 or not resp.content:
        raise RuntimeError(f"Spacie file download failed (HTTP {resp.status_code}).")

    media_type = _normalize_mime(resp.headers.get("content-type")) or "application/octet-stream"
    return resp.content, media_type


def sync_spacie_pdfs_for_user(
    user_id,
    db_client,
    base_url,
    pat_token,
    http_client=None,
):
    """Fetch decrypted PDFs/docs from Spacie and return any images needing browser OCR."""
    clean_url = resolve_spacie_base_url(base_url)
    headers = {"Authorization": f"Bearer {pat_token.strip()}"}

    def _sync(client):
        listing = fetch_spacie_pdfs(clean_url, pat_token, http_client=client, include_images=True)
        pdfs = listing["pdfs"]

        existing_ids = get_synced_spacie_ids(user_id, client=db_client)
        remote_ids = {p["id"] for p in pdfs if p.get("id")}

        removed_count = 0
        for old_id in existing_ids:
            if old_id not in remote_ids:
                removed_count += delete_document_by_external_id(
                    user_id,
                    "spacie",
                    old_id,
                    client=db_client,
                )

        imported_count = 0
        pending_images = []
        for item in pdfs:
            item_id = item.get("id")
            if not item_id or item_id in existing_ids:
                continue

            prelim_title, prelim_mime = _resolve_spacie_filename(item)
            if _is_image_item(prelim_title, prelim_mime):
                pending_images.append(
                    {
                        "id": item_id,
                        "title": prelim_title,
                        "mime_type": prelim_mime or "image/png",
                        "tab_name": item.get("tab_name"),
                    }
                )
                continue

            download_path = item.get("download_path") or f"/api/spacie/pdfs/{item_id}/file"
            file_url = urljoin(f"{clean_url}/", download_path.lstrip("/"))
            file_resp = client.get(file_url, headers=headers, timeout=REQUEST_TIMEOUT)
            if file_resp.status_code != 200 or not file_resp.content:
                continue

            resp_headers = getattr(file_resp, "headers", None)
            content_type = resp_headers.get("content-type") if hasattr(resp_headers, "get") else None
            title, mime = _resolve_spacie_filename(item, content_type=content_type)
            if _is_image_item(title, mime):
                pending_images.append(
                    {
                        "id": item_id,
                        "title": title,
                        "mime_type": mime or "image/png",
                        "tab_name": item.get("tab_name"),
                    }
                )
                continue

            if Path(title).suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue

            summary = ingest_file_bytes(
                title,
                file_resp.content,
                user_id=user_id,
                db_client=db_client,
                source="spacie",
                external_id=item_id,
                source_tab_name=item.get("tab_name"),
            )
            if summary["chunks"] > 0:
                imported_count += 1
            elif Path(title).suffix.lower() == ".pdf" or mime == "application/pdf":
                pending_images.append(
                    {
                        "id": item_id,
                        "title": title,
                        "mime_type": "application/pdf",
                        "tab_name": item.get("tab_name"),
                        "is_pdf": True,
                    }
                )

        last_synced_at = update_spacie_last_synced(user_id, client=db_client)
        return {
            "totalRemote": len(pdfs),
            "importedCount": imported_count,
            "removedCount": removed_count,
            "pendingImages": pending_images,
            "lastSyncedAt": last_synced_at,
            "spacieEmail": listing["user"].get("email"),
        }

    if http_client is not None:
        return _sync(http_client)
    with httpx.Client() as client:
        return _sync(client)
