from app.rag.embeddings import embedding_service


class Retriever:
    """Retrieves knowledge relevant to a user question."""

    def __init__(self):
        self.documents = []

    def add_document(self, text: str):
        """Add a document to the knowledge base."""

        embedding = embedding_service.embed(text)

        self.documents.append(
            {
                "text": text,
                "embedding": embedding,
            }
        )

    def search(self, query: str, top_k: int = 3) -> list[str]:
        """Find documents relevant to the query."""

        if not self.documents:
            return []

        query_embedding = embedding_service.embed(query)

        results = []

        for document in self.documents:
            score = self._similarity(
                query_embedding,
                document["embedding"],
            )

            results.append(
                {
                    "text": document["text"],
                    "score": score,
                }
            )

        results.sort(
            key=lambda item: item["score"],
            reverse=True,
        )

        return [
            result["text"]
            for result in results[:top_k]
        ]

    def _similarity(
        self,
        vector_a: list[float],
        vector_b: list[float],
    ) -> float:
        """Calculate cosine similarity between two vectors."""

        dot_product = sum(
            a * b
            for a, b in zip(vector_a, vector_b)
        )

        magnitude_a = sum(
            a * a
            for a in vector_a
        ) ** 0.5

        magnitude_b = sum(
            b * b
            for b in vector_b
        ) ** 0.5

        if magnitude_a == 0 or magnitude_b == 0:
            return 0.0

        return dot_product / (
            magnitude_a * magnitude_b
        )


retriever = Retriever()