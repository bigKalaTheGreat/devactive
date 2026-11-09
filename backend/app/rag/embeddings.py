from fastembed import TextEmbedding


class EmbeddingService:
    """Service responsible for converting text into vector embeddings."""

    def __init__(self):
        # Lazily initialized on first use: constructing
        # TextEmbedding downloads the model, which must not happen
        # at import time (it breaks offline imports/tests).
        self.model = None

    def _ensure_model(self):
        """Load the production model on first embedding request."""
        if self.model is None:
            self.model = TextEmbedding(
                model_name="BAAI/bge-small-en-v1.5"
            )
        return self.model

    def embed(self, text: str) -> list[float]:
        """Convert text into an embedding vector."""

        embedding = next(
            self._ensure_model().embed([text])
        )

        return embedding.tolist()


embedding_service = EmbeddingService()