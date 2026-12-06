
from pathlib import Path
from src.document_loader import load_pdf, load_pdf_bytes
from src.chunker import chunk_text
from src.embedding import generate_embeddings
from src.supabase_client import store_chunks


def _ingest_pages(pages, document_name, user_id=None, db_client=None):
    all_chunks = []

    print("Splitting document into chunks...")

    for page in pages:
        page_chunks = chunk_text(page["text"])

        for chunk in page_chunks:
            all_chunks.append({
                "page_number": page["page_number"],
                "text": chunk
            })

    if not all_chunks:
        print("No text found in the PDF.")
        return {
            "document_name": document_name,
            "pages": len(pages),
            "chunks": 0,
        }

    print(f"Created {len(all_chunks)} chunks.")

    print("Generating embeddings...")

    texts = [chunk["text"] for chunk in all_chunks]
    embeddings = generate_embeddings(texts)

    print("Saving chunks to Supabase...")

    store_chunks(
        all_chunks,
        embeddings,
        document_name,
        user_id=user_id,
        client=db_client,
    )

    print("Document successfully stored in Supabase!")
    return {
        "document_name": document_name,
        "pages": len(pages),
        "chunks": len(all_chunks),
    }


def ingest_document(pdf_path, user_id=None, db_client=None):
    document_name = Path(pdf_path).name
    print("\nReading PDF...")
    pages = load_pdf(pdf_path)
    return _ingest_pages(pages, document_name, user_id=user_id, db_client=db_client)


def ingest_pdf_bytes(document_name, data, user_id=None, db_client=None):
    """Ingest PDF bytes directly in memory without writing to local disk."""
    safe_name = Path(document_name).name
    print(f"\nReading PDF {safe_name} from memory...")
    pages = load_pdf_bytes(data)
    return _ingest_pages(pages, safe_name, user_id=user_id, db_client=db_client)


if __name__ == "__main__":
    pdf_path = input("Enter PDF path: ").strip().strip('"')
    ingest_document(pdf_path)
