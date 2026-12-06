
import os
from supabase import create_client
from src.config import load_env

load_env()

url = os.getenv("SUPABASE_URL")
key = os.getenv("SUPABASE_KEY")

if not url or not key:
    raise ValueError("Supabase credentials missing in .env file!")

supabase = create_client(url, key)


def _to_vector_list(embedding):
    return embedding.tolist() if hasattr(embedding, "tolist") else list(embedding)


def store_chunks(chunks, embeddings, document_name):
    """
    Store document chunks and their embeddings in Supabase.
    """

    records = []

    for chunk, embedding in zip(chunks, embeddings):
        records.append({
            "document_name": document_name,
            "page_number": chunk["page_number"],
            "content": chunk["text"],
            "embedding": _to_vector_list(embedding)
        })

    response = (
        supabase.table("document_chunks")
        .insert(records)
        .execute()
    )

    return response.data


def search_chunks(query_embedding, match_count=5):
    """
    Find the most relevant document chunks.
    """

    response = supabase.rpc(
        "match_document_chunks",
        {
            "query_embedding": _to_vector_list(query_embedding),
            "match_count": match_count
        }
    ).execute()

    return response.data


def list_documents():
    """Return distinct indexed documents with page and chunk counts."""
    response = (
        supabase.table("document_chunks")
        .select("document_name, page_number")
        .execute()
    )
    rows = response.data or []
    grouped = {}
    for row in rows:
        name = row.get("document_name")
        if not name:
            continue
        entry = grouped.setdefault(name, {"document_name": name, "pages": set(), "chunks": 0})
        entry["chunks"] += 1
        if row.get("page_number") is not None:
            entry["pages"].add(row["page_number"])

    docs = [
        {
            "document_name": entry["document_name"],
            "pages": len(entry["pages"]),
            "chunks": entry["chunks"],
        }
        for entry in grouped.values()
    ]
    docs.sort(key=lambda d: d["document_name"].lower())
    return docs


def delete_document(document_name):
    """Delete all stored chunks for a document name and return deleted count."""
    response = (
        supabase.table("document_chunks")
        .delete()
        .eq("document_name", document_name)
        .execute()
    )
    return len(response.data or [])