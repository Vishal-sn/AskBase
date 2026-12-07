import os
from google import genai
from google.genai import types
from src.config import load_env

DEFAULT_MODEL = "gemini-3.5-flash-lite"

SYSTEM_PROMPT = (
    "You are a helpful document assistant. Answer the user's question using ONLY "
    "the provided document excerpts. Cite sources inline using the document label "
    "and page shown in brackets (e.g. [document_name, p. X] or [document_name - Tab, p. X]). "
    "If the provided excerpts do not contain enough information to answer the "
    "question, clearly state that you don't have enough information in the indexed documents."
)


def get_genai_client():
    """Create a Google GenAI client using GEMINI_API_KEY or GOOGLE_API_KEY."""
    load_env()
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise ValueError(
            "Missing GEMINI_API_KEY (or GOOGLE_API_KEY). Add it to src/.env or your environment."
        )
    return genai.Client(api_key=api_key)


def generate_answer(question, context, model=None, temperature=0.2, client=None):
    """Generate a grounded answer from retrieved document context."""
    active_client = client or get_genai_client()
    active_model = model or os.getenv("GEMINI_MODEL") or DEFAULT_MODEL

    prompt = (
        f"Context:\n{context}\n\n"
        f"Question: {question}\n\n"
        "Answer:"
    )

    response = active_client.models.generate_content(
        model=active_model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            temperature=temperature,
        ),
    )

    return (response.text or "").strip()
