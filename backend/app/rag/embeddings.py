from fastembed import TextEmbedding


class EmbeddingService:
    """Service responsible for converting text into vector embeddings."""

    def __init__(self):
        self.model = TextEmbedding(
            model_name="BAAI/bge-small-en-v1.5"
        )

    def embed(self, text: str) -> list[float]:
        """Convert text into an embedding vector."""

        embedding = next(
            self.model.embed([text])
        )

        return embedding.tolist()


embedding_service = EmbeddingService()