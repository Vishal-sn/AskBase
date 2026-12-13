import argparse
from difflib import SequenceMatcher
from pathlib import Path
import re
from src.document_loader import IMAGE_EXTENSIONS
from src.retriever import format_context, retrieve_chunks
from src.llm import generate_answer

_TRANSFER_VERBS = (
    "send",
    "give",
    "get",
    "fetch",
    "download",
    "export",
    "share",
    "pull",
    "bring",
    "show",
    "list",
)
_FILE_NOUNS = (
    "pdf",
    "pdfs",
    "file",
    "files",
    "doc",
    "docs",
    "document",
    "documents",
    "image",
    "images",
    "photo",
    "photos",
    "scan",
    "scans",
    "knowledge base",
    "kb",
)
_QA_INDICATORS = (
    "summarize",
    "summary",
    "explain",
    "about",
    "takeaways",
    "mention",
    "mean",
    "why ",
    "how ",
    "when ",
    "who ",
    "compare",
    "difference",
    "inside",
)
_FILE_REQUEST_STOPWORDS = set(_TRANSFER_VERBS) | {
    "open",
    "pdf",
    "pdfs",
    "file",
    "files",
    "doc",
    "docs",
    "document",
    "documents",
    "image",
    "images",
    "photo",
    "photos",
    "scan",
    "scans",
    "kb",
    "knowledge",
    "base",
    "can",
    "could",
    "would",
    "will",
    "please",
    "pls",
    "me",
    "my",
    "the",
    "this",
    "that",
    "all",
    "any",
    "every",
    "from",
    "in",
    "into",
    "on",
    "of",
    "to",
    "for",
    "with",
    "you",
    "your",
    "here",
    "back",
    "which",
    "what",
    "is",
    "are",
    "it",
}
_EXT_TOKENS = {"pdf", "docx", "txt", "md", "csv", "json", "html", "htm", "png", "jpg", "jpeg", "webp", "bmp"}


def _tokenize(text):
    return [t for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(t) >= 2]


def _collapse_repeats(token):
    return re.sub(r"(.)\1+", r"\1", token)


def _token_similarity(q_tok, doc_tok):
    if q_tok == doc_tok:
        return 1.0
    if len(q_tok) >= 3 and len(doc_tok) >= 3 and _collapse_repeats(q_tok) == _collapse_repeats(doc_tok):
        return 0.96
    if len(q_tok) >= 4 and (q_tok in doc_tok or doc_tok in q_tok):
        return 0.9
    return SequenceMatcher(None, q_tok, doc_tok).ratio()


def looks_like_file_request(question):
    """Quick pre-check for whether a prompt may be asking to fetch/list Knowledge Base files."""
    q = (question or "").strip().lower()
    if not q:
        return False
    has_transfer_verb = any(re.search(rf"\b{re.escape(v)}\b", q) for v in _TRANSFER_VERBS)
    has_kb_phrase = "knowledge base" in q or bool(
        re.search(r"\b(my|all)\s+(files|pdfs|docs|documents|images)\b", q)
    )
    looks_like_qa = any(ind in q for ind in _QA_INDICATORS)
    if looks_like_qa and not ("download" in q or has_kb_phrase):
        return False
    return has_kb_phrase or has_transfer_verb


