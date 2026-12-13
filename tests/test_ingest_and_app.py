import io
import os
import sys
import types
import unittest
import zipfile
from unittest.mock import MagicMock, patch
import httpx


def _ensure_stubbed_dependencies():
    if "supabase" not in sys.modules:
        sb_mod = types.ModuleType("supabase")
        sb_mod.create_client = MagicMock(return_value=MagicMock())
        sb_mod.ClientOptions = MagicMock()
        sys.modules["supabase"] = sb_mod


_ensure_stubbed_dependencies()
os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_KEY", "sb_publishable_test_key")

from api.index import app as vercel_app  # noqa: E402
from src import api, document_loader, ingest, spacie_connector, supabase_client  # noqa: E402


FAKE_USER = {"id": "user-123", "email": "alice@example.com", "name": "Alice"}
FAKE_DB = MagicMock()


class TestIngestAndAPI(unittest.IsolatedAsyncioTestCase):
    def test_vercel_entrypoint_exports_app(self):
        self.assertIs(vercel_app, api.app)

    def test_public_supabase_config_rejects_secret_keys(self):
        with patch.dict(os.environ, {"SUPABASE_ANON_KEY": "sb_secret_danger"}):
            with self.assertRaises(ValueError):
                supabase_client.get_public_supabase_config()

        with patch.dict(os.environ, {"SUPABASE_ANON_KEY": "sb_publishable_safe"}):
            cfg = supabase_client.get_public_supabase_config()
            self.assertEqual(cfg["supabaseAnonKey"], "sb_publishable_safe")

    def test_ingest_document_and_bytes_return_summary(self):
        pages = [{"page_number": 1, "text": "Hello world from page one."}]
        with patch.object(ingest, "load_pdf", return_value=pages), patch.object(
            ingest, "load_document_bytes", return_value=pages
        ), patch.object(
            ingest, "chunk_text", return_value=["Hello world from page one."]
        ), patch.object(
            ingest, "generate_embeddings", return_value=[[0.1, 0.2]]
        ), patch.object(
            ingest, "delete_document"
        ) as mock_delete, patch.object(
            ingest, "store_chunks"
        ) as mock_store:
            summary_path = ingest.ingest_document(r"C:\docs\manual.pdf")
            summary_bytes = ingest.ingest_file_bytes(
                "../evil/manual.pdf",
                b"%PDF-1.4",
                user_id="user-123",
                db_client=FAKE_DB,
                replace=True,
            )

        self.assertEqual(mock_store.call_count, 2)
        mock_delete.assert_called_once_with("manual.pdf", user_id="user-123", client=FAKE_DB)
        self.assertEqual(summary_path, {"document_name": "manual.pdf", "pages": 1, "chunks": 1})
        self.assertEqual(summary_bytes, {"document_name": "manual.pdf", "pages": 1, "chunks": 1})

    def test_ingest_document_handles_empty_pdf(self):
        pages = [{"page_number": 1, "text": ""}]
        with patch.object(ingest, "load_pdf", return_value=pages), patch.object(
            ingest, "chunk_text", return_value=[]
        ), patch.object(
            ingest, "store_chunks"
        ) as mock_store:
            summary = ingest.ingest_document("empty.pdf")

        mock_store.assert_not_called()
        self.assertEqual(summary, {"document_name": "empty.pdf", "pages": 1, "chunks": 0})

    def test_validate_uploaded_file_supports_pdf_docx_txt_md(self):
        self.assertEqual(api.validate_uploaded_file("../evil/report.pdf", b"%PDF-1.4"), "report.pdf")
        self.assertEqual(api.validate_uploaded_file("notes.txt", b"hello"), "notes.txt")
        self.assertEqual(api.validate_uploaded_file("readme.md", b"# title"), "readme.md")
        self.assertEqual(api.validate_uploaded_file("spec.docx", b"PK"), "spec.docx")
        self.assertEqual(api.validate_uploaded_file("data.csv", b"a,b\n1,2"), "data.csv")
        self.assertEqual(api.validate_uploaded_file("cfg.json", b'{"a":1}'), "cfg.json")
        self.assertEqual(api.validate_uploaded_file("page.html", b"<p>hi</p>"), "page.html")
        self.assertEqual(api.validate_uploaded_file("receipt.png", b"OCR text", is_ocr=True), "receipt.png")
        with self.assertRaises(ValueError):
            api.validate_uploaded_file("image.png", b"png")
        with self.assertRaises(ValueError):
            api.validate_uploaded_file("empty.pdf", b"")

    def test_load_document_bytes_extracts_txt_md_and_docx(self):
        txt_pages = document_loader.load_document_bytes("notes.txt", b"Hello AskBase")
        md_pages = document_loader.load_document_bytes("doc.md", b"# Heading\nBody")
        csv_pages = document_loader.load_document_bytes("items.csv", b"name,qty\npen,2")
        json_pages = document_loader.load_document_bytes("data.json", b'{"status":"ok"}')
        html_pages = document_loader.load_document_bytes(
            "page.html", b"<html><style>body{}</style><body><h1>Title</h1><p>Hello</p></body></html>"
        )
        self.assertEqual(txt_pages, [{"page_number": 1, "text": "Hello AskBase"}])
        self.assertEqual(md_pages, [{"page_number": 1, "text": "# Heading\nBody"}])
        self.assertEqual(csv_pages, [{"page_number": 1, "text": "name,qty\npen,2"}])
        self.assertIn('"status": "ok"', json_pages[0]["text"])
        self.assertEqual(html_pages, [{"page_number": 1, "text": "Title\nHello"}])

        buf = io.BytesIO()
        xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>First paragraph</w:t></w:r></w:p>"
            "<w:p><w:r><w:t>Second paragraph</w:t></w:r></w:p></w:body></w:document>"
        )
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("word/document.xml", xml)

        docx_pages = document_loader.load_document_bytes("spec.docx", buf.getvalue())
        self.assertEqual(
            docx_pages,
            [{"page_number": 1, "text": "First paragraph\n\nSecond paragraph"}],
        )

    async def test_health_and_auth_config_and_unauth_rejected(self):
        transport = httpx.ASGITransport(app=api.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.get(
                "/api/health",
                headers={"Origin": "https://askbase-demo.vercel.app"},
            )
            cfg_resp = await client.get("/api/auth/config")
            unauth_docs = await client.get("/api/documents")
            unauth_ask = await client.post("/api/ask", json={"question": "hi"})
            root_resp = await api.root_status(MagicMock())

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("access-control-allow-origin"), "https://askbase-demo.vercel.app")
        self.assertEqual(cfg_resp.status_code, 200)
        self.assertIn("supabaseAnonKey", cfg_resp.json())
        self.assertEqual(unauth_docs.status_code, 401)
        self.assertEqual(unauth_ask.status_code, 401)
        self.assertEqual(root_resp.status_code, 200)

    async def test_upload_endpoint_ingests_bytes_and_handles_duplicates(self):
        with patch.object(api, "get_user_from_token", return_value=FAKE_USER), patch.object(
            api, "get_scoped_client", return_value=FAKE_DB
        ), patch.object(
            api, "document_exists", return_value=False
        ), patch.object(
            api,
            "ingest_file_bytes",
            return_value={"document_name": "guide.docx", "pages": 1, "chunks": 4},
        ) as mock_ingest:
            transport = httpx.ASGITransport(app=api.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                resp = await client.post(
                    "/api/upload",
                    headers={"Authorization": "Bearer valid-token"},
                    files={"file": ("../path/guide.docx", b"PK test", "application/octet-stream")},
                )

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"document_name": "guide.docx", "pages": 1, "chunks": 4})
        mock_ingest.assert_called_once_with("guide.docx", b"PK test", "user-123", FAKE_DB, False)

        with patch.object(api, "get_user_from_token", return_value=FAKE_USER), patch.object(
            api, "get_scoped_client", return_value=FAKE_DB
        ), patch.object(
            api, "document_exists", return_value=True
        ), patch.object(
            api,
            "ingest_file_bytes",
            return_value={"document_name": "guide.pdf", "pages": 2, "chunks": 4},
        ) as mock_replace:
            transport = httpx.ASGITransport(app=api.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                conflict = await client.post(
                    "/api/upload",
                    headers={"Authorization": "Bearer valid-token"},
                    files={"file": ("guide.pdf", b"%PDF-1.4 test", "application/pdf")},
                )
                skipped = await client.post(
                    "/api/upload?on_duplicate=skip",
                    headers={"Authorization": "Bearer valid-token"},
                    files={"file": ("guide.pdf", b"%PDF-1.4 test", "application/pdf")},
                )
                replaced = await client.post(
                    "/api/upload?on_duplicate=replace",
                    headers={"Authorization": "Bearer valid-token"},
                    files={"file": ("guide.pdf", b"%PDF-1.4 test", "application/pdf")},
                )

        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(conflict.json()["code"], "DUPLICATE_DOCUMENT")
        self.assertEqual(skipped.status_code, 200)
        self.assertTrue(skipped.json()["skipped"])
        self.assertEqual(replaced.status_code, 200)
        mock_replace.assert_called_once_with("guide.pdf", b"%PDF-1.4 test", "user-123", FAKE_DB, True)

        with patch.object(api, "get_user_from_token", return_value=FAKE_USER), patch.object(
            api, "get_scoped_client", return_value=FAKE_DB
        ), patch.object(
            api, "document_exists", return_value=False
        ), patch.object(
            api,
            "ingest_text_bytes",
            return_value={"document_name": "receipt.png", "pages": 1, "chunks": 2},
        ) as mock_ocr_ingest:
            transport = httpx.ASGITransport(app=api.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                ocr_resp = await client.post(
                    "/api/upload",
                    headers={"Authorization": "Bearer valid-token"},
                    data={"ocr_text": "1"},
                    files={"file": ("receipt.png", b"Total: $24.50", "text/plain")},
                )

        self.assertEqual(ocr_resp.status_code, 200)
        self.assertEqual(ocr_resp.json()["document_name"], "receipt.png")
        mock_ocr_ingest.assert_called_once_with("receipt.png", b"Total: $24.50", "user-123", FAKE_DB, False)

    async def test_ask_creates_chat_and_persists_exchange(self):
        mock_result = {
            "question": "What is the refund period?",
            "answer": "14 days [sample.pdf, p. 1].",
            "sources": [
                {
                    "document_name": "sample.pdf",
                    "page_number": 1,
                    "similarity": 0.91,
                    "content": "Refund period is 14 days.",
                }
            ],
        }
        with patch.object(api, "get_user_from_token", return_value=FAKE_USER), patch.object(
            api, "get_scoped_client", return_value=FAKE_DB
        ), patch.object(
            api, "create_chat", return_value={"id": "chat-1", "title": "What is the refund period?"}
        ) as mock_create, patch.object(
            api, "answer_question", return_value=mock_result
        ) as mock_qa, patch.object(
            api, "append_chat_exchange"
        ) as mock_append:
            transport = httpx.ASGITransport(app=api.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                bad_resp = await client.post(
                    "/api/ask",
                    headers={"Authorization": "Bearer valid-token"},
                    json={"question": "   "},
                )
                ok_resp = await client.post(
                    "/api/ask",
                    headers={"Authorization": "Bearer valid-token"},
                    json={"question": "What is the refund period?", "top_k": 3},
                )

        self.assertEqual(bad_resp.status_code, 400)
        self.assertEqual(ok_resp.status_code, 200)
        self.assertEqual(ok_resp.json()["chat_id"], "chat-1")
        self.assertEqual(ok_resp.json()["answer"], "14 days [sample.pdf, p. 1].")
        mock_create.assert_called_once_with("user-123", "What is the refund period?", FAKE_DB)
        mock_qa.assert_called_once_with("What is the refund period?", match_count=3, db_client=FAKE_DB)
        mock_append.assert_called_once()

    async def test_ask_returns_503_without_creating_orphan_chat(self):
        with patch.object(api, "get_user_from_token", return_value=FAKE_USER), patch.object(
            api, "get_scoped_client", return_value=FAKE_DB
        ), patch.object(
            api, "answer_question", side_effect=RuntimeError("503 UNAVAILABLE. high demand")
        ), patch.object(
            api, "create_chat"
        ) as mock_create:
            transport = httpx.ASGITransport(app=api.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                resp = await client.post(
                    "/api/ask",
                    headers={"Authorization": "Bearer valid-token"},
                    json={"question": "Why did this fail?"},
                )

        self.assertEqual(resp.status_code, 503)
        self.assertIn("temporarily overloaded", resp.json()["error"].lower())
        mock_create.assert_not_called()

    async def test_ask_fetches_kb_files_and_download_endpoint_serves_spacie_and_local_files(self):
        docs = [
            {
                "document_name": "Creta Insurance.pdf",
                "pages": 2,
                "chunks": 4,
                "source": "spacie",
                "source_tab_name": "Tab 2",
                "external_id": "spacie-item-1",
            },
            {
                "document_name": "notes.txt",
                "pages": 1,
                "chunks": 1,
                "source": "upload",
                "source_tab_name": None,
                "external_id": None,
            },
        ]
        with patch.dict(os.environ, {"SPACIE_TOKEN_SECRET": "dl-secret"}), patch.object(
            api, "get_user_from_token", return_value=FAKE_USER
        ), patch.object(
            api, "get_scoped_client", return_value=FAKE_DB
        ), patch.object(
            api, "list_documents", return_value=docs
        ), patch.object(
            api, "create_chat", return_value={"id": "chat-kb", "title": "can you send me pdf"}
        ), patch.object(
            api, "append_chat_exchange"
        ) as mock_append, patch.object(
            api, "answer_question"
        ) as mock_qa, patch.object(
            api,
            "get_spacie_connection",
            return_value={
                "spacie_base_url": "https://spacie.example.com",
                "token_encrypted": api.encrypt_token("spacie_pat_abc_123"),
            },
        ), patch.object(
            api, "download_spacie_file", return_value=(b"%PDF-1.4 original", "application/pdf")
        ) as mock_dl, patch.object(
            api, "get_document_text", return_value="Stored local note text."
        ):
            transport = httpx.ASGITransport(app=api.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                headers = {"Authorization": "Bearer valid-token"}
                ask_resp = await client.post(
                    "/api/ask",
                    headers=headers,
                    json={"question": "can you send me pdf"},
                )
                spacie_dl_resp = await client.get(
                    "/api/documents/download/Creta%20Insurance.pdf",
                    headers=headers,
                )
                local_dl_resp = await client.get(
                    "/api/documents/download/notes.txt",
                    headers=headers,
                )

        self.assertEqual(ask_resp.status_code, 200)
        mock_qa.assert_not_called()
        mock_append.assert_called_once()
        files = ask_resp.json()["files"]
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0]["document_name"], "Creta Insurance.pdf")

        self.assertEqual(spacie_dl_resp.status_code, 200)
        self.assertEqual(spacie_dl_resp.content, b"%PDF-1.4 original")
        self.assertEqual(spacie_dl_resp.headers.get("content-type"), "application/pdf")
        mock_dl.assert_called_once_with("https://spacie.example.com", "spacie_pat_abc_123", "spacie-item-1")

        self.assertEqual(local_dl_resp.status_code, 200)
        self.assertEqual(local_dl_resp.content, b"Stored local note text.")
        self.assertIn("notes_extracted.txt", local_dl_resp.headers.get("content-disposition", ""))

    async def test_documents_and_chats_endpoints(self):
        docs = [{"document_name": "sample.pdf", "pages": 3, "chunks": 10}]
        chats = [{"id": "chat-1", "title": "First chat"}]
        detail = {"chat": chats[0], "messages": [{"role": "user", "content": "Hi", "sources": []}]}

        with patch.object(api, "get_user_from_token", return_value=FAKE_USER), patch.object(
            api, "get_scoped_client", return_value=FAKE_DB
        ), patch.object(api, "list_documents", return_value=docs), patch.object(
            api, "delete_document", return_value=10
        ) as mock_del_doc, patch.object(
            api, "list_chats", return_value=chats
        ), patch.object(
            api, "get_chat_with_messages", return_value=detail
        ), patch.object(
            api, "rename_chat", return_value={"id": "chat-1", "title": "Renamed chat"}
        ) as mock_rename, patch.object(
            api, "delete_chat", return_value=True
        ) as mock_del_chat:
            transport = httpx.ASGITransport(app=api.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                headers = {"Authorization": "Bearer valid-token"}
                list_docs_resp = await client.get("/api/documents", headers=headers)
                del_doc_resp = await client.delete("/api/documents/sample.pdf", headers=headers)
                list_chats_resp = await client.get("/api/chats", headers=headers)
                chat_detail_resp = await client.get("/api/chats/chat-1", headers=headers)
                rename_resp = await client.patch(
                    "/api/chats/chat-1",
                    headers=headers,
                    json={"title": "Renamed chat"},
                )
                del_chat_resp = await client.delete("/api/chats/chat-1", headers=headers)

        self.assertEqual(list_docs_resp.json(), {"documents": docs})
        self.assertEqual(del_doc_resp.json(), {"document_name": "sample.pdf", "deleted_chunks": 10})
        mock_del_doc.assert_called_once_with("sample.pdf", "user-123", FAKE_DB)
        self.assertEqual(list_chats_resp.json(), {"chats": chats})
        self.assertEqual(chat_detail_resp.json(), detail)
        self.assertEqual(rename_resp.status_code, 200)
        self.assertEqual(rename_resp.json()["chat"]["title"], "Renamed chat")
        mock_rename.assert_called_once_with("chat-1", "user-123", "Renamed chat", FAKE_DB)
        self.assertEqual(del_chat_resp.json(), {"deleted": True, "chat_id": "chat-1"})
        mock_del_chat.assert_called_once_with("chat-1", "user-123", FAKE_DB)

    def test_spacie_token_encryption_and_sync(self):
        self.assertEqual(
            spacie_connector.resolve_spacie_base_url("https://spacie.vercel.app/#"),
            "https://spacie.vercel.app",
        )
        with patch.dict(os.environ, {"SPACIE_TOKEN_SECRET": "super-secret-test-key"}):
            token = "spacie_pat_abcdef123456_deadbeef"
            encrypted = spacie_connector.encrypt_token(token)
            self.assertNotIn(token, encrypted)
            self.assertEqual(spacie_connector.decrypt_token(encrypted), token)

        mock_http = MagicMock()
        mock_http.get.side_effect = [
            MagicMock(
                status_code=200,
                json=lambda: {
                    "user": {"email": "alice@gmail.com"},
                    "pdfs": [
                        {
                            "id": "pdf-new",
                            "title": "Architecture-Notes.pdf",
                            "tab_name": "Research",
                            "download_path": "/api/spacie/pdfs/pdf-new/file",
                        },
                        {
                            "id": "pdf-existing",
                            "title": "Existing.pdf",
                            "tab_name": "Notes",
                            "download_path": "/api/spacie/pdfs/pdf-existing/file",
                        },
                        {
                            "id": "img-new",
                            "title": "Receipt Scan",
                            "mime_type": "image/png",
                            "tab_name": "Receipts",
                            "download_path": "/api/spacie/pdfs/img-new/file",
                        },
                        {
                            "id": "pdf-scanned",
                            "title": "Aadhaar.pdf",
                            "mime_type": "application/pdf",
                            "tab_name": "Tab 1",
                            "download_path": "/api/spacie/pdfs/pdf-scanned/file",
                        },
                    ],
                },
            ),
            MagicMock(status_code=200, content=b"%PDF-1.4 decrypted bytes", headers={"content-type": "application/pdf"}),
            MagicMock(status_code=200, content=b"%PDF-1.4 scanned image pdf", headers={"content-type": "application/pdf"}),
        ]

        with patch.object(
            spacie_connector, "get_synced_spacie_ids", return_value={"pdf-existing", "pdf-deleted"}
        ), patch.object(
            spacie_connector, "delete_document_by_external_id", return_value=3
        ) as mock_del_ext, patch.object(
            spacie_connector, "ingest_file_bytes", side_effect=[{"chunks": 5}, {"chunks": 0}]
        ) as mock_ingest, patch.object(
            spacie_connector, "update_spacie_last_synced", return_value="2026-12-08T00:00:00Z"
        ):
            result = spacie_connector.sync_spacie_pdfs_for_user(
                "user-123",
                FAKE_DB,
                "https://spacie.example.com/",
                "spacie_pat_abc_123",
                http_client=mock_http,
            )

        self.assertEqual(result["totalRemote"], 4)
        self.assertEqual(result["importedCount"], 1)
        self.assertEqual(result["removedCount"], 3)
        self.assertEqual(
            result["pendingImages"],
            [
                {
                    "id": "img-new",
                    "title": "Receipt Scan.png",
                    "mime_type": "image/png",
                    "tab_name": "Receipts",
                },
                {
                    "id": "pdf-scanned",
                    "title": "Aadhaar.pdf",
                    "mime_type": "application/pdf",
                    "tab_name": "Tab 1",
                    "is_pdf": True,
                },
            ],
        )
        mock_del_ext.assert_called_once_with("user-123", "spacie", "pdf-deleted", client=FAKE_DB)
        mock_ingest.assert_any_call(
            "Architecture-Notes.pdf",
            b"%PDF-1.4 decrypted bytes",
            user_id="user-123",
            db_client=FAKE_DB,
            source="spacie",
            external_id="pdf-new",
            source_tab_name="Research",
        )

    async def test_spacie_endpoints_connect_sync_status_and_disconnect(self):
        with patch.dict(os.environ, {"SPACIE_TOKEN_SECRET": "endpoint-secret"}), patch.object(
            api, "get_user_from_token", return_value=FAKE_USER
        ), patch.object(
            api, "get_scoped_client", return_value=FAKE_DB
        ), patch.object(
            api, "fetch_spacie_pdfs", return_value={"user": {"email": "alice@gmail.com"}, "pdfs": []}
        ), patch.object(
            api, "upsert_spacie_connection"
        ) as mock_upsert, patch.object(
            api,
            "sync_spacie_pdfs_for_user",
            return_value={
                "totalRemote": 1,
                "importedCount": 1,
                "removedCount": 0,
                "lastSyncedAt": "2026-12-08T00:00:00Z",
                "spacieEmail": "alice@gmail.com",
            },
        ), patch.object(
            api,
            "get_spacie_connection",
            return_value={
                "spacie_base_url": "https://spacie.example.com",
                "token_encrypted": api.encrypt_token("spacie_pat_abc_123"),
                "spacie_email": "alice@gmail.com",
                "last_synced_at": "2026-12-08T00:00:00Z",
            },
        ), patch.object(
            api, "delete_spacie_connection", return_value=True
        ) as mock_del_conn:
            transport = httpx.ASGITransport(app=api.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                headers = {"Authorization": "Bearer valid-token"}
                conn_resp = await client.post(
                    "/api/integrations/spacie/connect",
                    headers=headers,
                    json={
                        "spacie_base_url": "https://spacie.example.com",
                        "token": "spacie_pat_abc_123",
                    },
                )
                status_resp = await client.get("/api/integrations/spacie", headers=headers)
                sync_resp = await client.post("/api/integrations/spacie/sync", headers=headers)
                with patch.object(
                    api, "download_spacie_file", return_value=(b"\x89PNG\r\n\x1a\n", "image/png")
                ) as mock_dl_file:
                    file_resp = await client.get("/api/integrations/spacie/files/img-new", headers=headers)
                with patch.object(api, "document_exists", return_value=False), patch.object(
                    api,
                    "ingest_text_bytes",
                    return_value={"document_name": "Receipt Scan.png", "pages": 1, "chunks": 1},
                ) as mock_ocr_spacie:
                    ocr_upload_resp = await client.post(
                        "/api/upload?on_duplicate=replace",
                        headers=headers,
                        data={
                            "ocr_text": "1",
                            "source": "spacie",
                            "external_id": "img-new",
                            "source_tab_name": "Receipts",
                        },
                        files={"file": ("Receipt Scan.png", b"Invoice #42", "text/plain")},
                    )
                disc_resp = await client.delete("/api/integrations/spacie", headers=headers)

        self.assertEqual(conn_resp.status_code, 200)
        self.assertTrue(conn_resp.json()["connected"])
        mock_upsert.assert_called_once()
        self.assertEqual(status_resp.status_code, 200)
        self.assertEqual(status_resp.json()["spacie_email"], "alice@gmail.com")
        self.assertEqual(sync_resp.status_code, 200)
        self.assertEqual(sync_resp.json()["sync"]["importedCount"], 1)
        self.assertEqual(file_resp.status_code, 200)
        self.assertEqual(file_resp.headers.get("content-type"), "image/png")
        mock_dl_file.assert_called_once_with("https://spacie.example.com", "spacie_pat_abc_123", "img-new")
        self.assertEqual(ocr_upload_resp.status_code, 200)
        mock_ocr_spacie.assert_called_once_with(
            "Receipt Scan.png",
            b"Invoice #42",
            "user-123",
            FAKE_DB,
            True,
            "spacie",
            "img-new",
            "Receipts",
        )
        self.assertEqual(disc_resp.status_code, 200)
        self.assertFalse(disc_resp.json()["connected"])
        mock_del_conn.assert_called_once_with("user-123", FAKE_DB)


if __name__ == "__main__":
    unittest.main()
