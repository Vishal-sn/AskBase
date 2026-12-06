import os
from pathlib import Path
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from src.ingest import ingest_pdf_bytes
from src.qa import answer_question
from src.supabase_client import delete_document, list_documents

ROOT_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIST_DIR = ROOT_DIR / "frontend" / "dist"


def validate_uploaded_pdf(filename, data):
    """Validate uploaded PDF bytes and return a sanitized basename."""
    safe_name = Path(filename or "").name
    if not safe_name or not safe_name.lower().endswith(".pdf"):
        raise ValueError("Please upload a valid .pdf file.")
    if not data:
        raise ValueError("Uploaded PDF file is empty.")
    return safe_name


async def health(_request):
    return JSONResponse({"status": "ok"})


async def get_documents(_request):
    try:
        docs = await run_in_threadpool(list_documents)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to load documents: {exc}"}, status_code=500)
    return JSONResponse({"documents": docs}, status_code=200)


async def remove_document(request):
    document_name = request.path_params.get("document_name", "").strip()
    if not document_name:
        return JSONResponse({"error": "Document name is required."}, status_code=400)
    try:
        deleted = await run_in_threadpool(delete_document, document_name)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to delete document: {exc}"}, status_code=500)
    return JSONResponse({"document_name": document_name, "deleted_chunks": deleted}, status_code=200)


async def upload_pdf(request):
    form = await request.form()
    uploaded = form.get("file")
    if uploaded is None or not hasattr(uploaded, "read"):
        return JSONResponse({"error": "Missing 'file' field in form data."}, status_code=400)

    try:
        data = await uploaded.read()
    finally:
        await uploaded.close()
    try:
        safe_name = validate_uploaded_pdf(uploaded.filename, data)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)

    try:
        summary = await run_in_threadpool(ingest_pdf_bytes, safe_name, data)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to ingest PDF: {exc}"}, status_code=500)

    if summary["chunks"] == 0:
        return JSONResponse(
            {"error": f"No extractable text found in {summary['document_name']}."},
            status_code=422,
        )

    return JSONResponse(summary, status_code=200)


async def ask_question(request):
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body."}, status_code=400)

    question = (payload.get("question") or "").strip() if isinstance(payload, dict) else ""
    if not question:
        return JSONResponse({"error": "Question must not be empty."}, status_code=400)

    raw_top_k = payload.get("top_k", 5) if isinstance(payload, dict) else 5
    try:
        top_k = int(raw_top_k)
    except (TypeError, ValueError):
        return JSONResponse({"error": "top_k must be an integer."}, status_code=400)
    top_k = max(1, min(top_k, 20))

    try:
        result = await run_in_threadpool(answer_question, question, match_count=top_k)
    except Exception as exc:
        return JSONResponse({"error": f"Failed to generate answer: {exc}"}, status_code=500)

    return JSONResponse(result, status_code=200)


async def root_status(_request):
    return JSONResponse({"service": "AskBase API", "status": "ok"})


routes = [
    Route("/api/health", health, methods=["GET"]),
    Route("/api/documents", get_documents, methods=["GET"]),
    Route("/api/documents/{document_name:path}", remove_document, methods=["DELETE"]),
    Route("/api/upload", upload_pdf, methods=["POST"]),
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
