import base64
import json
import os
from datetime import datetime, timezone
from supabase import ClientOptions, create_client
from src.config import load_env

load_env()

url = os.getenv("SUPABASE_URL")
key = os.getenv("SUPABASE_KEY")

if not url or not key:
    raise ValueError("Supabase credentials missing in .env file!")

supabase = create_client(url, key)


def _to_vector_list(embedding):
    return embedding.tolist() if hasattr(embedding, "tolist") else list(embedding)


def _is_public_supabase_key(candidate):
    """Return True only when a Supabase key is safe for browser clients."""
    if not candidate:
        return False
    if candidate.startswith("sb_secret_"):
        return False
    if candidate.startswith("sb_publishable_"):
        return True
    parts = candidate.split(".")
    if len(parts) == 3:
        try:
            padded = parts[1] + "=" * (-len(parts[1]) % 4)
            payload = json.loads(base64.urlsafe_b64decode(padded.encode("utf-8")).decode("utf-8"))
            return payload.get("role") == "anon"
        except Exception:
            return False
    return False


def get_public_supabase_config():
    """Return public Supabase URL and anon/publishable key for browser OAuth."""
    anon_key = os.getenv("SUPABASE_ANON_KEY") or key
    if not _is_public_supabase_key(anon_key):
        raise ValueError(
            "Public Supabase anon key missing. Set SUPABASE_ANON_KEY (not service_role) in env."
        )
    return {"supabaseUrl": url, "supabaseAnonKey": anon_key}


def get_user_from_token(access_token):
    """Verify a Supabase JWT and return basic user profile details."""
    if not access_token:
        raise ValueError("Missing access token.")
    response = supabase.auth.get_user(jwt=access_token)
    user = getattr(response, "user", None)
    if user is None or not getattr(user, "id", None):
        raise ValueError("Invalid or expired session.")

    metadata = getattr(user, "user_metadata", None) or {}
    return {
        "id": user.id,
        "email": getattr(user, "email", None),
        "name": metadata.get("full_name") or metadata.get("name") or getattr(user, "email", "User"),
        "avatar_url": metadata.get("avatar_url") or metadata.get("picture"),
    }


def get_scoped_client(access_token=None):
    """Create a per-request Supabase client carrying the user's JWT for RLS."""
    if not access_token:
        return supabase
    return create_client(
        url,
        key,
        options=ClientOptions(
            headers={"Authorization": f"Bearer {access_token}"},
            auto_refresh_token=False,
            persist_session=False,
        ),
    )


def store_chunks(chunks, embeddings, document_name, user_id=None, client=None):
    """Store document chunks and their embeddings in Supabase."""
    db = client or supabase
    records = []

    for chunk, embedding in zip(chunks, embeddings):
        record = {
            "document_name": document_name,
            "page_number": chunk["page_number"],
            "content": chunk["text"],
            "embedding": _to_vector_list(embedding),
        }
        if user_id:
            record["user_id"] = user_id
        records.append(record)

    response = db.table("document_chunks").insert(records).execute()
    return response.data


def search_chunks(query_embedding, match_count=5, client=None):
    """Find the most relevant document chunks for the active user."""
    db = client or supabase
    response = db.rpc(
        "match_document_chunks",
        {
            "query_embedding": _to_vector_list(query_embedding),
            "match_count": match_count,
        },
    ).execute()
    return response.data


def list_documents(user_id=None, client=None):
    """Return distinct indexed documents with page and chunk counts."""
    db = client or supabase
    query = db.table("document_chunks").select("document_name, page_number")
    if user_id:
        query = query.eq("user_id", user_id)
    response = query.execute()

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


def document_exists(document_name, user_id=None, client=None):
    """Check whether a document with the given name already exists for the user."""
    db = client or supabase
    query = (
        db.table("document_chunks")
        .select("document_name")
        .eq("document_name", document_name)
    )
    if user_id:
        query = query.eq("user_id", user_id)
    response = query.limit(1).execute()
    return len(response.data or []) > 0


def delete_document(document_name, user_id=None, client=None):
    """Delete all stored chunks for a document name and return deleted count."""
    db = client or supabase
    query = db.table("document_chunks").delete().eq("document_name", document_name)
    if user_id:
        query = query.eq("user_id", user_id)
    response = query.execute()
    return len(response.data or [])


def list_chats(user_id, client=None):
    """Return all saved chats for a user ordered by most recently updated."""
    db = client or supabase
    response = (
        db.table("chats")
        .select("id, title, created_at, updated_at")
        .eq("user_id", user_id)
        .order("updated_at", desc=True)
        .execute()
    )
    return response.data or []


def create_chat(user_id, title="New chat", client=None):
    """Create a new chat record for the user."""
    db = client or supabase
    clean_title = (title or "New chat").strip()[:80] or "New chat"
    response = (
        db.table("chats")
        .insert({"user_id": user_id, "title": clean_title})
        .execute()
    )
    rows = response.data or []
    if not rows:
        raise RuntimeError("Failed to create chat.")
    return rows[0]


def get_chat_with_messages(chat_id, user_id, client=None):
    """Fetch a chat and its ordered messages for the owning user."""
    db = client or supabase
    chat_resp = (
        db.table("chats")
        .select("id, title, created_at, updated_at")
        .eq("id", chat_id)
        .eq("user_id", user_id)
        .execute()
    )
    chats = chat_resp.data or []
    if not chats:
        return None

    msg_resp = (
        db.table("chat_messages")
        .select("id, role, content, sources, created_at")
        .eq("chat_id", chat_id)
        .eq("user_id", user_id)
        .order("created_at", desc=False)
        .execute()
    )
    return {"chat": chats[0], "messages": msg_resp.data or []}


def append_chat_exchange(chat_id, user_id, question, answer, sources, client=None):
    """Persist user question + assistant answer to a chat and bump updated_at."""
    db = client or supabase
    db.table("chat_messages").insert([
        {
            "chat_id": chat_id,
            "user_id": user_id,
            "role": "user",
            "content": question,
            "sources": [],
        },
        {
            "chat_id": chat_id,
            "user_id": user_id,
            "role": "assistant",
            "content": answer,
            "sources": sources or [],
        },
    ]).execute()

    db.table("chats").update({
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", chat_id).eq("user_id", user_id).execute()


def rename_chat(chat_id, user_id, title, client=None):
    """Update a user's chat title and return the updated chat record or None."""
    db = client or supabase
    clean_title = (title or "").strip()[:80]
    if not clean_title:
        raise ValueError("Chat title must not be empty.")
    response = (
        db.table("chats")
        .update({
            "title": clean_title,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
        .eq("id", chat_id)
        .eq("user_id", user_id)
        .execute()
    )
    rows = response.data or []
    return rows[0] if rows else None


def delete_chat(chat_id, user_id, client=None):
    """Delete a user's chat (messages cascade) and return True if deleted."""
    db = client or supabase
    response = (
        db.table("chats")
        .delete()
        .eq("id", chat_id)
        .eq("user_id", user_id)
        .execute()
    )
    return len(response.data or []) > 0
