import os
from pathlib import Path
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from src.document_loader import IMAGE_EXTENSIONS, SUPPORTED_EXTENSIONS
from src.ingest import ingest_file_bytes, ingest_text_bytes
from src.llm import extract_gemini_status_code
from src.qa import answer_question, looks_like_file_request, match_knowledge_base_files
from src.spacie_connector import (
    decrypt_token,
    download_spacie_file,
    encrypt_token,
    fetch_spacie_pdfs,
    resolve_spacie_base_url,
    sync_spacie_pdfs_for_user,
)
from src.supabase_client import (
    append_chat_exchange,
    create_chat,
    delete_chat,
    delete_document,
    delete_spacie_connection,
    document_exists,
    get_chat_with_messages,
    get_document_text,
    get_public_supabase_config,
    get_scoped_client,
    get_spacie_connection,
    get_user_from_token,
    list_chats,
    list_documents,
    rename_chat,
    upsert_spacie_connection,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIST_DIR = ROOT_DIR / "frontend" / "dist"


def validate_uploaded_file(filename, data, is_ocr=False):
    """Validate uploaded document bytes and return a sanitized basename."""
    safe_name = Path(filename or "").name
    ext = Path(safe_name).suffix.lower()
    allowed = SUPPORTED_EXTENSIONS + IMAGE_EXTENSIONS if is_ocr else SUPPORTED_EXTENSIONS
    if not safe_name or ext not in allowed:
        supported = ", ".join(allowed)
        raise ValueError(f"Unsupported file type. Supported formats: {supported}.")
    if not data:
        raise ValueError("Uploaded file is empty.")
    return safe_name


validate_uploaded_pdf = validate_uploaded_file


def _extract_bearer_token(request):
    auth_header = request.headers.get("authorization") or ""
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return ""


async def _require_user(request):
    token = _extract_bearer_token(request)
    if not token:
        return None, None, JSONResponse({"error": "Authentication required."}, status_code=401)
    try:
        user = await run_in_threadpool(get_user_from_token, token)
    except Exception:
        return None, None, JSONResponse({"error": "Invalid or expired session."}, status_code=401)
    db_client = get_scoped_client(token)
    return user, db_client, None


async def health(_request):
    return JSONResponse({"status": "ok"})


async def auth_config(_request):
    try:
        config = get_public_supabase_config()
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)
    return JSONResponse(config, status_code=200)


async def get_documents(request):
    user, db_client, err = await _require_user(request)
    if err:
        return err
    try:
        docs = await run_in_threadpool(list_documents, user["id"], db_client)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to load documents: {exc}"}, status_code=500)
    return JSONResponse({"documents": docs}, status_code=200)


async def remove_document(request):
    user, db_client, err = await _require_user(request)
    if err:
        return err
    document_name = request.path_params.get("document_name", "").strip()
    if not document_name:
        return JSONResponse({"error": "Document name is required."}, status_code=400)
    try:
        deleted = await run_in_threadpool(delete_document, document_name, user["id"], db_client)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to delete document: {exc}"}, status_code=500)
    return JSONResponse({"document_name": document_name, "deleted_chunks": deleted}, status_code=200)


