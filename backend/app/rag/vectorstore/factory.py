import logging
from urllib.parse import urlparse

from app.rag.vectorstore.base import VectorStore
from app.rag.vectorstore.chroma import ChromaVectorStore

logger = logging.getLogger("kurukshetra.rag.factory")


def create_vector_store(collection_name: str = "kurukshetra_knowledge") -> VectorStore:
    """Create the configured ChromaDB vector store instance."""
    store = ChromaVectorStore(collection_name=collection_name)
    logger.info(
        "Initialized ChromaVectorStore (collection=%s, cloud_readonly=%s).",
        collection_name,
        store.is_cloud_readonly,
    )
    return store
