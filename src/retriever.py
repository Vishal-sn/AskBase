from src.embedding import generate_embeddings
from src.supabase_client import search_chunks


def retrieve_chunks(query, match_count=5, min_similarity=None, db_client=None):
    """Embed a query and retrieve the top matching document chunks from Supabase."""
    cleaned_query = (query or "").strip()
    if not cleaned_query:
        raise ValueError("Query must be a non-empty string.")

    query_embedding = generate_embeddings(
        [cleaned_query],
        show_progress_bar=False,
        task_type="RETRIEVAL_QUERY",
    )[0]
    chunks = search_chunks(query_embedding, match_count=match_count, client=db_client) or []

    if min_similarity is not None:
        chunks = [
            chunk
            for chunk in chunks
            if chunk.get("similarity") is None or chunk["similarity"] >= min_similarity
        ]

    return chunks


def format_context(chunks):
    """Format retrieved chunks with source metadata for prompt grounding."""
    sections = []

    for idx, chunk in enumerate(chunks, start=1):
        doc_name = chunk.get("document_name") or "unknown"
        tab_name = chunk.get("source_tab_name")
        source_label = f"{doc_name} - {tab_name}" if tab_name else doc_name
        page = chunk.get("page_number")
        page_label = f"p. {page}" if page is not None else "p. ?"
        similarity = chunk.get("similarity")
        score_label = f" | similarity: {similarity:.3f}" if isinstance(similarity, (int, float)) else ""
        content = (chunk.get("content") or "").strip()

        sections.append(f"[{idx}] ({source_label}, {page_label}{score_label})\n{content}")

    return "\n\n---\n\n".join(sections)
