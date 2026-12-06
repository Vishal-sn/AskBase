import math
import os
from google.genai import types
from src.llm import get_genai_client

EMBEDDING_MODEL = os.getenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
EMBEDDING_DIMENSIONS = 384
BATCH_SIZE = 50


def _normalize(vector):
    """Unit-normalize an embedding vector for cosine similarity search."""
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0:
        return list(vector)
    return [v / norm for v in vector]


def generate_embeddings(
    texts,
    show_progress_bar=True,
    task_type="RETRIEVAL_DOCUMENT",
    client=None,
):
    """Convert text strings into unit-normalized 384-dimensional Gemini vectors."""
    if not texts:
        return []

    active_client = client or get_genai_client()
    model_name = os.getenv("GEMINI_EMBEDDING_MODEL") or EMBEDDING_MODEL
    vectors = []

    for start in range(0, len(texts), BATCH_SIZE):
        batch = texts[start : start + BATCH_SIZE]
        response = active_client.models.embed_content(
            model=model_name,
            contents=batch,
            config=types.EmbedContentConfig(
                output_dimensionality=EMBEDDING_DIMENSIONS,
                task_type=task_type,
            ),
        )
        for item in response.embeddings:
            vectors.append(_normalize(item.values))

    return vectors
