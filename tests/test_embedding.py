from sentence_transformers import SentenceTransformer
from sklearn.metrics.pairwise import cosine_similarity

model = SentenceTransformer(
    "sentence-transformers/all-MiniLM-L6-v2"
)

sentences = [
    "Machine Learning",
    "Artificial Intelligence",
    "Football"
]

embeddings = model.encode(sentences)

print(cosine_similarity(embeddings))