async def download_document(request):
    user, db_client, err = await _require_user(request)
    if err:
        return err
    document_name = Path(request.path_params.get("document_name", "").strip()).name
    if not document_name:
        return JSONResponse({"error": "Document name is required."}, status_code=400)

    inline = (request.query_params.get("inline") or "").strip() == "1"
    disposition = "inline" if inline else "attachment"

    try:
        docs = await run_in_threadpool(list_documents, user["id"], db_client)
        doc = next((d for d in docs if d.get("document_name") == document_name), None)
        if not doc:
            return JSONResponse({"error": f"Document '{document_name}' not found."}, status_code=404)

        if doc.get("source") == "spacie" and doc.get("external_id"):
            conn = await run_in_threadpool(get_spacie_connection, user["id"], db_client)
            if conn:
                try:
                    token = decrypt_token(conn.get("token_encrypted"))
                    content, media_type = await run_in_threadpool(
                        download_spacie_file,
                        conn.get("spacie_base_url"),
                        token,
                        doc["external_id"],
                    )
                    safe_header_name = document_name.replace('"', "")
                    return Response(
                        content=content,
                        media_type=media_type,
                        headers={
                            "Content-Disposition": f'{disposition}; filename="{safe_header_name}"'
                        },
                    )
                except Exception:
                    pass

        text = await run_in_threadpool(get_document_text, document_name, user["id"], db_client)
        if text is None:
            return JSONResponse({"error": f"No stored content found for '{document_name}'."}, status_code=404)
        txt_name = f"{Path(document_name).stem}_extracted.txt".replace('"', "")
        return Response(
            content=text.encode("utf-8"),
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": f'{disposition}; filename="{txt_name}"'},
        )
    except Exception as exc:
        return JSONResponse({"error": f"Failed to download document: {exc}"}, status_code=500)


async def upload_pdf(request):
    user, db_client, err = await _require_user(request)
    if err:
        return err

    form = await request.form()
    uploaded = form.get("file")
    if uploaded is None or not hasattr(uploaded, "read"):
        return JSONResponse({"error": "Missing 'file' field in form data."}, status_code=400)

    try:
        data = await uploaded.read()
    finally:
        await uploaded.close()
    is_ocr = isinstance(form.get("ocr_text"), str) and form.get("ocr_text").strip() == "1"
    try:
        safe_name = validate_uploaded_file(uploaded.filename, data, is_ocr=is_ocr)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)

    on_duplicate = (
        request.query_params.get("on_duplicate")
        or (form.get("on_duplicate") if isinstance(form.get("on_duplicate"), str) else "")
        or "error"
    ).strip().lower()

    try:
        exists = await run_in_threadpool(document_exists, safe_name, user["id"], db_client)
        if exists:
            if on_duplicate == "skip":
                return JSONResponse(
                    {"document_name": safe_name, "skipped": True, "pages": 0, "chunks": 0},
                    status_code=200,
                )
            if on_duplicate != "replace":
                return JSONResponse(
                    {
                        "error": f"'{safe_name}' is already uploaded.",
                        "code": "DUPLICATE_DOCUMENT",
                        "document_name": safe_name,
                    },
                    status_code=409,
                )

        source = (form.get("source") if isinstance(form.get("source"), str) else "").strip().lower()
        external_id = (
            form.get("external_id") if isinstance(form.get("external_id"), str) else ""
        ).strip() or None
        source_tab_name = (
            form.get("source_tab_name") if isinstance(form.get("source_tab_name"), str) else ""
        ).strip() or None

        if is_ocr and source == "spacie" and external_id:
            summary = await run_in_threadpool(
                ingest_text_bytes,
                safe_name,
                data,
                user["id"],
                db_client,
                on_duplicate == "replace",
                "spacie",
                external_id,
                source_tab_name,
            )
        else:
            ingest_fn = ingest_text_bytes if is_ocr else ingest_file_bytes
            summary = await run_in_threadpool(
                ingest_fn,
                safe_name,
                data,
                user["id"],
                db_client,
                on_duplicate == "replace",
            )
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to ingest document: {exc}"}, status_code=500)

    if summary["chunks"] == 0:
        return JSONResponse(
            {"error": f"No extractable text found in {summary['document_name']}."},
            status_code=422,
        )

    return JSONResponse(summary, status_code=200)


async def get_chats(request):
    user, db_client, err = await _require_user(request)
    if err:
        return err
    try:
        chats = await run_in_threadpool(list_chats, user["id"], db_client)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to load chats: {exc}"}, status_code=500)
    return JSONResponse({"chats": chats}, status_code=200)


