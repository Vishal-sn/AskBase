import argparse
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


def _tokenize(text):
    return [t for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(t) >= 2]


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

    # Check direct filename / tab matches
    q_tokens = set(_tokenize(q))
    matched_by_name = []
    for doc in docs:
        name = doc.get("document_name") or ""
        stem = Path(name).stem
        if name.lower() in q or (len(stem) >= 3 and stem.lower() in q):
            matched_by_name.append(doc)
            continue
        name_tokens = [t for t in _tokenize(stem) if t not in {"pdf", "docx", "txt", "png", "jpg", "jpeg"}]
        tab_tokens = _tokenize(doc.get("source_tab_name") or "")
        combined = set(name_tokens) | set(tab_tokens)
        if combined and len(combined & q_tokens) >= max(1, min(2, len(combined))):
            if has_transfer_verb:
                matched_by_name.append(doc)

    if looks_like_qa and not ("download" in q or has_kb_phrase or (explicit_download and has_file_noun)):
        return False, []

    if not (has_kb_phrase or (has_transfer_verb and (has_file_noun or matched_by_name))):
        return False, []

    if matched_by_name:
        return True, matched_by_name

    if re.search(r"\bpdfs?\b", q):
        pdf_docs = [d for d in docs if (d.get("document_name") or "").lower().endswith(".pdf")]
        return True, pdf_docs if pdf_docs else docs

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
