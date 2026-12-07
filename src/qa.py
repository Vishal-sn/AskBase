import argparse
from src.retriever import format_context, retrieve_chunks
from src.llm import generate_answer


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