async def new_chat(request):
    user, db_client, err = await _require_user(request)
    if err:
        return err
    title = "New chat"
    try:
        payload = await request.json()
        if isinstance(payload, dict) and payload.get("title"):
            title = str(payload["title"]).strip() or "New chat"
    except Exception:
        pass
    try:
        chat = await run_in_threadpool(create_chat, user["id"], title, db_client)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to create chat: {exc}"}, status_code=500)
    return JSONResponse({"chat": chat}, status_code=201)


async def get_chat_detail(request):
    user, db_client, err = await _require_user(request)
    if err:
        return err
    chat_id = request.path_params.get("chat_id", "").strip()
    if not chat_id:
        return JSONResponse({"error": "Chat ID is required."}, status_code=400)
    try:
        detail = await run_in_threadpool(get_chat_with_messages, chat_id, user["id"], db_client)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to load chat: {exc}"}, status_code=500)
    if detail is None:
        return JSONResponse({"error": "Chat not found."}, status_code=404)
    return JSONResponse(detail, status_code=200)


async def update_chat_title(request):
    user, db_client, err = await _require_user(request)
    if err:
        return err
    chat_id = request.path_params.get("chat_id", "").strip()
    if not chat_id:
        return JSONResponse({"error": "Chat ID is required."}, status_code=400)
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body."}, status_code=400)
    title = (payload.get("title") or "").strip() if isinstance(payload, dict) else ""
    if not title:
        return JSONResponse({"error": "Chat title must not be empty."}, status_code=400)
    try:
        updated = await run_in_threadpool(rename_chat, chat_id, user["id"], title, db_client)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to rename chat: {exc}"}, status_code=500)
    if updated is None:
        return JSONResponse({"error": "Chat not found."}, status_code=404)
    return JSONResponse({"chat": updated}, status_code=200)


async def remove_chat(request):
    user, db_client, err = await _require_user(request)
    if err:
        return err
    chat_id = request.path_params.get("chat_id", "").strip()
    if not chat_id:
        return JSONResponse({"error": "Chat ID is required."}, status_code=400)
    try:
        deleted = await run_in_threadpool(delete_chat, chat_id, user["id"], db_client)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to delete chat: {exc}"}, status_code=500)
    if not deleted:
        return JSONResponse({"error": "Chat not found."}, status_code=404)
    return JSONResponse({"deleted": True, "chat_id": chat_id}, status_code=200)


