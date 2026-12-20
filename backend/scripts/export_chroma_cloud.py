"""
Export all Chroma Cloud collections (IDs, embeddings, documents, metadata) to a verified JSON backup.

Usage:
    python scripts/export_chroma_cloud.py
"""
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import chromadb
from app.core.settings import settings

BACKUP_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "chroma_backup"))
BACKUP_FILE = os.path.join(BACKUP_DIR, "chroma_cloud_backup.json")


def _to_serializable(value):
    if hasattr(value, "tolist"):
        return value.tolist()
    if isinstance(value, list):
        return [_to_serializable(v) for v in value]
    return value


def export_all():
    if not (settings.chroma_host and settings.chroma_api_key):
        raise RuntimeError("CHROMA_HOST and CHROMA_API_KEY must be set to export from Chroma Cloud.")

    client = chromadb.HttpClient(
        host=settings.chroma_host,
        ssl=True,
        headers={"x-chroma-token": settings.chroma_api_key},
        tenant=settings.chroma_tenant or chromadb.config.DEFAULT_TENANT,
        database=settings.chroma_database or chromadb.config.DEFAULT_DATABASE,
    )

    collections = client.list_collections()
    backup_payload = {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "source_host": settings.chroma_host,
        "tenant": settings.chroma_tenant or chromadb.config.DEFAULT_TENANT,
        "database": settings.chroma_database or chromadb.config.DEFAULT_DATABASE,
        "collections": [],
    }

    for col in collections:
        total_count = col.count()
        raw = col.get(include=["documents", "metadatas", "embeddings"])
        ids = raw.get("ids") or []
        documents = raw.get("documents") or []
        metadatas = raw.get("metadatas") or []
        raw_embeddings = raw.get("embeddings")
        embeddings = _to_serializable(raw_embeddings) if raw_embeddings is not None else []

        if len(ids) != total_count:
            raise RuntimeError(
                f"Collection '{col.name}' count mismatch: expected {total_count}, got {len(ids)}"
            )

        embedding_dim = len(embeddings[0]) if embeddings and embeddings[0] else 0
        backup_payload["collections"].append(
            {
                "name": col.name,
                "metadata": col.metadata,
                "count": total_count,
                "embedding_dimension": embedding_dim,
                "ids": ids,
                "documents": documents,
                "metadatas": metadatas,
                "embeddings": embeddings,
            }
        )

    os.makedirs(BACKUP_DIR, exist_ok=True)
    with open(BACKUP_FILE, "w", encoding="utf-8") as f:
        json.dump(backup_payload, f, indent=2, ensure_ascii=False)

    # Verify backup file integrity
    with open(BACKUP_FILE, "r", encoding="utf-8") as f:
        verified = json.load(f)

    print(f"Backup written and verified: {BACKUP_FILE}")
    for c in verified["collections"]:
        print(
            f"  Collection '{c['name']}': count={c['count']}, "
            f"ids={len(c['ids'])}, docs={len(c['documents'])}, "
            f"metas={len(c['metadatas'])}, embedding_dim={c['embedding_dimension']}"
        )
        for idx, doc_id in enumerate(c["ids"]):
            preview = (c["documents"][idx] or "")[:80].replace("\n", " ")
            print(f"    - id={doc_id} | meta={c['metadatas'][idx]} | preview={preview!r}")


if __name__ == "__main__":
    export_all()
