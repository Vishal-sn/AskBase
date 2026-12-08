import os
from google import genai
from google.genai import types
from src.config import load_env

DEFAULT_MODEL = "gemini-3.5-flash-lite"
FALLBACK_MODELS = (
    "gemini-2.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash",
)
FALLBACK_STATUS_CODES = {404, 408, 429, 500, 503}

SYSTEM_PROMPT = (
    "You are a helpful document assistant. Answer the user's question clearly and directly "
    "using ONLY the provided document excerpts. Do not include inline source citations, "
    "filenames, page numbers, or bracketed references like [document_name, p. X] in your "
    "response, as sources are shown separately below the answer. "
    "If the provided excerpts do not contain enough information to answer the "
    "question, clearly state that you don't have enough information in the indexed documents."
)


def extract_gemini_status_code(exc):
    """Extract numeric HTTP status code from a GenAI error when available."""
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return code
    text = str(exc)
    for candidate in (429, 503, 404, 500, 408):
        if f"{candidate}" in text:
            return candidate
    upper = text.upper()
    if "RESOURCE_EXHAUSTED" in upper or "TOO MANY REQUESTS" in upper:
        return 429
    if "UNAVAILABLE" in upper or "HIGH DEMAND" in upper:
        return 503
    return None


def get_genai_client():
    """Create a Google GenAI client using GEMINI_API_KEY or GOOGLE_API_KEY."""
    load_env()
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise ValueError(
            "Missing GEMINI_API_KEY (or GOOGLE_API_KEY). Add it to src/.env or your environment."
        )
    # Disable the SDK's default 5-attempt retry against the same failing model
    # so a single 429/503 does not burn 5x free-tier quota before switching models.
    http_options = types.HttpOptions(
        retry_options=types.HttpRetryOptions(attempts=1)
    )
    return genai.Client(api_key=api_key, http_options=http_options)


def _candidate_models(explicit_model=None):
    if explicit_model:
        return [explicit_model]
    primary = os.getenv("GEMINI_MODEL") or DEFAULT_MODEL
    candidates = []
    for name in (primary, *FALLBACK_MODELS):
        if name and name not in candidates:
            candidates.append(name)
    return candidates


def generate_answer(question, context, model=None, temperature=0.2, client=None):
    """Generate a grounded answer from retrieved document context."""
    active_client = client or get_genai_client()
    candidates = _candidate_models(model)

    prompt = (
        f"Context:\n{context}\n\n"
        f"Question: {question}\n\n"
        "Answer:"
    )

    last_exc = None
    for idx, candidate_model in enumerate(candidates):
        try:
            response = active_client.models.generate_content(
                model=candidate_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    temperature=temperature,
                ),
            )
            return (response.text or "").strip()
        except Exception as exc:
            last_exc = exc
            code = extract_gemini_status_code(exc)
            has_next = idx < len(candidates) - 1
            if has_next and code in FALLBACK_STATUS_CODES:
                continue
            raise

    raise last_exc