async def ask_question(request):
    user, db_client, err = await _require_user(request)
    if err:
        return err

    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body."}, status_code=400)

    if not isinstance(payload, dict):
        return JSONResponse({"error": "Invalid JSON body."}, status_code=400)

    question = (payload.get("question") or "").strip()
    if not question:
        return JSONResponse({"error": "Question must not be empty."}, status_code=400)

    raw_top_k = payload.get("top_k", 5)
    try:
        top_k = int(raw_top_k)
    except (TypeError, ValueError):
        return JSONResponse({"error": "top_k must be an integer."}, status_code=400)
    top_k = max(1, min(top_k, 20))

    chat_id = (payload.get("chat_id") or "").strip() or None
    chat_title = None

    try:
        if chat_id is not None:
            existing = await run_in_threadpool(get_chat_with_messages, chat_id, user["id"], db_client)
            if existing is None:
                return JSONResponse({"error": "Chat not found."}, status_code=404)
            chat_title = existing["chat"]["title"]

        result = None
        if looks_like_file_request(question):
            docs = await run_in_threadpool(list_documents, user["id"], db_client)
            is_file_req, matched_docs = match_knowledge_base_files(question, docs)
            if is_file_req:
                file_entries = [
                    {
                        "kind": "file",
                        "document_name": doc["document_name"],
                        "pages": doc.get("pages") or 0,
                        "chunks": doc.get("chunks") or 0,
                        "source": doc.get("source") or "upload",
                        "source_tab_name": doc.get("source_tab_name"),
                        "external_id": doc.get("external_id"),
                    }
                    for doc in matched_docs
                ]
                if not file_entries:
                    reply = (
                        "I couldn't find matching files in your Knowledge Base yet. "
                        "Upload a file or sync with Spacie to add documents."
                    )
                elif len(file_entries) == 1:
                    reply = f"Here is **{file_entries[0]['document_name']}** from your Knowledge Base:"
                else:
                    reply = f"Here are the **{len(file_entries)}** matching files from your Knowledge Base:"
                result = {
                    "question": question,
                    "answer": reply,
                    "sources": file_entries,
                    "files": file_entries,
                }

        if result is None:
            result = await run_in_threadpool(
                answer_question,
                question,
                match_count=top_k,
                db_client=db_client,
            )

        if chat_id is None:
            short_title = question[:48] + ("..." if len(question) > 48 else "")
            created = await run_in_threadpool(create_chat, user["id"], short_title, db_client)
            chat_id = created["id"]
            chat_title = created["title"]

        await run_in_threadpool(
            append_chat_exchange,
            chat_id,
            user["id"],
            question,
            result["answer"],
            result.get("sources", []),
            db_client,
        )
    except Exception as exc:
        code = extract_gemini_status_code(exc)
        if code == 429:
            return JSONResponse(
                {"error": "Gemini free-tier rate limit reached. Please wait a moment and try again."},
                status_code=429,
            )
        if code == 503:
            return JSONResponse(
                {"error": "Gemini is temporarily overloaded across fallback models. Please try again in a few seconds."},
                status_code=503,
            )
        return JSONResponse({"error": f"Failed to generate answer: {exc}"}, status_code=500)

    return JSONResponse(
        {
            "chat_id": chat_id,
            "title": chat_title,
            **result,
        },
        status_code=200,
    )


async def get_spacie_status(request):
    user, db_client, err = await _require_user(request)
    if err:
        return err
    default_url = (os.getenv("SPACIE_BASE_URL") or "").strip().rstrip("/")
    try:
        conn = await run_in_threadpool(get_spacie_connection, user["id"], db_client)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to load Spacie connection: {exc}"}, status_code=500)

    if not conn:
        return JSONResponse({"connected": False, "default_base_url": default_url}, status_code=200)

    return JSONResponse(
        {
            "connected": True,
            "spacie_base_url": conn.get("spacie_base_url"),
            "spacie_email": conn.get("spacie_email"),
            "last_synced_at": conn.get("last_synced_at"),
            "default_base_url": default_url,
        },
        status_code=200,
    )


async def connect_spacie(request):
    user, db_client, err = await _require_user(request)
    if err:
        return err
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body."}, status_code=400)

    if not isinstance(payload, dict):
        return JSONResponse({"error": "Invalid JSON body."}, status_code=400)

    raw_url = payload.get("spacie_base_url") or payload.get("base_url")
    raw_token = payload.get("token") or payload.get("pat_token")

    try:
        base_url = resolve_spacie_base_url(raw_url)
        listing = await run_in_threadpool(fetch_spacie_pdfs, base_url, raw_token)
        token_encrypted = encrypt_token(raw_token)
        spacie_email = (listing.get("user") or {}).get("email")

        await run_in_threadpool(
            upsert_spacie_connection,
            user["id"],
            base_url,
            token_encrypted,
            spacie_email,
            db_client,
        )
        sync_summary = await run_in_threadpool(
            sync_spacie_pdfs_for_user,
            user["id"],
            db_client,
            base_url,
            raw_token,
        )
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to connect Spacie: {exc}"}, status_code=500)

    return JSONResponse(
        {
            "connected": True,
            "spacie_base_url": base_url,
            "spacie_email": spacie_email or sync_summary.get("spacieEmail"),
            "last_synced_at": sync_summary.get("lastSyncedAt"),
            "sync": sync_summary,
        },
        status_code=200,
    )


