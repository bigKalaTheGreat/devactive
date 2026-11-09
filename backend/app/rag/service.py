from app.rag.retriever import retriever


class RAGService:
    """Service responsible for retrieving trusted knowledge."""

    def __init__(self):
        # Seeded lazily on first search: seeding embeds documents,
        # which loads the embedding model — that must not happen at
        # import time (it breaks offline imports/tests).
        import threading

        self._seed_lock = threading.Lock()
        self._seeded = False

    def _load_knowledge(self):
        """Load initial knowledge into the retriever (once)."""
        if self._seeded:
            return
        with self._seed_lock:
            if self._seeded:
                return
            self._seed_documents()
            self._seeded = True

    def _seed_documents(self):

        retriever.add_document(
            """
            FastAPI uses decorators such as @app.get() and @app.post()
            to define HTTP endpoints. A route function can be synchronous
            or asynchronous using async def.
            """
        )

        retriever.add_document(
            """
            FastAPI dependencies can be declared using Depends().
            Dependencies are useful for authentication, database sessions,
            and reusable request logic.
            """
        )

        retriever.add_document(
            """
            SQLAlchemy AsyncSession is used for asynchronous database
            operations. Queries can be executed using await db.execute().
            """
        )

        retriever.add_document(
            """
            Python classes are created using the class keyword.
            A class can contain attributes and methods. The __init__
            method is commonly used to initialize object attributes.
            """

        )

    def search(self, query: str) -> list[str]:
        """Retrieve relevant knowledge for a question."""

        self._load_knowledge()
        return retriever.search(
            query=query,
            top_k=3,
        )


rag_service = RAGService()