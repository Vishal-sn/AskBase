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
        sys.modules["supabase"] = sb_mod


_ensure_stubbed_dependencies()
os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_KEY", "test-supabase-key")

from api.index import app as vercel_app  # noqa: E402
from src import api, ingest, supabase_client  # noqa: E402


class TestIngestAndAPI(unittest.IsolatedAsyncioTestCase):
    def test_vercel_entrypoint_exports_app(self):
        self.assertIs(vercel_app, api.app)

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
            summary_bytes = ingest.ingest_pdf_bytes("../evil/manual.pdf", b"%PDF-1.4")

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

    async def test_health_and_vercel_cors_headers(self):
        transport = httpx.ASGITransport(app=api.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.get(
                "/api/health",
                headers={"Origin": "https://askbase-demo.vercel.app"},
            )
            root_resp = await api.root_status(MagicMock())
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"status": "ok"})
        self.assertEqual(
            resp.headers.get("access-control-allow-origin"),
            "https://askbase-demo.vercel.app",
        )
        self.assertEqual(root_resp.status_code, 200)

    async def test_upload_endpoint_ingests_bytes_without_disk(self):
        with patch.object(
            api,
            "ingest_pdf_bytes",
            return_value={"document_name": "guide.pdf", "pages": 2, "chunks": 4},
        ) as mock_ingest:
            transport = httpx.ASGITransport(app=api.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                resp = await client.post(
                    "/api/upload",
                    files={"file": ("../path/guide.pdf", b"%PDF-1.4 test", "application/pdf")},
                )

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"document_name": "guide.pdf", "pages": 2, "chunks": 4})
        mock_ingest.assert_called_once_with("guide.pdf", b"%PDF-1.4 test")

    async def test_ask_endpoint_validates_and_returns_answer(self):
        transport = httpx.ASGITransport(app=api.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            bad_resp = await client.post("/api/ask", json={"question": "   "})
            self.assertEqual(bad_resp.status_code, 400)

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
            with patch.object(api, "answer_question", return_value=mock_result) as mock_qa:
                ok_resp = await client.post(
                    "/api/ask",
                    json={"question": "What is the refund period?", "top_k": 3},
                )

        self.assertEqual(ok_resp.status_code, 200)
        self.assertEqual(ok_resp.json(), mock_result)
        mock_qa.assert_called_once_with("What is the refund period?", match_count=3)

    def test_supabase_list_and_delete_documents(self):
        mock_rows = [
            {"document_name": "beta.pdf", "page_number": 1},
            {"document_name": "alpha.pdf", "page_number": 1},
            {"document_name": "alpha.pdf", "page_number": 2},
            {"document_name": "alpha.pdf", "page_number": 2},
        ]
        mock_table = MagicMock()
        mock_table.select.return_value.execute.return_value = MagicMock(data=mock_rows)
        mock_table.delete.return_value.eq.return_value.execute.return_value = MagicMock(data=[{}, {}])

        with patch.object(supabase_client, "supabase") as mock_sb:
            mock_sb.table.return_value = mock_table
            docs = supabase_client.list_documents()
            deleted = supabase_client.delete_document("beta.pdf")

        self.assertEqual(
            docs,
            [
                {"document_name": "alpha.pdf", "pages": 2, "chunks": 3},
                {"document_name": "beta.pdf", "pages": 1, "chunks": 1},
            ],
        )
        self.assertEqual(deleted, 2)

    async def test_documents_list_and_delete_endpoints(self):
        docs = [{"document_name": "sample.pdf", "pages": 3, "chunks": 10}]
        transport = httpx.ASGITransport(app=api.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            with patch.object(api, "list_documents", return_value=docs):
                list_resp = await client.get("/api/documents")
            with patch.object(api, "delete_document", return_value=10) as mock_del:
                del_resp = await client.delete("/api/documents/sample.pdf")

        self.assertEqual(list_resp.status_code, 200)
        self.assertEqual(list_resp.json(), {"documents": docs})
        self.assertEqual(del_resp.status_code, 200)
        self.assertEqual(del_resp.json(), {"document_name": "sample.pdf", "deleted_chunks": 10})
        mock_del.assert_called_once_with("sample.pdf")


if __name__ == "__main__":
    unittest.main()
