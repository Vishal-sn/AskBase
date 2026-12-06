
from sentence_transformers import SentenceTransformer
from sklearn.metrics.pairwise import cosine_similarity

model = SentenceTransformer("all-MiniLM-L6-v2")

documents = [
    "The refund period is 14 calendar days.",
    "The company was founded in 2018.",
    "The support team responds within one business day.",
    "Students need at least 70 percent to pass the assessment."
]

question = "How long do I have to get my money back?"

# Convert documents and question into embeddings
document_embeddings = model.encode(documents)
question_embedding = model.encode([question])

# Calculate similarity scores
scores = cosine_similarity(
    question_embedding,
    document_embeddings
)[0]

# Sort results from highest to lowest similarity
ranked_results = sorted(
    zip(scores, documents),
    reverse=True
)

print("\nQuestion:", question)
print("\nMost relevant results:\n")

for score, document in ranked_results:
    print(f"Similarity: {score:.4f}")
    print("Text:", document)
    print()
