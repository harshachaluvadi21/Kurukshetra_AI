import logging
from datetime import datetime
from typing import Any, Dict, Optional

from app.events.event_bus import event_bus
from app.events.event_types import AppEvent, EventType
from app.rag.models import KnowledgeChunk, KnowledgeEvidence
from app.rag.vectorstore.base import VectorStore
from app.rag.vectorstore.factory import create_vector_store

logger = logging.getLogger("kurukshetra.rag.service")


class KnowledgeService:
    def __init__(self, collection_name: str = "kurukshetra_knowledge"):
        # Defer vector store creation until first retrieval to avoid
        # network/DB calls during FastAPI module import or startup.
        self._collection_name = collection_name
        self._vector_store: Optional[VectorStore] = None

    @property
    def vector_store(self) -> Optional[VectorStore]:
        if self._vector_store is None:
            try:
                self._vector_store = create_vector_store(collection_name=self._collection_name)
            except Exception as exc:
                logger.error("Failed to initialize vector store: %s", exc)
                return None
        return self._vector_store

    async def retrieve_knowledge(
        self,
        query: str,
        claim_context: str,
        run_id: str,
        agent_name: str,
        k: int = 4,
        filter: Optional[Dict[str, Any]] = None,
    ) -> KnowledgeEvidence:
        """
        Retrieves relevant chunks from the configured vector store and packages them into KnowledgeEvidence.
        """
        await self._emit(EventType.RAG_RETRIEVAL_STARTED, run_id, agent_name, f"Retrieving knowledge for: {query}")

        try:
            store = self.vector_store
            if store is None:
                raise RuntimeError("Vector store is unavailable.")

            results = store.similarity_search_with_score(query, k=k, filter=filter)

            chunks = []
            for doc, score in results:
                relevance = max(0.0, 1.0 - score) if score < 1.0 else 0.5

                chunk = KnowledgeChunk(
                    chunk_id=doc.metadata.get("chunk_id", "unknown"),
                    source=doc.metadata.get("source", "unknown"),
                    document_name=doc.metadata.get("document_name", "unknown"),
                    category=doc.metadata.get("category", "unknown"),
                    content=doc.page_content,
                    relevance_score=relevance,
                )
                chunks.append(chunk)

            await self._emit(
                EventType.CHUNKS_RETRIEVED,
                run_id,
                agent_name,
                f"Retrieved {len(chunks)} chunks from Knowledge Base.",
                {"chunks_count": len(chunks)},
            )

            confidence = sum(c.relevance_score for c in chunks) / len(chunks) if chunks else 0.0

            evidence = KnowledgeEvidence(
                claim=claim_context,
                supporting_chunks=chunks,
                confidence=round(confidence, 2),
            )

            await self._emit(
                EventType.KNOWLEDGE_EVIDENCE_GENERATED,
                run_id,
                agent_name,
                f"Knowledge Evidence built with {evidence.confidence*100}% confidence.",
            )
            return evidence

        except Exception as e:
            # If Google API key is missing or vector store fails, fallback gracefully
            logger.warning("Knowledge retrieval failed: %s", e)
            await self._emit(
                EventType.KNOWLEDGE_EVIDENCE_GENERATED,
                run_id,
                agent_name,
                f"Knowledge retrieval failed: {str(e)}",
            )
            return KnowledgeEvidence(
                claim=claim_context,
                supporting_chunks=[],
                confidence=0.0,
            )

    async def _emit(self, event_type: EventType, run_id: str, agent_name: str, message: str, payload: dict = None):
        event = AppEvent(
            event_type=event_type,
            run_id=run_id,
            timestamp=datetime.utcnow(),
            data={
                "agent_name": agent_name,
                "message": message,
                **(payload or {}),
            },
        )
        await event_bus.publish(event)


knowledge_service = KnowledgeService()
