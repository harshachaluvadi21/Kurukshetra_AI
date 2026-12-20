import logging
import os
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import chromadb
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_google_genai import GoogleGenerativeAIEmbeddings

from app.core.settings import settings
from app.rag.vectorstore.base import VectorStore

logger = logging.getLogger("kurukshetra.rag.chroma")


class ChromaVectorStore(VectorStore):
    """ChromaDB vector store supporting self-hosted HTTP server, local persistence, and legacy read-only Chroma Cloud."""

    def __init__(self, collection_name: str = "kurukshetra_knowledge"):
        self.collection_name = collection_name
        self.persist_directory = settings.chroma_persist_directory
        self.is_cloud_readonly = False

        api_key = settings.google_api_key or "dummy_key_for_dev_mode"
        self.embeddings = GoogleGenerativeAIEmbeddings(
            model="models/gemini-embedding-2",
            google_api_key=api_key,
        )

        self.client = self._create_client()
        self.vector_store: Optional[Chroma] = None

        # Only wrap with langchain_chroma.Chroma for writable clients (self-hosted or local).
        # langchain_chroma.Chroma.__init__ calls get_or_create_collection (a write op),
        # which fails on read-only Chroma Cloud.
        if not self.is_cloud_readonly:
            self.vector_store = Chroma(
                client=self.client,
                collection_name=self.collection_name,
                embedding_function=self.embeddings,
            )

    def _create_client(self):
        mode = (settings.chroma_mode or "local").strip().lower()

        # 1. Explicit local persistent mode (default for Render Free + local dev)
        if mode == "local":
            os.makedirs(self.persist_directory, exist_ok=True)
            self.is_cloud_readonly = False
            logger.info("Using local persistent ChromaDB at %s", self.persist_directory)
            return chromadb.PersistentClient(path=self.persist_directory)

        # 2. Self-hosted ChromaDB server
        if mode == "server" and settings.chroma_server_url:
            try:
                parsed = urlparse(settings.chroma_server_url)
                host = parsed.hostname or settings.chroma_server_url
                ssl = parsed.scheme == "https"
                port = parsed.port or (443 if ssl else 8000)
                headers = {}
                if settings.chroma_server_auth_token:
                    headers["Authorization"] = f"Bearer {settings.chroma_server_auth_token}"

                client = chromadb.HttpClient(
                    host=host,
                    port=port,
                    ssl=ssl,
                    headers=headers or None,
                )
                self.is_cloud_readonly = False
                logger.info("Connected to self-hosted ChromaDB at %s", settings.chroma_server_url)
                return client
            except Exception as exc:
                logger.warning(
                    "Self-hosted ChromaDB unavailable (%s), falling back to local persistent store: %s",
                    settings.chroma_server_url,
                    exc,
                )

        # 3. Legacy Chroma Cloud (strictly read-only, only when explicitly requested)
        if mode == "cloud_readonly" and settings.chroma_host and settings.chroma_api_key:
            try:
                client = chromadb.HttpClient(
                    host=settings.chroma_host,
                    ssl=True,
                    headers={"x-chroma-token": settings.chroma_api_key},
                    tenant=settings.chroma_tenant or chromadb.config.DEFAULT_TENANT,
                    database=settings.chroma_database or chromadb.config.DEFAULT_DATABASE,
                )
                self.is_cloud_readonly = True
                logger.info("Connected to legacy Chroma Cloud in read-only mode.")
                return client
            except Exception as exc:
                logger.warning(
                    "Hosted Chroma unavailable, falling back to local persistent store: %s", exc
                )

        # 4. Safe fallback to local persistent ChromaDB
        os.makedirs(self.persist_directory, exist_ok=True)
        self.is_cloud_readonly = False
        return chromadb.PersistentClient(path=self.persist_directory)

    def add_texts(self, texts: List[str], metadatas: List[Dict[str, Any]]):
        if self.is_cloud_readonly:
            raise RuntimeError(
                "Chroma Cloud is read-only and does not accept writes. "
                "Configure CHROMA_SERVER_URL or local CHROMA_PERSIST_DIRECTORY for writes."
            )
        self.vector_store.add_texts(texts=texts, metadatas=metadatas)

    def similarity_search_with_score(
        self,
        query: str,
        k: int = 4,
        filter: Optional[Dict[str, Any]] = None,
    ) -> List[Tuple[Document, float]]:
        if self.is_cloud_readonly:
            return self._query_cloud_readonly(query=query, k=k, filter=filter)

        kwargs: Dict[str, Any] = {"query": query, "k": k}
        if filter is not None:
            kwargs["filter"] = filter
        return self.vector_store.similarity_search_with_score(**kwargs)

    def _query_cloud_readonly(
        self,
        query: str,
        k: int = 4,
        filter: Optional[Dict[str, Any]] = None,
    ) -> List[Tuple[Document, float]]:
        """Execute a strictly read-only query against Chroma Cloud without creating collections."""
        try:
            collection = self.client.get_collection(name=self.collection_name)
        except Exception as exc:
            logger.warning(
                "Failed to open read-only Chroma Cloud collection '%s': %s",
                self.collection_name,
                exc,
            )
            return []

        query_embedding = self.embeddings.embed_query(query)
        query_kwargs: Dict[str, Any] = {
            "query_embeddings": [query_embedding],
            "n_results": k,
            "include": ["documents", "metadatas", "distances"],
        }
        if filter is not None:
            query_kwargs["where"] = filter

        raw = collection.query(**query_kwargs)
        docs = (raw.get("documents") or [[]])[0]
        metas = (raw.get("metadatas") or [[]])[0]
        dists = (raw.get("distances") or [[]])[0]

        results: List[Tuple[Document, float]] = []
        for idx, content in enumerate(docs):
            metadata = metas[idx] if idx < len(metas) and metas[idx] else {}
            distance = float(dists[idx]) if idx < len(dists) else 1.0
            results.append((Document(page_content=content, metadata=metadata), distance))
        return results
