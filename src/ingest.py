from pathlib import Path
from src.document_loader import load_document_bytes, load_pdf, load_text_bytes
from src.chunker import chunk_text
from src.embedding import generate_embeddings
from src.supabase_client import delete_document, store_chunks


def _ingest_pages(
    pages,
    document_name,
    user_id=None,
    db_client=None,
    replace=False,
    source="upload",
    external_id=None,
    source_tab_name=None,
):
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
        print("No text found in the document.")
        return {
            "document_name": document_name,
            "pages": len(pages),
            "chunks": 0,
        }

    print(f"Created {len(all_chunks)} chunks.")

    print("Generating embeddings...")

    texts = [chunk["text"] for chunk in all_chunks]
    embeddings = generate_embeddings(texts)

    if replace:
        delete_document(document_name, user_id=user_id, client=db_client)

    print("Saving chunks to Supabase...")

    store_chunks(
        all_chunks,
        embeddings,
        document_name,
        user_id=user_id,
        client=db_client,
        source=source,
        external_id=external_id,
        source_tab_name=source_tab_name,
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


def ingest_file_bytes(
    document_name,
    data,
    user_id=None,
    db_client=None,
    replace=False,
    source="upload",
    external_id=None,
    source_tab_name=None,
):
    """Ingest document bytes (PDF, DOCX, TXT, MD) directly in memory."""
    safe_name = Path(document_name).name
    print(f"\nReading {safe_name} from memory...")
    pages = load_document_bytes(safe_name, data)
    return _ingest_pages(
        pages,
        safe_name,
        user_id=user_id,
        db_client=db_client,
        replace=replace,
        source=source,
        external_id=external_id,
        source_tab_name=source_tab_name,
    )


def ingest_text_bytes(
    document_name,
    data,
    user_id=None,
    db_client=None,
    replace=False,
    source="upload",
    external_id=None,
    source_tab_name=None,
):
    """Ingest pre-extracted UTF-8 text bytes (e.g. from browser OCR) under document_name."""
    safe_name = Path(document_name).name
    pages = load_text_bytes(data)
    return _ingest_pages(
        pages,
        safe_name,
        user_id=user_id,
        db_client=db_client,
        replace=replace,
        source=source,
        external_id=external_id,
        source_tab_name=source_tab_name,
    )


def ingest_pdf_bytes(document_name, data, user_id=None, db_client=None, replace=False):
    """Backwards-compatible alias for ingest_file_bytes."""
    return ingest_file_bytes(
        document_name,
        data,
        user_id=user_id,
        db_client=db_client,
        replace=replace,
    )
