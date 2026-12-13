import math
import os
import sys
import types
import unittest
from unittest.mock import MagicMock, patch


def _ensure_stubbed_dependencies():
    if "supabase" not in sys.modules:
        sb_mod = types.ModuleType("supabase")
        sb_mod.create_client = MagicMock(return_value=MagicMock())
        sb_mod.ClientOptions = MagicMock()
        sys.modules["supabase"] = sb_mod


_ensure_stubbed_dependencies()

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_KEY", "test-supabase-key")

from src import embedding, llm, qa, retriever  # noqa: E402


class TestEmbeddingAndRetriever(unittest.TestCase):
    def test_generate_embeddings_normalizes_and_batches(self):
        mock_client = MagicMock()
        mock_client.models.embed_content.return_value = MagicMock(
            embeddings=[MagicMock(values=[3.0, 4.0])]
        )

        vectors = embedding.generate_embeddings(
            ["hello"],
            task_type="RETRIEVAL_QUERY",
            client=mock_client,
        )

        self.assertEqual(len(vectors), 1)
        self.assertAlmostEqual(vectors[0][0], 0.6)
        self.assertAlmostEqual(vectors[0][1], 0.8)
        self.assertAlmostEqual(math.sqrt(sum(v * v for v in vectors[0])), 1.0)
        call_kwargs = mock_client.models.embed_content.call_args.kwargs
        self.assertEqual(call_kwargs["config"].output_dimensionality, 384)
        self.assertEqual(call_kwargs["config"].task_type, "RETRIEVAL_QUERY")

    def test_retrieve_chunks_rejects_empty_query(self):
        with self.assertRaises(ValueError):
            retriever.retrieve_chunks("   ")

    def test_retrieve_chunks_filters_by_min_similarity(self):
        fake_chunks = [
            {"document_name": "a.pdf", "page_number": 1, "content": "high", "similarity": 0.85},
            {"document_name": "a.pdf", "page_number": 2, "content": "low", "similarity": 0.30},
        ]
        with patch.object(
            retriever,
            "generate_embeddings",
            return_value=[[0.5, 0.5]],
        ) as mock_embed, patch.object(
            retriever,
            "search_chunks",
            return_value=fake_chunks,
        ) as mock_search:
            results = retriever.retrieve_chunks("refund policy", match_count=4, min_similarity=0.5)

        mock_embed.assert_called_once_with(
            ["refund policy"],
            show_progress_bar=False,
            task_type="RETRIEVAL_QUERY",
        )
        mock_search.assert_called_once()
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["content"], "high")

    def test_format_context_includes_sources(self):
        formatted = retriever.format_context([
            {
                "document_name": "sample.pdf",
                "page_number": 3,
                "similarity": 0.9123,
                "content": "Refunds are issued within 14 days.",
            },
            {
                "document_name": "Architecture-Notes.pdf",
                "source_tab_name": "Research",
                "page_number": 2,
                "similarity": 0.85,
                "content": "Spacie note excerpt.",
            },
        ])
        self.assertIn("[1] (sample.pdf, p. 3 | similarity: 0.912)", formatted)
        self.assertIn("[2] (Architecture-Notes.pdf - Research, p. 2 | similarity: 0.850)", formatted)
        self.assertIn("Refunds are issued within 14 days.", formatted)


