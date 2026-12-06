import os
import sys
import types
import unittest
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
from src import api, ingest, supabase_client  # noqa: E402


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
            ingest, "load_pdf_bytes", return_value=pages
        ), patch.object(
            ingest, "chunk_text", return_value=["Hello world from page one."]
        ), patch.object(
            ingest, "generate_embeddings", return_value=[[0.1, 0.2]]
        ), patch.object(
            ingest, "store_chunks"
        ) as mock_store:
            summary_path = ingest.ingest_document(r"C:\docs\manual.pdf")
            summary_bytes = ingest.ingest_pdf_bytes(
                "../evil/manual.pdf",
                b"%PDF-1.4",
                user_id="user-123",
                db_client=FAKE_DB,
            )

        self.assertEqual(mock_store.call_count, 2)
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

    def test_validate_uploaded_pdf_sanitizes_and_validates(self):
        self.assertEqual(api.validate_uploaded_pdf("../evil/report.pdf", b"%PDF-1.4"), "report.pdf")
        with self.assertRaises(ValueError):
            api.validate_uploaded_pdf("notes.txt", b"hello")
        with self.assertRaises(ValueError):
            api.validate_uploaded_pdf("empty.pdf", b"")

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

    async def test_upload_endpoint_ingests_bytes_for_authenticated_user(self):
        with patch.object(api, "get_user_from_token", return_value=FAKE_USER), patch.object(
            api, "get_scoped_client", return_value=FAKE_DB
        ), patch.object(
            api,
            "ingest_pdf_bytes",
            return_value={"document_name": "guide.pdf", "pages": 2, "chunks": 4},
        ) as mock_ingest:
            transport = httpx.ASGITransport(app=api.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                resp = await client.post(
                    "/api/upload",
                    headers={"Authorization": "Bearer valid-token"},
                    files={"file": ("../path/guide.pdf", b"%PDF-1.4 test", "application/pdf")},
                )

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"document_name": "guide.pdf", "pages": 2, "chunks": 4})
        mock_ingest.assert_called_once_with("guide.pdf", b"%PDF-1.4 test", "user-123", FAKE_DB)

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
            api, "delete_chat", return_value=True
        ) as mock_del_chat:
            transport = httpx.ASGITransport(app=api.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                headers = {"Authorization": "Bearer valid-token"}
                list_docs_resp = await client.get("/api/documents", headers=headers)
                del_doc_resp = await client.delete("/api/documents/sample.pdf", headers=headers)
                list_chats_resp = await client.get("/api/chats", headers=headers)
                chat_detail_resp = await client.get("/api/chats/chat-1", headers=headers)
                del_chat_resp = await client.delete("/api/chats/chat-1", headers=headers)

        self.assertEqual(list_docs_resp.json(), {"documents": docs})
        self.assertEqual(del_doc_resp.json(), {"document_name": "sample.pdf", "deleted_chunks": 10})
        mock_del_doc.assert_called_once_with("sample.pdf", "user-123", FAKE_DB)
        self.assertEqual(list_chats_resp.json(), {"chats": chats})
        self.assertEqual(chat_detail_resp.json(), detail)
        self.assertEqual(del_chat_resp.json(), {"deleted": True, "chat_id": "chat-1"})
        mock_del_chat.assert_called_once_with("chat-1", "user-123", FAKE_DB)


if __name__ == "__main__":
    unittest.main()