async def sync_spacie(request):
    user, db_client, err = await _require_user(request)
    if err:
        return err
    try:
        conn = await run_in_threadpool(get_spacie_connection, user["id"], db_client)
        if not conn:
            return JSONResponse({"error": "Spacie is not connected."}, status_code=404)
        token = decrypt_token(conn.get("token_encrypted"))
        sync_summary = await run_in_threadpool(
            sync_spacie_pdfs_for_user,
            user["id"],
            db_client,
            conn.get("spacie_base_url"),
            token,
        )
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to sync Spacie PDFs: {exc}"}, status_code=500)

    return JSONResponse(
        {
            "connected": True,
            "spacie_base_url": conn.get("spacie_base_url"),
            "spacie_email": sync_summary.get("spacieEmail") or conn.get("spacie_email"),
            "last_synced_at": sync_summary.get("lastSyncedAt"),
            "sync": sync_summary,
        },
        status_code=200,
    )


async def proxy_spacie_file(request):
    user, db_client, err = await _require_user(request)
    if err:
        return err
    file_id = (request.path_params.get("file_id") or "").strip()
    try:
        conn = await run_in_threadpool(get_spacie_connection, user["id"], db_client)
        if not conn:
            return JSONResponse({"error": "Spacie is not connected."}, status_code=404)
        token = decrypt_token(conn.get("token_encrypted"))
        content, media_type = await run_in_threadpool(
            download_spacie_file,
            conn.get("spacie_base_url"),
            token,
            file_id,
        )
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to fetch Spacie file: {exc}"}, status_code=502)
    return Response(content=content, media_type=media_type)


async def disconnect_spacie(request):
    user, db_client, err = await _require_user(request)
    if err:
        return err
    try:
        await run_in_threadpool(delete_spacie_connection, user["id"], db_client)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to disconnect Spacie: {exc}"}, status_code=500)
    return JSONResponse({"connected": False}, status_code=200)


async def root_status(_request):
    return JSONResponse({"service": "AskBase API", "status": "ok"})


routes = [
    Route("/api/health", health, methods=["GET"]),
    Route("/api/auth/config", auth_config, methods=["GET"]),
    Route("/api/documents", get_documents, methods=["GET"]),
    Route("/api/documents/download/{document_name:path}", download_document, methods=["GET"]),
    Route("/api/documents/{document_name:path}", remove_document, methods=["DELETE"]),
    Route("/api/upload", upload_pdf, methods=["POST"]),
    Route("/api/integrations/spacie", get_spacie_status, methods=["GET"]),
    Route("/api/integrations/spacie/connect", connect_spacie, methods=["POST"]),
    Route("/api/integrations/spacie/sync", sync_spacie, methods=["POST"]),
    Route("/api/integrations/spacie/files/{file_id}", proxy_spacie_file, methods=["GET"]),
    Route("/api/integrations/spacie", disconnect_spacie, methods=["DELETE"]),
    Route("/api/chats", get_chats, methods=["GET"]),
    Route("/api/chats", new_chat, methods=["POST"]),
    Route("/api/chats/{chat_id}", get_chat_detail, methods=["GET"]),
    Route("/api/chats/{chat_id}", update_chat_title, methods=["PATCH"]),
    Route("/api/chats/{chat_id}", remove_chat, methods=["DELETE"]),
    Route("/api/ask", ask_question, methods=["POST"]),
]

if FRONTEND_DIST_DIR.exists():
    routes.append(Mount("/", app=StaticFiles(directory=str(FRONTEND_DIST_DIR), html=True), name="frontend"))
else:
    routes.append(Route("/", root_status, methods=["GET"]))

extra_origins = [
    origin.strip()
    for origin in os.getenv("ALLOWED_ORIGINS", "").split(",")
    if origin.strip()
]

app = Starlette(routes=routes)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
        *extra_origins,
    ],
    allow_origin_regex=r"https://.*\.vercel\.app",
    allow_methods=["*"],
    allow_headers=["*"],
)