class TestLLMAndQA(unittest.TestCase):
    def test_get_genai_client_requires_api_key(self):
        with patch.object(llm, "load_env"), patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                llm.get_genai_client()

    def test_generate_answer_calls_gemini_client(self):
        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = MagicMock(text="  14 days [sample.pdf, p. 3].  ")

        answer = llm.generate_answer(
            "How long is the refund period?",
            "[1] (sample.pdf, p. 3)\nRefunds take 14 days.",
            model="gemini-3.5-flash-lite",
            temperature=0.1,
            client=mock_client,
        )

        self.assertEqual(answer, "14 days [sample.pdf, p. 3].")
        call_kwargs = mock_client.models.generate_content.call_args.kwargs
        self.assertEqual(call_kwargs["model"], "gemini-3.5-flash-lite")
        self.assertIn("How long is the refund period?", call_kwargs["contents"])
        self.assertEqual(call_kwargs["config"].temperature, 0.1)
        self.assertEqual(call_kwargs["config"].system_instruction, llm.SYSTEM_PROMPT)

    def test_get_genai_client_disables_default_sdk_retries(self):
        with patch.object(llm, "load_env"), patch.dict(
            os.environ, {"GEMINI_API_KEY": "fake-key"}, clear=True
        ), patch.object(llm.genai, "Client") as mock_ctor:
            llm.get_genai_client()

        http_options = mock_ctor.call_args.kwargs["http_options"]
        self.assertEqual(http_options.retry_options.attempts, 1)

    def test_generate_answer_falls_back_on_503_or_429(self):
        mock_client = MagicMock()
        mock_client.models.generate_content.side_effect = [
            RuntimeError("503 UNAVAILABLE. high demand"),
            RuntimeError("429 RESOURCE_EXHAUSTED"),
            MagicMock(text="Recovered via fallback model."),
        ]

        answer = llm.generate_answer(
            "What is the summary?",
            "[1] (doc.pdf, p. 1)\nSummary text.",
            client=mock_client,
        )

        self.assertEqual(answer, "Recovered via fallback model.")
        called_models = [c.kwargs["model"] for c in mock_client.models.generate_content.call_args_list]
        self.assertEqual(
            called_models,
            [llm.DEFAULT_MODEL, llm.FALLBACK_MODELS[0], llm.FALLBACK_MODELS[1]],
        )

    def test_answer_question_no_chunks_skips_llm(self):
        with patch.object(qa, "retrieve_chunks", return_value=[]), patch.object(
            qa, "generate_answer"
        ) as mock_gen:
            result = qa.answer_question("Unknown topic?")

        mock_gen.assert_not_called()
        self.assertEqual(result["sources"], [])
        self.assertIn("could not find", result["answer"].lower())

    def test_answer_question_returns_answer_and_sources(self):
        chunks = [
            {
                "document_name": "sample.pdf",
                "page_number": 2,
                "similarity": 0.88,
                "content": "Policy details.",
            }
        ]
        with patch.object(qa, "retrieve_chunks", return_value=chunks), patch.object(
            qa, "generate_answer", return_value="Answer from docs [sample.pdf, p. 2]."
        ) as mock_gen:
            result = qa.answer_question("What is the policy?", match_count=3)

        mock_gen.assert_called_once()
        self.assertEqual(result["answer"], "Answer from docs [sample.pdf, p. 2].")
        self.assertEqual(len(result["sources"]), 1)
        self.assertEqual(result["sources"][0]["document_name"], "sample.pdf")
        self.assertEqual(result["sources"][0]["page_number"], 2)

    def test_match_knowledge_base_files_detects_fetch_requests(self):
        docs = [
            {"document_name": "Aadhaar.pdf", "pages": 1, "chunks": 9, "source": "spacie", "source_tab_name": "Tab 1"},
            {"document_name": "Creta Insurance.pdf", "pages": 2, "chunks": 5, "source": "spacie", "source_tab_name": "Tab 2"},
            {"document_name": "Receipt Scan.png", "pages": 1, "chunks": 2, "source": "upload"},
        ]

        is_req, matches = qa.match_knowledge_base_files("can you send me pdf", docs)
        self.assertTrue(is_req)
        self.assertEqual([d["document_name"] for d in matches], ["Aadhaar.pdf", "Creta Insurance.pdf"])

        is_req_typo, matches_typo = qa.match_knowledge_base_files("send me aadhar pdf", docs)
        self.assertTrue(is_req_typo)
        self.assertEqual([d["document_name"] for d in matches_typo], ["Aadhaar.pdf"])

        is_req_missing, matches_missing = qa.match_knowledge_base_files("send me driving license pdf", docs)
        self.assertTrue(is_req_missing)
        self.assertEqual(matches_missing, [])

        is_req_named, matches_named = qa.match_knowledge_base_files("send me receipt scan", docs)
        self.assertTrue(is_req_named)
        self.assertEqual([d["document_name"] for d in matches_named], ["Receipt Scan.png"])

        is_req_kb, matches_kb = qa.match_knowledge_base_files("fetch files in knowledge base", docs)
        self.assertTrue(is_req_kb)
        self.assertEqual(len(matches_kb), 3)

        is_req_qa, matches_qa = qa.match_knowledge_base_files("when will creta insurance end", docs)
        self.assertFalse(is_req_qa)
        self.assertEqual(matches_qa, [])

        is_req_summary, _ = qa.match_knowledge_base_files("summarize the pdf", docs)
        self.assertFalse(is_req_summary)


if __name__ == "__main__":
    unittest.main()