def match_knowledge_base_files(question, documents):
    """Detect whether the user wants to fetch/download Knowledge Base files and return matches.

    Returns (is_file_request, matched_documents).
    """
    q = (question or "").strip().lower()
    if not q:
        return False, []

    docs = list(documents or [])
    explicit_download = any(v in q for v in ("download", "fetch file", "export file", "send me", "give me"))
    has_transfer_verb = any(re.search(rf"\b{re.escape(v)}\b", q) for v in _TRANSFER_VERBS)
    has_file_noun = any(re.search(rf"\b{re.escape(n)}\b", q) for n in _FILE_NOUNS)
    has_kb_phrase = "knowledge base" in q or bool(re.search(r"\b(my|all)\s+(files|pdfs|docs|documents|images)\b", q))
    looks_like_qa = any(ind in q for ind in _QA_INDICATORS)

    q_all_tokens = _tokenize(q)
    q_keywords = [t for t in q_all_tokens if t not in _FILE_REQUEST_STOPWORDS]

    scored_matches = []
    for doc in docs:
        name = doc.get("document_name") or ""
        stem = Path(name).stem
        if name.lower() in q or (len(stem) >= 3 and stem.lower() in q):
            scored_matches.append((1.0, doc))
            continue

        name_tokens = [t for t in _tokenize(stem) if t not in _EXT_TOKENS]
        tab_text = (doc.get("source_tab_name") or "").lower()
        tab_tokens = _tokenize(tab_text)
        doc_tokens = set(name_tokens)
        if tab_text and tab_text in q:
            scored_matches.append((0.85, doc))
            continue

        if doc_tokens and q_keywords:
            best_tok_score = max(
                _token_similarity(qt, dt)
                for qt in q_keywords
                for dt in doc_tokens
            )
            if best_tok_score >= 0.78:
                scored_matches.append((best_tok_score, doc))
                continue

        if tab_tokens and q_keywords:
            if set(q_keywords) & set(tab_tokens):
                scored_matches.append((0.8, doc))

    if looks_like_qa and not ("download" in q or has_kb_phrase or (explicit_download and has_file_noun)):
        return False, []

    if not (has_kb_phrase or (has_transfer_verb and (has_file_noun or scored_matches))):
        return False, []

    if scored_matches:
        top_score = max(score for score, _ in scored_matches)
        best_docs = [doc for score, doc in scored_matches if score >= top_score - 0.12]
        if re.search(r"\bpdfs?\b", q):
            pdf_only = [d for d in best_docs if (d.get("document_name") or "").lower().endswith(".pdf")]
            if pdf_only:
                best_docs = pdf_only
        return True, best_docs

    # User specified concrete filename words that did not match any Knowledge Base file
    if q_keywords:
        return True, []

    if re.search(r"\bpdfs?\b", q):
        pdf_docs = [d for d in docs if (d.get("document_name") or "").lower().endswith(".pdf")]
        return True, pdf_docs

    if re.search(r"\b(images?|photos?|scans?|png|jpe?g|webp)\b", q):
        img_docs = [
            d for d in docs if Path(d.get("document_name") or "").suffix.lower() in IMAGE_EXTENSIONS
        ]
        return True, img_docs

    return True, docs


def answer_question(question, match_count=5, min_similarity=None, model=None, db_client=None):
    """Run the full RAG query + LLM Q&A pipeline for a user question."""
    chunks = retrieve_chunks(
        question,
        match_count=match_count,
        min_similarity=min_similarity,
        db_client=db_client,
    )

    if not chunks:
        return {
            "question": question,
            "answer": "I could not find any relevant information in the indexed documents.",
            "sources": [],
        }

    context = format_context(chunks)
    answer = generate_answer(question, context, model=model)

    sources = [
        {
            "document_name": chunk.get("document_name"),
            "page_number": chunk.get("page_number"),
            "similarity": chunk.get("similarity"),
            "content": chunk.get("content"),
            "source": chunk.get("source") or "upload",
            "source_tab_name": chunk.get("source_tab_name"),
        }
        for chunk in chunks
    ]

    return {
        "question": question,
        "answer": answer,
        "sources": sources,
    }


def _print_result(result):
    print("\nAnswer:\n")
    print(result["answer"])
    if result["sources"]:
        print("\nSources:")
        for idx, src in enumerate(result["sources"], start=1):
            doc = src.get("document_name") or "unknown"
            page = src.get("page_number")
            sim = src.get("similarity")
            sim_str = f" (similarity: {sim:.3f})" if isinstance(sim, (int, float)) else ""
            print(f"  [{idx}] {doc}, page {page}{sim_str}")


def main():
    parser = argparse.ArgumentParser(description="Ask questions over ingested PDF documents.")
    parser.add_argument("-q", "--question", help="Single question to ask (omit for interactive mode).")
    parser.add_argument("-k", "--top-k", type=int, default=5, help="Number of chunks to retrieve.")
    parser.add_argument("--min-similarity", type=float, default=None, help="Optional similarity threshold.")
    parser.add_argument("--model", default=None, help="Override Gemini model name.")
    args = parser.parse_args()

    if args.question:
        result = answer_question(
            args.question,
            match_count=args.top_k,
            min_similarity=args.min_similarity,
            model=args.model,
        )
        _print_result(result)
        return

    print("AskBase Q&A (type 'exit' or 'quit' to stop)")
    while True:
        try:
            question = input("\nAsk a question: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting.")
            break

        if not question or question.lower() in {"exit", "quit"}:
            break

        result = answer_question(
            question,
            match_count=args.top_k,
            min_similarity=args.min_similarity,
            model=args.model,
        )
        _print_result(result)


if __name__ == "__main__":
    main()
